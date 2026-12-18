"""Скрапер сайтов с HTTP-загрузкой и опциональным рендером в Chromium.

BFS-обход с лимитами глубины/страниц. Каждая страница обрабатывается в своей
AsyncSession (SQLAlchemy-сессии не потокобезопасны). Состояние краулера
хранится в scans.crawler_state — переживает рестарт.
"""
import asyncio
import hashlib
import logging
import re
import uuid
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime, timezone
from urllib.parse import urlparse

import httpx
from sqlalchemy import select
from scrapling.fetchers import AsyncFetcher, FetcherSession

from app.analysis.engine import mask_code
from app.analysis.text import is_russian_text
from app.audit import Capability, CheckRegistry, PageSnapshot, Verdict
from app.audit.checks.lang import StateLanguageCheck
from app.config import settings
from app.db import SessionLocal
from app.models import Job, Page, Scan, Violation
from app.scraper.extraction import extract_html
from app.services import references

logger = logging.getLogger(__name__)
_scan_http = ContextVar('scan_http', default=AsyncFetcher)

_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


# ---------------------------------------------------------------------------
# URL-фильтры
# ---------------------------------------------------------------------------
def is_excluded_url(url: str) -> bool:
    parsed = urlparse(url)
    path = parsed.path.lower()
    query = parsed.query.lower()

    if re.search(r"^/(en|eng|us|uk|de|fr|es|it|ja|zh|cn)(/|$)", path):
        return True
    if re.search(r"/(en|eng|us|uk|de|fr|es|it|ja|zh|cn)/", path):
        return True

    technical_paths = [
        r"/(filter|apply|sort)(/|$|\?)",
        r"/search(/|$)",
        r"/(cart|checkout|order)(/|$)",
        r"/(login|logout|signin|signup|register|auth|oauth|sso)(/|$)",
        r"/(account|profile|dashboard|cabinet|lk)(/|$)",
        r"/(ajax|api|graphql|rest|rpc)(/|$)",
        r"/(admin|wp-admin|cms|backend|panel)(/|$)",
        r"\.(xml|json|pdf|zip|docx?|xlsx?|csv|gz|jpe?g|png|gif|svg|ico|woff2?|ttf|eot|css|js)(\?|$)",
        r"/(sitemap|robots|favicon|manifest)[\./$]",
    ]
    if any(re.search(p, path) for p in technical_paths):
        return True

    technical_query = [
        r"(sort|filter|order_by|currency|compare|wishlist)=",
        r"PAGEN_\d",
        r"(page|p)=\d",
        r"session(id)?=",
        r"token=",
        r"_=\d",
    ]
    return any(re.search(p, query) for p in technical_query)


# ---------------------------------------------------------------------------
# Fetch-слой
# ---------------------------------------------------------------------------
@dataclass
class FetchResult:
    url: str
    ok: bool
    status_code: int = 0
    text: str = ""
    html: str = ""
    final_url: str = ""
    links: list[str] = field(default_factory=list)
    engine: str = "http"
    error: str | None = None
    reason: str | None = None
    locations: list[tuple[int, int, str]] = field(default_factory=list)
    blocks: list[tuple[int, int, str]] = field(default_factory=list)
    dynamic: bool = False
    code_ranges: list[tuple[int, int]] = field(default_factory=list)


async def _extract_text_and_links(response) -> tuple[str, list[str]]:
    source = getattr(response, 'html_content', None) or response.text
    page = extract_html(str(source), str(response.url))
    return page.text, page.links


