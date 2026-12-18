"""Ограниченный обход сайта для статических проверок аудита.

Стартовая страница уже снята браузером, поэтому её повторно не загружаем:
обход принимает готовый снимок и идёт по его ссылкам. Приоритетные адреса
(политика, контакты) ставятся в очередь раньше обычных.
"""
from __future__ import annotations

import asyncio
from collections import deque
from dataclasses import dataclass
from urllib.parse import urlparse

from app.audit.snapshot import PageSnapshot
from app.audit.trackers import is_third_party


@dataclass(slots=True)
class CrawlLimits:
    max_pages: int = 10
    max_depth: int = 2
    concurrency: int = 2
    # standard дорисовывает динамические страницы в Chromium, fast — только HTTP
    render_mode: str = "standard"


def _key(url: str) -> str:
    parsed = urlparse(url)
    query = "&".join(
        part for part in parsed.query.split("&") if not part.lower().startswith("utm_")
    )
    return parsed._replace(query=query, fragment="", path=parsed.path.rstrip("/") or "/").geturl()


async def _fetch_robots(start_url: str) -> str:
    """robots.txt: недоступен или ошибка → правил нет."""
    import httpx

    parsed = urlparse(start_url)
    try:
        async with httpx.AsyncClient(
            timeout=5, headers={"User-Agent": "Revizor"},
        ) as client:
            response = await client.get(f"{parsed.scheme}://{parsed.netloc}/robots.txt")
        return response.text if response.status_code == 200 else ""
    except Exception:
        return ""


def _robots_match(path: str, pattern: str) -> bool:
    import re

    anchored = pattern.endswith("$")
    body = pattern[:-1] if anchored else pattern
    regex = ".*".join(re.escape(part) for part in body.split("*"))
    return re.match(regex + ("$" if anchored else ""), path) is not None


def robots_allowed(url: str, robots: str) -> bool:
    """Правила группы User-agent: *; при равенстве длины Allow побеждает."""
    path = urlparse(url).path or "/"
    rules: list[tuple[bool, str]] = []
    applies = False
    for raw in robots.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        key, value = (part.strip() for part in line.split(":", 1))
        key = key.lower()
        if key == "user-agent":
            applies = value == "*"
        elif applies and key in {"allow", "disallow"} and value:
            rules.append((key == "allow", value))
    best: tuple[int, bool] | None = None
    for allow, pattern in rules:
        if _robots_match(path, pattern):
            length = len(pattern)
            if best is None or length > best[0] or (length == best[0] and allow):
                best = (length, allow)
    return best is None or best[1]


async def crawl_site(
    start_url: str,
    *,
    seed: PageSnapshot | None = None,
    limits: CrawlLimits | None = None,
    priorities: list[str] | None = None,
    robots: str | None = None,
    should_stop=None,  # noqa: ANN001 - async () -> bool, проверяется между пачками
    fetch=None,  # noqa: ANN001 - для тестов: async (url, mode) -> FetchResult
) -> list[PageSnapshot]:
    """BFS с лимитами. Приоритетные ссылки разрешены и на другом домене."""
    from app.config import settings
    from app.scraper.site_scan import fetch_page_with_fallback, is_excluded_url

    limits = limits or CrawlLimits()
    fetch = fetch or fetch_page_with_fallback
    robots_text = await _fetch_robots(start_url) if robots is None else robots

    pages: list[PageSnapshot] = [seed] if seed is not None else []
    queue: deque[tuple[str, int]] = deque()
    seen = {_key(start_url)} if seed is not None else set()

    def enqueue(url: str, depth: int, *, trusted: bool = False) -> None:
        if depth > limits.max_depth or not url.startswith(("http://", "https://")):
            return
        if not trusted and (
            is_third_party(url, start_url)
            or is_excluded_url(url)
            or not robots_allowed(url, robots_text)
        ):
            return
        key = _key(url)
        if key in seen:
            return
        seen.add(key)
        queue.append((url, depth))

    for url in (priorities or [])[:5]:
        enqueue(url, 1, trusted=True)
    if seed is not None:
        for link in seed.links:
            enqueue(link, 1)
    else:
        enqueue(start_url, 0, trusted=True)

    while queue and len(pages) < limits.max_pages:
        if should_stop is not None and await should_stop():
            break
        batch = [queue.popleft() for _ in range(min(len(queue), limits.concurrency))]
        results = await asyncio.gather(
            *(fetch(url, mode=limits.render_mode) for url, _ in batch)
        )
        for (url, depth), result in zip(batch, results):
            snapshot = PageSnapshot.from_fetch(result)
            pages.append(snapshot)
            if not result.ok or depth >= limits.max_depth:
                continue
            for link in result.links:
                enqueue(link, depth + 1)
        if queue and len(pages) < limits.max_pages:
            await asyncio.sleep(settings.page_delay_s)

    return pages[: limits.max_pages]
