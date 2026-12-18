"""Реквизиты продавца по ст. 10.1 ЗоЗПП."""
from app.audit.checks.requisites import RequisitesCheck, rank_candidate_links
from app.audit.finding import Verdict
from app.audit.snapshot import PageSnapshot


def _snap(text: str, html: str = "", url: str = "https://client.ru/") -> PageSnapshot:
    return PageSnapshot(
        url=url, final_url=url, ok=True, status_code=200, text=text, html=html,
    )


def test_all_requisites_found():
    text = ("ООО «Ромашка». ИНН 7700000000, ОГРН 1027700000000. "
            "Адрес: г. Москва, ул. Примерная, д. 1. "
            "Телефон +7 999 123-45-67, sale@example.ru")
    finding = RequisitesCheck().run(_snap(text))[0]
    assert finding.verdict is Verdict.OK
    assert set(finding.evidence["found"]) == {
        "наименование", "ИНН", "ОГРН", "адрес", "контакты",
    }


def test_partial_requisites_are_review():
    finding = RequisitesCheck().run(_snap("ООО «Ромашка», телефон +7 999 123-45-67"))[0]
    assert finding.verdict is Verdict.NEEDS_REVIEW
    assert "ИНН" in finding.evidence["missing"]


def test_candidate_links_in_evidence():
    html = '<footer><a href="/contacts">Контакты</a></footer>'
    finding = RequisitesCheck().run(_snap("Добро пожаловать", html=html))[0]
    assert finding.evidence["candidate_urls"] == ["https://client.ru/contacts"]


def test_no_text_not_checked():
    finding = RequisitesCheck().run(PageSnapshot(url="https://client.ru", ok=True))[0]
    assert finding.verdict is Verdict.NOT_CHECKED


def test_rank_prefers_contacts():
    ranked = rank_candidate_links([
        "https://client.ru/about", "https://client.ru/requisites", "https://client.ru/contacts",
    ])
    assert ranked[0] == "https://client.ru/contacts"