async def _render(document) -> tuple[str, str, str | None]:
    from playwright.async_api import TimeoutError as BrowserTimeout
    from playwright.async_api import async_playwright

    # Тело уже распаковано. Сохраняем кодировку, CSP и остальные политики документа.
    headers = {k: v for k, v in document.headers.items() if k.lower() not in {
        'content-encoding', 'content-length', 'transfer-encoding', 'connection',
    }}

    async def serve_document(route):
        await route.fulfill(status=document.status, headers=headers, body=document.body)

    async with async_playwright() as driver:
        browser = await driver.chromium.launch()
        try:
            page = await browser.new_page()
            # В новой вкладке первый запрос — навигация. Ресурсы и fetch идут в сеть.
            await page.route('**/*', serve_document, times=1)
            await page.goto(str(document.url), wait_until='commit', timeout=0)
            warning = None
            # Оставляем время на снимок DOM и закрытие браузера даже при малом лимите.
            wait_ms = min(8000, settings.fetch_timeout_s * 400)
            try:
                await page.wait_for_load_state('domcontentloaded', timeout=wait_ms)
            except BrowserTimeout:
                warning = 'Не дождались DOMContentLoaded, содержимое страницы может быть неполным'
            else:
                try:
                    await page.wait_for_load_state('networkidle', timeout=min(2000, wait_ms))
                except BrowserTimeout:
                    warning = 'Сетевые запросы не завершились, содержимое страницы может быть неполным'
            source = await page.evaluate('''() => {
                if (!document.body) return '';
                const copy = document.body.cloneNode(true);
                const nodes = copy.querySelectorAll('*');
                document.body.querySelectorAll('*').forEach((el, i) => {
                    const css = getComputedStyle(el);
                    if (css.display === 'none' || css.visibility === 'hidden' ||
                        css.opacity === '0' || css.contentVisibility === 'hidden')
                        nodes[i].setAttribute('hidden', '');
                    if (el.placeholder && el.value) nodes[i].removeAttribute('placeholder');
                });
                return copy.outerHTML;
            }''')
            return page.url, source, warning
        finally:
            await browser.close()


async def fetch_page(url: str, stealth: bool = False, *, mode: str = 'fast') -> FetchResult:
    """Загрузка документа с общим лимитом времени для HTTP-попыток."""
    if stealth:
        mode = 'full'
    engine = 'http'
    static = None

    def failure(reason: str, error: str) -> FetchResult:
        if static and static.text and mode == 'standard':
            static.reason, static.error = reason, error
            return static
        return FetchResult(url, False, engine=engine, reason=reason, error=error,
                           status_code=static.status_code if static else 0)

    try:
        client = _scan_http.get()
        async with asyncio.timeout(settings.fetch_timeout_s):
            # Один повтор в том же бюджете. Полученный HTTP-ответ всегда окончательный.
            for attempt in range(2):
                budget = settings.fetch_timeout_s if attempt else min(10, settings.fetch_timeout_s / 2)
                try:
                    async with asyncio.timeout(budget):
                        response = await client.get(
                            url, timeout=settings.fetch_timeout_s, retries=1, stealthy_headers=False,
                        )
                    break
                except (TimeoutError, httpx.ConnectTimeout):
                    if attempt:
                        raise
                    logger.info('HTTP timeout, retrying once: %s', url)
        status = response.status
        if status >= 400:
            message = {401: 'Требуется авторизация', 403: 'Доступ запрещён',
                       404: 'Страница не найдена', 429: 'Слишком много запросов'}
            return FetchResult(
                url, False, status_code=status, engine=engine, reason=f'http_{status}',
                error=f"HTTP {status}: {message.get(status, 'Ошибка загрузки страницы')}",
            )

        def extracted(source: str, final_url: str) -> FetchResult:
            page = extract_html(source, final_url)
            return FetchResult(
                url, True, status_code=status, text=page.text, html=source,
                final_url=final_url, links=page.links, engine=engine,
                locations=page.locations, blocks=page.blocks, dynamic=page.dynamic,
                code_ranges=page.code_ranges,
            )

        static = extracted(response.html_content, str(response.url))
        if mode == 'fast' or (mode == 'standard' and not (settings.stealth_fallback and static.dynamic)):
            return static
        engine = 'browser'
        async with asyncio.timeout(settings.fetch_timeout_s):
            final_url, source, warning = await _render(response)
        rendered = extracted(source, final_url)
        if warning:
            if not rendered.text and static.text:
                rendered = static
            rendered.reason, rendered.error = 'timeout', warning
        return rendered
    except (TimeoutError, httpx.TimeoutException):
        return failure('timeout', 'Превышено время загрузки страницы')
    except Exception as e:
        if 'timed out' in str(e).lower() or 'curl: (28)' in str(e):
            return failure('timeout', 'Превышено время загрузки страницы')
        if engine == 'browser' and (isinstance(e, ImportError) or "Executable doesn't exist" in str(e)):
            return failure('browser_unavailable', 'Для рендера нужны Playwright и Chromium')
        reason = 'render_error' if engine == 'browser' else 'fetch_error'
        detail = (str(e).strip() or type(e).__name__).partition('\n')[0][:250]
        return failure(reason, f'Не удалось загрузить страницу: {detail}')


