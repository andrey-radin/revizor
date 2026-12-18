"""Браузерный сбор доказательств и прогоны согласия через Playwright.

Один аудит открывает три чистых контекста (до / принять / отклонить),
поэтому трекеры, запущенные после клика, не смешиваются с запущенными до.
"""
from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from urllib.parse import urlparse, urlunparse

from playwright.async_api import (
    Browser,
    Frame,
    Page,
    TimeoutError as PlaywrightTimeoutError,
    async_playwright,
)

from app.audit.consent import (
    BannerInfo,
    ConsentAuditResult,
    ConsentObservation,
    build_consent_findings,
)
from app.audit.finding import AuditFinding, Severity, Verdict
from app.audit.snapshot import CookieRecord, PageSnapshot, RequestRecord
from app.audit.trackers import is_third_party
from app.scraper.extraction import extract_html

MAX_REQUESTS = 3000


def _clean_url(url: str) -> str:
    """Убирает query и fragment: в отчёт не должны попадать токены и метки."""
    try:
        parsed = urlparse(url)
    except ValueError:
        return url
    return urlunparse(parsed._replace(query="", fragment=""))


_BANNER_JS = r"""() => {
  const visible = (el) => {
    if (!el || el.nodeType !== 1) return false;
    const style = getComputedStyle(el);
    const rect = el.getBoundingClientRect();
    return style.display !== 'none' && style.visibility !== 'hidden' &&
      Number(style.opacity) > 0 && rect.width > 4 && rect.height > 4;
  };
  // Открытые shadow root обходим рекурсивно: CMP часто живёт внутри виджета.
  const deepAll = (root, selector) => {
    const out = [];
    const walk = (node) => {
      try { out.push(...node.querySelectorAll(selector)); } catch (e) {}
      let all = [];
      try { all = node.querySelectorAll('*'); } catch (e) {}
      for (const el of all) if (el.shadowRoot) walk(el.shadowRoot);
    };
    walk(root);
    return out;
  };
  const textOf = (el) => (el.innerText || el.textContent || '').replace(/\s+/g, ' ').trim();
  const consentText = /(cookie|куки|соглас|конфиденц|персональн|privacy|gdpr)/i;
  // Метки кнопок короткие и начинаются с действия: иначе «Хорошо быть
  // безработным» из заголовка статьи примется за согласие.
  const rejectText = /^(отклон|отказ|запрет|только необходим|необходим(ые|ых)|reject|decline|deny|necessary)/i;
  const acceptText = /^(принять|принимаю|(я\s+)?согласен|соглашаюсь|разрешить|разрешаю|хорошо|понятно|окей|accept|agree|allow|got it|ok)/i;
  const saveText = /^(сохранить|подтвердить|применить|save|confirm|apply)/i;
  const buttonSel = 'button, [role="button"], input[type="button"], input[type="submit"]';
  const linkSel = 'a[href]';
  const known = ['#onetrust-banner-sdk', '#CybotCookiebotDialog', '.cky-consent-container',
    '#cookie-banner', '.cookie-banner', '[class*="cookie-banner"]', '[id*="cookie-banner"]',
    '[class*="cookie-consent"]', '[id*="cookie-consent"]', '[class*="cookieConsent"]',
    '[class*="consent-banner"]', '[id*="consent-banner"]', '[class*="gdpr"]', '[id*="gdpr"]'];
  const label = (el) => ((el.innerText || el.value || el.getAttribute('aria-label') ||
    el.getAttribute('title') || '') + '').replace(/\s+/g, ' ').trim().slice(0, 80);
  const findButtons = (box, allowLinks) => {
    const items = deepAll(box, allowLinks ? buttonSel + ', ' + linkSel : buttonSel)
      .filter(visible);
    const rejectBtn = items.find((el) => rejectText.test(label(el)));
    const acceptBtn = items.find((el) => el !== rejectBtn && acceptText.test(label(el)));
    const saveBtn = items.find(
      (el) => el !== rejectBtn && el !== acceptBtn && saveText.test(label(el)));
    return {acceptBtn, rejectBtn, saveBtn};
  };

  const candidates = [];
  for (const sel of known) {
    for (const el of deepAll(document, sel)) {
      if (visible(el)) candidates.push({el, known: true});
    }
  }
  if (!candidates.length) {
    for (const el of deepAll(document, '*')) {
      if (['HTML', 'HEAD', 'BODY', 'SCRIPT', 'STYLE', 'LINK', 'META', 'TITLE',
           'NOSCRIPT'].includes(el.tagName)) continue;
      if (!visible(el)) continue;
      const style = getComputedStyle(el);
      const rect = el.getBoundingClientRect();
      const dialog = el.getAttribute('role') === 'dialog' ||
        el.getAttribute('aria-modal') === 'true';
      const floating = style.position === 'fixed' || style.position === 'sticky' ||
        (style.position === 'absolute' && parseInt(style.zIndex || '0', 10) >= 10);
      if (!dialog && !floating) continue;
      if (rect.height > innerHeight * 0.7 || rect.width > innerWidth * 1.05) continue;
      const text = textOf(el);
      if (!text || text.length > 800 || !consentText.test(text)) continue;
      const {acceptBtn, rejectBtn} = findButtons(el, false);
      if (!acceptBtn && !rejectBtn) continue;
      candidates.push({el, known: false});
    }
  }

  const score = ({el, known}) => {
    const style = getComputedStyle(el);
    const text = textOf(el);
    const rect = el.getBoundingClientRect();
    let value = known ? 6 : 0;
    if (style.position === 'fixed' || style.position === 'sticky') value += 4;
    if (el.getAttribute('role') === 'dialog' || el.getAttribute('aria-modal') === 'true') value += 3;
    if (parseInt(style.zIndex || '0', 10) >= 100) value += 2;
    if (/cookie|куки/i.test(text)) value += 2;
    if (rejectText.test(text)) value += 1;
    return value - Math.min(3, Math.log10(Math.max(1, rect.width * rect.height)) / 2);
  };
  candidates.sort((a, b) => score(b) - score(a));

  const result = {found: false, text: '', accept: false, reject: false, save: false};
  const best = candidates[0];
  if (!best) return result;
  const box = best.el;
  box.setAttribute('data-lc-consent', '1');
  result.found = true;
  result.text = textOf(box).slice(0, 500);
  const {acceptBtn, rejectBtn, saveBtn} = findButtons(box, best.known);
  if (rejectBtn) {
    rejectBtn.setAttribute('data-lc-consent-reject', '1');
    result.reject = true;
  }
  if (acceptBtn) {
    acceptBtn.setAttribute('data-lc-consent-accept', '1');
    result.accept = true;
  }
  if (saveBtn) {
    saveBtn.setAttribute('data-lc-consent-save', '1');
    result.save = true;
  }
  return result;
}"""

