"""Проверки 152-ФЗ по HTML: политика и формы."""
from app.audit.checks.privacy import OfferCheck, PolicyContentCheck, PrivacyCheck
from app.audit.finding import Verdict
from app.audit.snapshot import PageSnapshot

_POLICY_PAGE = """Политика конфиденциальности
Оператор: ООО «Пример», ИНН 7700000000.
Цели обработки: оформление заказов и поддержка.
Правовые основания: договор и согласие пользователя.
Перечень обрабатываемых персональных данных: имя, телефон, e-mail, IP-адрес.
Способы обработки: автоматизированная и неавтоматизированная обработка.
Сроки хранения: до отзыва согласия, но не дольше 3 лет.
Права субъекта: можно отозвать согласие и требовать удаления данных.
"""


def _snap(html: str, url: str = "https://client.ru/") -> PageSnapshot:
    return PageSnapshot(
        url=url, final_url=url, ok=True, status_code=200, html=html,
    )


def _form_findings(html: str):
    return [
        finding for finding in PrivacyCheck().run(_snap(html))
        if finding.check_id == "privacy/form-consent"
    ]


def test_policy_link_found():
    findings = PrivacyCheck().run(_snap(
        '<footer><a href="/privacy">Политика конфиденциальности</a></footer>'
    ))
    policy = next(f for f in findings if f.check_id == "privacy/policy-link")
    assert policy.verdict is Verdict.OK
    assert policy.subject == "https://client.ru/privacy"


def test_policy_link_by_short_label():
    findings = PrivacyCheck().run(_snap(
        '<footer><a href="https://account.client.ru/info/confidential/">Конфиденциальность</a></footer>'
    ))
    policy = next(f for f in findings if f.check_id == "privacy/policy-link")
    assert policy.verdict is Verdict.OK
    assert policy.subject == "https://account.client.ru/info/confidential/"


def test_offer_link_found():
    findings = OfferCheck().run(_snap('<a href="/offer">Публичная оферта</a>'))
    assert findings[0].verdict is Verdict.OK
    assert findings[0].subject == "https://client.ru/offer"


def test_offer_link_missing_is_review():
    findings = OfferCheck().run(_snap('<a href="/about">О компании</a>'))
    assert findings[0].verdict is Verdict.NEEDS_REVIEW


def test_policy_link_missing_is_review():
    findings = PrivacyCheck().run(_snap("<footer>Контакты</footer>"))
    policy = next(f for f in findings if f.check_id == "privacy/policy-link")
    assert policy.verdict is Verdict.NEEDS_REVIEW


def test_form_without_consent_is_violation():
    findings = _form_findings(
        '<form action="/subscribe"><input type="email" name="email">'
        "<button>Отправить</button></form>"
    )
    assert len(findings) == 1
    assert findings[0].verdict is Verdict.VIOLATION
    assert "email" in findings[0].subject
    assert findings[0].evidence["policy_link"] is False


def test_form_with_consent_checkbox_is_ok():
    findings = _form_findings(
        '<form><input type="email" name="email">'
        '<label><input type="checkbox" name="pd"> '
        "Согласен на обработку персональных данных</label></form>"
    )
    assert len(findings) == 1
    assert findings[0].verdict is Verdict.OK
    assert findings[0].evidence["consent_checkbox"] is True


def test_form_with_consent_text_is_ok():
    findings = _form_findings(
        '<form><input name="phone" type="tel">'
        "<button>Отправить</button>"
        "<p>Нажимая кнопку, вы соглашаетесь на обработку персональных данных.</p></form>"
    )
    assert len(findings) == 1
    assert findings[0].verdict is Verdict.OK
    assert findings[0].evidence["consent_text"] is True


def test_non_personal_form_is_ignored():
    assert _form_findings(
        '<form role="search"><input name="q"><button>Найти</button></form>'
    ) == []


def test_no_html_is_not_checked():
    findings = PrivacyCheck().run(PageSnapshot(url="https://client.ru", ok=True))
    assert findings[0].verdict is Verdict.NOT_CHECKED


# --- Страница политики --------------------------------------------------------
def _policy_page(text: str = _POLICY_PAGE, *, ok: bool = True, status: int = 200) -> PageSnapshot:
    return PageSnapshot(
        url="https://client.ru/privacy", final_url="https://client.ru/privacy",
        ok=ok, status_code=status, text=text,
    )


def test_policy_content_ok():
    findings = PolicyContentCheck().run(_policy_page())
    assert findings[0].verdict is Verdict.OK
    assert not [f for f in findings if f.check_id == "privacy/policy-sections"]


def test_policy_content_missing_sections():
    text = ("Политика конфиденциальности. Оператор: ООО «Пример». "
            + "Подробности по запросу. " * 10)
    findings = PolicyContentCheck().run(_policy_page(text))
    sections = next(f for f in findings if f.check_id == "privacy/policy-sections")
    assert sections.verdict is Verdict.NEEDS_REVIEW
    assert "права субъекта" in sections.evidence["missing"]


def test_policy_content_not_a_policy():
    findings = PolicyContentCheck().run(_policy_page("О компании. " + "Мы делаем мебель. " * 30))
    assert findings[0].check_id == "privacy/policy-content"
    assert findings[0].verdict is Verdict.NEEDS_REVIEW


def test_policy_content_404_is_violation():
    findings = PolicyContentCheck().run(PageSnapshot(
        url="https://client.ru/privacy", ok=False, status_code=404,
    ))
    assert findings[0].verdict is Verdict.VIOLATION


def test_policy_content_timeout_not_checked():
    findings = PolicyContentCheck().run(PageSnapshot(
        url="https://client.ru/privacy", ok=False, reason="timeout",
    ))
    assert findings[0].verdict is Verdict.NOT_CHECKED