async def fetch_page_with_fallback(url: str, mode: str = 'standard') -> FetchResult:
    if mode not in {'fast', 'standard', 'full'}:
        raise ValueError(f'Неизвестный режим загрузки: {mode}')
    return await fetch_page(url, mode=mode)


# ---------------------------------------------------------------------------
# Sitemap
# ---------------------------------------------------------------------------
async def urls_from_sitemap(start_url: str) -> list[str]:
    from html import unescape

    parsed = urlparse(start_url)
    base = f"{parsed.scheme}://{parsed.netloc}"
    sitemap_urls: list[str] = []
    try:
        async with httpx.AsyncClient(
            timeout=10, verify=True, headers={"User-Agent": _UA}, follow_redirects=True
        ) as c:
            r = await c.get(f"{base}/robots.txt")
            if r.status_code == 200:
                sitemap_urls += re.findall(r"(?im)^sitemap:\s*(\S+)", r.text)
    except Exception:
        pass
    if not sitemap_urls:
        sitemap_urls = [f"{base}/sitemap.xml"]

    found: list[str] = []
    try:
        async with httpx.AsyncClient(
            timeout=20, verify=True, headers={"User-Agent": _UA}, follow_redirects=True
        ) as c:
            requested = set()
            for s_url in list(dict.fromkeys(sitemap_urls))[:5]:
                if s_url in requested:
                    continue
                requested.add(s_url)
                try:
                    r = await c.get(s_url)
                    if r.status_code != 200:
                        continue
                    locs = re.findall(r"<loc>\s*([^<]+?)\s*</loc>", r.text)
                    # sitemap index: дочерние карты
                    if "<sitemap>" in r.text:
                        for sub in locs[:20]:
                            try:
                                child = unescape(sub.strip())
                                if child in requested:
                                    continue
                                requested.add(child)
                                r2 = await c.get(child)
                                if r2.status_code == 200:
                                    found.extend(
                                        x.strip()
                                        for x in re.findall(r"<loc>\s*([^<]+?)\s*</loc>", r2.text)
                                    )
                            except Exception:
                                continue
                    else:
                        found.extend(x.strip() for x in locs)
                except Exception as e:
                    logger.debug("sitemap %s failed: %s", s_url, e)
    except Exception as e:
        logger.warning("sitemap fetch failed: %s", e)

    return list(dict.fromkeys(
        url for raw in found if (url := _crawl_url(unescape(raw), parsed.netloc))
    ))


def _crawl_url(raw: str, domain: str, *, seed: bool = False) -> str | None:
    try:
        parsed = urlparse(raw.strip())
    except ValueError:
        return None
    if parsed.scheme not in ('http', 'https') or parsed.netloc.lower() != domain.lower():
        return None
    query = '&'.join(
        part for part in parsed.query.split('&') if not part.lower().startswith('utm_')
    )
    url = parsed._replace(netloc=domain, query=query, fragment='').geturl()
    return url if seed or not is_excluded_url(url) else None


def _url_key(url: str) -> str:
    # Серверу отправляем исходный путь. Слеш убираем только при сравнении адресов.
    parsed = urlparse(url)
    return parsed._replace(path=parsed.path.rstrip('/')).geturl()


# ---------------------------------------------------------------------------
# Обработка страницы. Весь пакет сохраняется вместе с очередью.
# ---------------------------------------------------------------------------
@dataclass
class PageOutcome:
    page: Page
    links: list[str]