_STORAGE_JS = r"""() => {
  const read = (store) => {
    const out = {};
    try {
      for (let i = 0; i < store.length; i++) {
        const key = store.key(i);
        if (key) out[key] = '';  // значения намеренно не собираем
      }
    } catch (e) {}
    return out;
  };
  return {local: read(localStorage), session: read(sessionStorage)};
}"""

_SW_JS = r"""async () => {
  try {
    const regs = await navigator.serviceWorker.getRegistrations();
    return regs.map((r) => (r.active || r.waiting || r.installing || {}).scriptURL)
      .filter(Boolean);
  } catch (e) { return []; }
}"""

_CLEAN_JS = r"""() => {
  const attrs = ['data-lc-consent', 'data-lc-consent-accept',
    'data-lc-consent-reject', 'data-lc-consent-save'];
  const walk = (root) => {
    for (const attr of attrs) {
      try {
        root.querySelectorAll('[' + attr + ']').forEach((el) => el.removeAttribute(attr));
      } catch (e) {}
    }
    let all = [];
    try { all = root.querySelectorAll('*'); } catch (e) {}
    for (const el of all) if (el.shadowRoot) walk(el.shadowRoot);
  };
  walk(document);
}"""


class BrowserConsentAuditor:
    def __init__(
        self,
        *,
        headless: bool = True,
        timeout_ms: int = 30_000,
        settle_timeout_ms: int = 3_000,
        settle_ms: int = 500,
        locale: str = "ru-RU",
        viewport: str = "desktop",
    ) -> None:
        if viewport not in {"desktop", "mobile"}:
            raise ValueError(f"Неизвестный вьюпорт: {viewport}")
        self.headless = headless
        self.timeout_ms = timeout_ms
        self.settle_timeout_ms = settle_timeout_ms
        self.settle_ms = settle_ms
        self.locale = locale
        self.viewport = viewport

    def _context_options(self) -> dict:
        if self.viewport == "mobile":
            return {
                "viewport": {"width": 390, "height": 844},
                "is_mobile": True,
                "has_touch": True,
                "device_scale_factor": 2,
            }
        return {"viewport": {"width": 1366, "height": 900}}

    async def run(
        self, url: str, *, should_stop: Callable[[], Awaitable[bool]] | None = None,
    ) -> ConsentAuditResult:
        async with async_playwright() as driver:
            browser = await driver.chromium.launch(headless=self.headless)
            try:
                observations: dict[str, ConsentObservation] = {}
                stopped = False
                pre = await self._observe(browser, url, "pre", action=None)
                observations["pre"] = pre
                if pre.banner.found:
                    for state, action in (("accept", "accept"), ("reject", "reject")):
                        if should_stop is not None and await should_stop():
                            stopped = True
                            break
                        observations[state] = await self._observe(
                            browser, url, state, action=action,
                        )
                findings = build_consent_findings(observations)
                if stopped:
                    findings.append(AuditFinding(
                        check_id="consent/capture", family="consent",
                        verdict=Verdict.NOT_CHECKED, title="Аудит остановлен",
                        severity=Severity.INFO,
                    ))
                return ConsentAuditResult(
                    url=url, observations=observations, findings=findings,
                )
            finally:
                await browser.close()

    async def _observe(
        self, browser: Browser, url: str, state: str, *, action: str | None,
    ) -> ConsentObservation:
        context = await browser.new_context(
            locale=self.locale,
            ignore_https_errors=True,
            **self._context_options(),
        )
        page = await context.new_page()
        requests: list[RequestRecord] = []

        def on_request(request) -> None:  # noqa: ANN001 - тип из Playwright
            if len(requests) >= MAX_REQUESTS:
                return
            cleaned = _clean_url(request.url)
            parsed = urlparse(cleaned)
            if parsed.scheme not in {"http", "https"}:
                return
            requests.append(RequestRecord(
                url=cleaned,
                method=request.method,
                resource_type=request.resource_type,
                third_party=is_third_party(cleaned, url),
            ))

        page.on("request", on_request)
        banner = BannerInfo()
        clicked: str | None = None
        try:
            response = await page.goto(
                url, wait_until="domcontentloaded", timeout=self.timeout_ms,
            )
            status = response.status if response else 0
            await self._settle(page)
            banner, frame = await self._detect_banner(page)
            if action == "accept" and banner.accept and frame is not None:
                clicked = await self._click(frame, "[data-lc-consent-accept]", "accept")
            elif action == "reject" and banner.reject and frame is not None:
                clicked = await self._click(frame, "[data-lc-consent-reject]", "reject")
            if clicked:
                # Многошаговые баннеры: после отказа/принятия может остаться
                # диалог настроек с кнопкой «Сохранить».
                await self._settle(page)
                second, second_frame = await self._detect_banner(page)
                if second.found and second.save and second_frame is not None:
                    saved = await self._click(second_frame, "[data-lc-consent-save]", "save")
                    if saved:
                        clicked = f"{clicked} → {saved}"
            await self._settle(page)
            for frame in page.frames:
                await self._safe_evaluate(frame, _CLEAN_JS, None)

            html = await page.content()
            extracted = extract_html(html, page.url)
            storage = await self._safe_evaluate(page, _STORAGE_JS, {})
            workers = await self._safe_evaluate(page, _SW_JS, [])
            cookies = [
                CookieRecord(name=c["name"], domain=c.get("domain", ""), path=c.get("path", "/"))
                for c in await context.cookies()
            ]
            screenshot = await page.screenshot()

            return ConsentObservation(
                state=state, banner=banner, clicked=clicked,
                snapshot=PageSnapshot(
                    url=url, final_url=page.url, ok=True, status_code=status,
                    fetch_engine="browser", html=html, text=extracted.text,
                    links=extracted.links, locations=extracted.locations,
                    blocks=extracted.blocks, code_ranges=extracted.code_ranges,
                    dynamic=extracted.dynamic, requests=requests, cookies=cookies,
                    storage=storage, service_workers=workers, screenshot=screenshot,
                    consent_state=state,
                ),
            )
        except Exception as exc:  # браузер и чужие страницы ошибаются часто
            error = f"{type(exc).__name__}: {exc}"[:500]
            return ConsentObservation(
                state=state, banner=banner, clicked=clicked, error=error,
                snapshot=PageSnapshot(
                    url=url, ok=False, fetch_engine="browser",
                    error=error, consent_state=state,
                ),
            )
        finally:
            await context.close()

    async def _settle(self, page: Page) -> None:
        try:
            await page.wait_for_load_state("networkidle", timeout=self.settle_timeout_ms)
        except PlaywrightTimeoutError:
            pass  # аналитика и виджеты могут держать сеть открытой
        if self.settle_ms:
            await asyncio.sleep(self.settle_ms / 1000)

    async def _detect_banner(self, page: Page) -> tuple[BannerInfo, Frame | None]:
        """Ищет баннер в основном документе, iframe и открытых shadow root."""
        for frame in page.frames[:20]:
            try:
                data = await frame.evaluate(_BANNER_JS)
            except Exception:
                continue
            if data and data.get("found"):
                return BannerInfo(**data), frame
        return BannerInfo(), None

    async def _click(self, frame: Frame, selector: str, fallback: str) -> str | None:
        # Playwright CSS проходит через открытый shadow DOM.
        element = frame.locator(selector).first
        try:
            label = ((await element.inner_text()) or "").strip()[:120]
            await element.click(timeout=3_000)
            return label or fallback
        except Exception:
            return None

    @staticmethod
    async def _safe_evaluate(target: Page | Frame, script: str, default):
        try:
            return await target.evaluate(script)
        except Exception:
            return default
