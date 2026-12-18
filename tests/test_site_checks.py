"""Статические проверки по страницам сайта и сводка семейств."""
from app.analysis.lexicon import Lexicon
from app.audit.finding import AuditFinding, Verdict
from app.audit.site import legal_priorities, run_site_checks
from app.audit.snapshot import PageSnapshot

POLICY_TEXT = """Политика конфиденциальности
Оператор: ООО «Пример», ИНН 7700000000.
Цели обработки: заказы.
Правовые основания: договор.
Перечень обрабатываемых персональных данных: имя, e-mail, IP-адрес.
Способы обработки: автоматизированная обработка.
Сроки хранения: хранится до отзыва согласия.
Права субъекта: можно отозвать согласие и требовать удаления данных.
"""


def _page(url: str, text: str = "Текст", html: str = "") -> PageSnapshot:
    return PageSnapshot(
        url=url, final_url=url, ok=True, status_code=200, text=text, html=html,
    )


def test_repeated_footer_link_is_deduped():
    html = '<footer><a href="/privacy">Политика конфиденциальности</a></footer>'
    summary = run_site_checks([
        _page("https://client.ru/", html=html),
        _page("https://client.ru/about", html=html),
    ])
    policy = [f for f in summary.findings if f.check_id == "privacy/policy-link"]
    assert len(policy) == 1
    assert summary.pages_checked == summary.pages_ok == 2
    assert summary.families["privacy"]["ok"] == 1


def test_policy_page_content_is_checked():
    summary = run_site_checks([
        _page("https://client.ru/privacy", POLICY_TEXT,
              '<a href="/">На главную</a>'),
    ])
    assert any(
        f.check_id == "privacy/policy-content" and f.verdict is Verdict.OK
        for f in summary.findings
    )


def test_accessibility_checked_once_on_seed():
    html = "<html><body><img src='a.png'></body></html>"
    summary = run_site_checks([
        _page("https://client.ru/", html=html),
        _page("https://client.ru/about", html=html),
    ])
    a11y = [f for f in summary.findings if f.family == "a11y"]
    assert a11y
    assert all(f.evidence["page_url"] == "https://client.ru/" for f in a11y)


def test_language_findings_require_lexicon():
    page = _page("https://client.ru/", "Купите great товар со скидкой.")

    without = run_site_checks([page])
    assert not [f for f in without.findings if f.family == "lang"]

    with_lexicon = run_site_checks([page], lexicon=Lexicon())
    lang = [f for f in with_lexicon.findings if f.family == "lang"]
    assert len(lang) == 1  # одна сводка, а не сотня слов
    assert lang[0].evidence["total"] >= 1
    assert any(item["word"].lower() == "great" for item in lang[0].evidence["top"])
    assert with_lexicon.families["lang"]["violation"] == 1


def test_legal_priorities_puts_policy_first():
    findings = [
        AuditFinding(
            check_id="requisites/seller-info", family="requisites",
            verdict=Verdict.NEEDS_REVIEW, title="Неполные реквизиты",
            evidence={"candidate_urls": ["https://client.ru/about", "https://client.ru/contacts"]},
        ),
        AuditFinding(
            check_id="privacy/policy-link", family="privacy", verdict=Verdict.OK,
            title="Ссылка найдена", subject="https://client.ru/privacy",
        ),
    ]
    assert legal_priorities(findings) == [
        "https://client.ru/privacy", "https://client.ru/contacts", "https://client.ru/about",
    ]