async def process_one_page(
    scan_id: str,
    url: str,
    depth: int,
    lexicon,
    mode: str,
) -> PageOutcome:
    await asyncio.sleep(settings.page_delay_s)
    clock = asyncio.get_running_loop().time
    started = clock()
    try:
        res = await fetch_page_with_fallback(url, mode=mode)
    except (TimeoutError, httpx.TimeoutException):
        res = FetchResult(url=url, ok=False, reason='timeout')
    except Exception as exc:
        logger.exception('Fetch failed for %s', url)
        res = FetchResult(url=url, ok=False, error=str(exc))
    elapsed_ms = round((clock() - started) * 1000)
    text = res.text if res.ok else ""
    analysis_text = mask_code(text, res.code_ranges)
    status, reason = 'ok', res.reason
    findings = []
    if not res.ok:
        reason = res.reason
        if not reason and res.status_code >= 400:
            reason = f'http_{res.status_code}'
        if not reason:
            reason = 'timeout' if re.search('timeout|timed out', res.error or '', re.I) else 'fetch_error'
        status = 'blocked' if res.status_code in (401, 403, 429) or reason == 'blocked' else 'error'
    elif not text.strip():
        status, reason = 'skipped', 'empty_text'
    elif not is_russian_text(analysis_text):
        status, reason = 'skipped', 'non_russian'
    else:
        try:
            registry = CheckRegistry()
            registry.register(StateLanguageCheck(
                lexicon,
                exceptions=references.get_exceptions(),
                trademarks=references.get_trademarks(),
            ))
            findings = registry.run(
                PageSnapshot.from_fetch(res, elapsed_ms=elapsed_ms),
                available={Capability.STATIC},
            )
        except Exception:
            logger.exception('Analysis failed for %s', url)
            status, reason = 'error', 'analysis_error'

    page = Page(
        scan_id=scan_id, url=url, depth=depth, status=status, skipped_reason=reason,
        fetch_engine=res.engine, http_status=res.status_code or None, elapsed_ms=elapsed_ms,
        links_count=len(res.links), text_length=len(text),
        content_hash=hashlib.sha256(text.encode('utf-8', errors='ignore')).hexdigest() if text else None,
    )
    for f in findings:
        if f.verdict not in (Verdict.VIOLATION, Verdict.NEEDS_REVIEW):
            continue
        page.violations.append(Violation(
            scan_id=scan_id, word=f.subject, normal_form=f.normal_form,
            violation_type=f.category, confidence=f.confidence, norm_ref=f.norm_ref,
            context=f.context[:1000], location=f.evidence.get('location'),
            block_hash=f.evidence.get('block_hash'), check_id=f.check_id,
        ))
    return PageOutcome(page, res.links if res.ok else [])


# ---------------------------------------------------------------------------
# Главный цикл
# ---------------------------------------------------------------------------
_CONTROL = {'pause_requested': 'paused', 'stop_requested': 'stopped',
            'paused': 'paused', 'stopped': 'stopped'}


def _count_page(stats: dict, status: str, reason: str | None, text_length: int) -> None:
    stats['pages_processed'] += 1
    if status in ('ok', 'skipped') or reason == 'analysis_error':
        stats['pages_loaded'] += 1
    if status == 'ok':
        stats['pages_analyzed'] += 1
        stats['chars_analyzed'] += text_length
        if reason:
            stats['render_warnings'] += 1
    elif status == 'skipped':
        stats['pages_skipped'] += 1
    else:
        stats['pages_failed'] += 1


async def _persist_progress(
    scan_id: str, job_id: str, stats: dict, state: dict, pages: list[Page],
) -> str:
    async with SessionLocal() as s:
        s.add_all(pages)
        await s.flush()
        scan = await s.get(Scan, scan_id)
        if not scan:
            return 'failed'
        status = _CONTROL.get(scan.status, 'running')
        if status == 'running' and (not state['queue'] or stats['limit_reached']):
            if not stats['pages_analyzed']:
                status = 'failed'
            elif stats['pages_failed'] or stats['pages_skipped'] or stats['render_warnings']:
                status = 'partial'
            else:
                status = 'completed'
        if not (scan.stats or {}).get('rescan_hours'):
            stats.pop('rescan_hours', None)
        stats['status_detail'] = status
        scan.stats = dict(stats)
        scan.status = status
        if status not in ('paused', 'running'):
            scan.finished_at = datetime.now(timezone.utc)
        scan.crawler_state = state
        job = await s.get(Job, job_id)
        if job:
            job.progress = dict(stats)
            job.updated_at = datetime.now(timezone.utc)
        await s.commit()
        return status


async def run_site_scan(scan_id: str, job_id: str, lexicon) -> str:
    # Задачи одного обхода используют общий пул соединений. При возобновлении
    # создаём новый пул, прогресс по-прежнему читается из БД.
    async with FetcherSession(stealthy_headers=False, retries=1) as client:
        token = _scan_http.set(client)
        try:
            return await _run_site_scan(scan_id, job_id, lexicon)
        finally:
            _scan_http.reset(token)


