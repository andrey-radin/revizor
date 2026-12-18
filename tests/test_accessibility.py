"""Базовые проверки доступности по HTML."""
from app.audit.checks.accessibility import AccessibilityCheck
from app.audit.finding import Verdict
from app.audit.snapshot import PageSnapshot


def _snap(html: str) -> PageSnapshot:
    return PageSnapshot(
        url="https://client.ru/", final_url="https://client.ru/",
        ok=True, status_code=200, html=html,
    )


def _by_id(findings):
    return {finding.check_id: finding for finding in findings}


def test_clean_page_has_language_ok():
    findings = _by_id(AccessibilityCheck().run(_snap(
        '<html lang="ru"><body><h1>Заголовок</h1>'
        '<img src="a.png" alt="Логотип">'
        '<form><label for="email">Email</label><input id="email" type="email"></form>'
        '<a href="/next">Далее</a></body></html>'
    )))
    assert findings["a11y/page-language"].verdict is Verdict.OK
    assert "a11y/image-alt" not in findings
    assert "a11y/form-label" not in findings
    assert "a11y/heading" not in findings


def test_problems_are_counted():
    findings = _by_id(AccessibilityCheck().run(_snap(
        '<html><body><img src="a.png"><img src="b.png">'
        '<form><input name="email"><button></button></form>'
        '<div tabindex="3">x</div></body></html>'
    )))
    assert findings["a11y/page-language"].verdict is Verdict.VIOLATION
    assert findings["a11y/image-alt"].evidence["count"] == 2
    assert findings["a11y/form-label"].evidence["count"] == 1
    assert findings["a11y/control-name"].evidence["count"] == 1
    assert findings["a11y/tabindex"].verdict is Verdict.NEEDS_REVIEW
    assert findings["a11y/heading"].verdict is Verdict.NEEDS_REVIEW


def test_no_html_not_checked():
    findings = AccessibilityCheck().run(PageSnapshot(url="https://client.ru", ok=True))
    assert findings[0].verdict is Verdict.NOT_CHECKED
