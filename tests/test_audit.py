"""Фундамент аудита: снимок, находки и реестр проверок."""
import pytest

from app.analysis.engine import analyze_text
from app.analysis.lexicon import Lexicon
from app.audit import AuditFinding, Capability, CheckRegistry, PageSnapshot, Verdict
from app.audit.checks.lang import StateLanguageCheck
from app.scraper.site_scan import FetchResult


class _Probe:
    """Минимальная проверка для тестов реестра."""

    family = "probe"

    def __init__(self, check_id: str, capabilities: set[Capability]):
        self.id = check_id
        self.capabilities = frozenset(capabilities)
        self.calls = 0

    def run(self, snapshot: PageSnapshot) -> list[AuditFinding]:
        self.calls += 1
        return [AuditFinding(
            check_id=self.id, family=self.family, verdict=Verdict.OK, title="ok",
        )]


def _snapshot(text: str) -> PageSnapshot:
    return PageSnapshot(url="https://example.test", ok=True, status_code=200, text=text,
                        locations=[(0, len(text), "body")])


def test_registry_rejects_duplicate_ids():
    registry = CheckRegistry()
    registry.register(StateLanguageCheck(Lexicon()))
    with pytest.raises(ValueError, match="уже зарегистрирована"):
        registry.register(StateLanguageCheck(Lexicon()))


def test_registry_runs_only_available_capabilities():
    registry = CheckRegistry()
    static = registry.register(_Probe("probe/static", {Capability.STATIC}))
    consent = registry.register(_Probe("probe/consent", {Capability.CONSENT}))

    findings = registry.run(_snapshot("текст"), {Capability.STATIC})

    assert [f.check_id for f in findings] == ["probe/static"]
    assert static.calls == 1
    assert consent.calls == 0


def test_snapshot_from_fetch_preserves_page_structure():
    fetch = FetchResult(
        url="https://example.test/a", ok=True, status_code=200, text="Купите great товар",
        links=["https://example.test/b"], locations=[(0, 13, "body")],
        blocks=[(0, 13, "block-1")], code_ranges=[(14, 19)], dynamic=True,
        engine="browser",
    )

    snapshot = PageSnapshot.from_fetch(fetch, elapsed_ms=12)

    assert snapshot.url == fetch.url
    assert snapshot.text == fetch.text
    assert snapshot.links == fetch.links
    assert snapshot.locations == fetch.locations
    assert snapshot.blocks == fetch.blocks
    assert snapshot.code_ranges == fetch.code_ranges
    assert snapshot.fetch_engine == "browser"
    assert snapshot.dynamic is True
    assert snapshot.elapsed_ms == 12


def test_language_check_matches_engine_findings():
    lexicon = Lexicon()
    text = "Купите great товар со скидкой."

    expected = analyze_text(text, lexicon)
    actual = StateLanguageCheck(lexicon).run(_snapshot(text))

    assert [(f.subject, f.normal_form, f.category, f.confidence, f.norm_ref)
            for f in actual] == [
        (f.word, f.normal_form, f.violation_type, f.confidence, f.norm_ref)
        for f in expected
    ]
    assert actual, "проверка должна найти латинское слово"
    assert all(f.verdict is Verdict.VIOLATION for f in actual)
    assert all(f.check_id == "lang/state-language" for f in actual)
    assert actual[0].evidence["location"] == "body"


def test_language_check_skips_failed_empty_or_non_russian_page():
    check = StateLanguageCheck(Lexicon())

    assert check.run(PageSnapshot(url="https://example.test", ok=False)) == []
    assert check.run(_snapshot("   ")) == []
    assert check.run(_snapshot("Buy great products here")) == []
