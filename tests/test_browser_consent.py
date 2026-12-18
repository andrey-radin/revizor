"""Интеграционный прогон аудита согласий в настоящем Chromium.

Страница отдаётся локальным сервером: баннер с «Принять»/«Отклонить» и
сторонний скрипт с другого хоста (localhost против 127.0.0.1).
"""
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app.audit.browser import BrowserConsentAuditor
from app.audit.consent import third_party_hosts
from app.audit.finding import Verdict

PAGE = """<!doctype html>
<html lang="ru"><head><meta charset="utf-8"><title>Тестовый магазин</title></head>
<body>
<h1>Тестовый магазин</h1>
<p>Обычный текст страницы.</p>
<article>
  <h2>Как хорошо отдыхать</h2>
  <p>Статья про cookie и согласие — она не должна приниматься за баннер.</p>
  <a href="#">Хорошо</a>
</article>
<div id="cookie-banner" style="position:fixed;bottom:0;left:0;right:0;background:#fff;
     padding:16px;z-index:99999;border-top:1px solid #ccc">
  <p>Мы используем cookie, чтобы улучшить сайт.</p>
  <button id="accept">Принять</button>
  <button id="reject">Отклонить</button>
</div>
<script src="http://localhost:{port}/tracker.js"></script>
<script>
  document.getElementById('accept').addEventListener('click',
    () => document.getElementById('cookie-banner').remove());
  document.getElementById('reject').addEventListener('click',
    () => document.getElementById('cookie-banner').remove());
</script>
</body></html>"""


FRAME_PAGE = """<!doctype html>
<html lang="ru"><head><meta charset="utf-8"></head><body>
<div id="host"></div>
<script>
  const host = document.getElementById('host');
  const root = host.attachShadow({mode: 'open'});
  root.innerHTML = '<div id="cookie-banner" style="position:fixed;bottom:0;left:0;' +
    'right:0;background:#fff;padding:16px;z-index:99999">' +
    '<p>Мы используем cookie в iframe.</p>' +
    '<button id="accept">Принять</button><button id="reject">Отклонить</button></div>';
  root.getElementById('accept').addEventListener('click',
    () => root.getElementById('cookie-banner').remove());
  root.getElementById('reject').addEventListener('click',
    () => root.getElementById('cookie-banner').remove());
</script>
</body></html>"""

IFRAME_PAGE = """<!doctype html>
<html lang="ru"><head><meta charset="utf-8"></head><body>
<h1>Страница с iframe</h1>
<iframe src="/banner" style="width:900px;height:400px"></iframe>
</body></html>"""

VIEWPORT_PAGE = """<!doctype html>
<html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"></head>
<body><p id="vw"></p>
<script>document.getElementById('vw').textContent = 'vw=' + window.innerWidth;</script>
</body></html>"""


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):  # noqa: N802 - имя задано http.server
        if self.path.startswith("/tracker.js"):
            body, ctype = b"window.__lc_tracker = true;", "application/javascript"
        elif self.path.startswith("/banner"):
            body, ctype = FRAME_PAGE.encode("utf-8"), "text/html; charset=utf-8"
        elif self.path.startswith("/iframe"):
            body, ctype = IFRAME_PAGE.encode("utf-8"), "text/html; charset=utf-8"
        elif self.path.startswith("/viewport"):
            body, ctype = VIEWPORT_PAGE.encode("utf-8"), "text/html; charset=utf-8"
        else:
            body = PAGE.replace("{port}", str(self.server.server_port)).encode("utf-8")
            ctype = "text/html; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):  # noqa: ANN002 - тихий сервер в тесте
        pass


@pytest.fixture
def site():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/"
    finally:
        server.shutdown()
        server.server_close()


async def _audit(url: str, should_stop=None, **options):
    try:
        return await BrowserConsentAuditor(
            headless=True, settle_ms=50, settle_timeout_ms=700,
            timeout_ms=15_000, **options,
        ).run(url, should_stop=should_stop)
    except Exception as exc:  # браузер может быть не установлен в чужом окружении
        if "Executable doesn't exist" in str(exc):
            pytest.skip(f"Chromium недоступен: {exc}")
        raise


async def test_browser_consent_audit(site):
    result = await _audit(site)

    assert set(result.observations) == {"pre", "accept", "reject"}
    pre = result.observations["pre"]
    assert pre.snapshot.ok, pre.error
    assert pre.banner.found, pre.banner
    assert pre.banner.text.startswith("Мы используем cookie"), pre.banner.text
    assert pre.banner.accept and pre.banner.reject
    assert any("tracker.js" in request.url for request in pre.snapshot.requests)
    assert "localhost" in third_party_hosts(pre.snapshot)
    assert pre.snapshot.storage == {"local": {}, "session": {}}
    assert "Принять" in (result.observations["accept"].clicked or "")
    assert "Отклонить" in (result.observations["reject"].clicked or "")

    checks = {finding.check_id: finding.verdict for finding in result.findings}
    assert checks["consent/banner"] is Verdict.OK
    assert checks["consent/third-party-before-consent"] is Verdict.NEEDS_REVIEW


async def test_banner_in_iframe_and_shadow_root(site):
    result = await _audit(site + "iframe")

    pre = result.observations["pre"]
    assert pre.banner.found, pre.banner
    assert pre.banner.accept and pre.banner.reject
    assert "Принять" in (result.observations["accept"].clicked or "")


async def test_audit_stops_between_observations(site):
    async def stop() -> bool:
        return True

    result = await _audit(site, should_stop=stop)

    assert set(result.observations) == {"pre"}
    assert any(finding.title == "Аудит остановлен" for finding in result.findings)


async def test_mobile_viewport(site):
    result = await _audit(site + "viewport", viewport="mobile")

    pre = result.observations["pre"]
    assert pre.snapshot.ok, pre.error
    assert "vw=390" in pre.snapshot.text