async def _run_site_scan(scan_id: str, job_id: str, lexicon) -> str:
    """Полный цикл сканирования. Возвращает финальный статус."""
    from collections import deque
    from sqlalchemy import func

    async with SessionLocal() as s:
        scan = await s.get(Scan, scan_id)
        if scan is None:
            raise ValueError(f"scan {scan_id} not found")
        start_url = scan.url
        max_depth = scan.max_depth
        max_pages = scan.max_pages
        mode = scan.render_mode
        prev_state = scan.crawler_state or {}
        prev_stats = scan.stats or {}

        control = _CONTROL.get(scan.status)
        if not control:
            scan.status = 'running'
            scan.finished_at = None
            scan.started_at = scan.started_at or datetime.now(timezone.utc)
        saved = (await s.execute(select(Page.url, Page.status, Page.skipped_reason, Page.text_length)
                                 .where(Page.scan_id == scan_id))).all()
        violations = await s.scalar(select(func.count(Violation.id)).where(Violation.scan_id == scan_id))
        await s.commit()

    stats = dict(prev_stats, pages_processed=0, pages_analyzed=0, pages_loaded=0,
                 pages_failed=0, pages_skipped=0, render_warnings=0, chars_analyzed=0,
                 total_violations=violations)
    domain = urlparse(start_url).netloc
    visited = set()
    for raw, status, reason, length in saved:
        visited.add(_crawl_url(raw, domain, seed=True) or raw)
        _count_page(stats, status, reason, length)
    discovered = {_url_key(url) for url in visited}
    queue = deque()

    def enqueue(raw: str, depth: int, *, seed: bool = False) -> None:
        if depth > max_depth:
            return
        url = _crawl_url(raw, domain, seed=seed)
        if url and (key := _url_key(url)) not in discovered:
            discovered.add(key)
            queue.append([url, depth])

    enqueue(start_url, 0, seed=True)
    for raw, depth in prev_state.get('queue', []):
        enqueue(raw, depth)
    # Старые снимки помечали запущенные задачи посещёнными до записи Page.
    for raw in prev_state.get('visited', []):
        enqueue(raw, 1)
    seeded = prev_state.get('seeded', bool(saved or prev_state.get('queue')))
    if not control and not seeded and max_depth > 0 and max_pages > 1:
        try:
            # Ограничение на весь поиск, включая дочерние карты сайта.
            async with asyncio.timeout(min(8.0, settings.fetch_timeout_s)):
                sitemap = await urls_from_sitemap(start_url)
            for raw in sitemap:
                enqueue(raw, 0)
        except TimeoutError:
            stats['sitemap_timeout'] = True
            logger.info('scan %s: sitemap timed out, following links', scan_id)
        except Exception as e:
            logger.warning("scan %s: sitemap failed: %s", scan_id, e)
        seeded = True

    concurrency = max(1, settings.max_concurrency)
    sem = asyncio.Semaphore(concurrency)

    async def process(url: str, depth: int) -> PageOutcome:
        async with sem:
            return await process_one_page(scan_id, url, depth, lexicon, mode)

    pages = []
    while True:
        remaining = max_pages - stats['pages_processed']
        stats.update(queue_size=len(queue), total_discovered=len(discovered),
                     limit_reached=remaining <= 0 and bool(queue))
        state = {'visited': sorted(visited), 'queue': list(queue), 'seeded': seeded}
        status = await _persist_progress(scan_id, job_id, stats, state, pages)
        if status != 'running':
            return status

        # gather сохраняет порядок очереди независимо от скорости загрузки.
        size = min(len(queue), remaining, concurrency * 2)
        batch = [queue.popleft() for _ in range(size)]
        outcomes = await asyncio.gather(*(process(url, depth) for url, depth in batch))
        pages = []
        for outcome in outcomes:
            page = outcome.page
            pages.append(page)
            visited.add(page.url)
            _count_page(stats, page.status, page.skipped_reason, page.text_length)
            stats['total_violations'] += len(page.violations)
            stats['last_url'] = page.url
            if page.depth < max_depth:
                for link in outcome.links:
                    enqueue(link, page.depth + 1)
