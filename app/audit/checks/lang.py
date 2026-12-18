"""Языковые проверки (ФЗ-168, ст. 10.1 ЗоЗПП, 38-ФЗ) в формате аудита."""
from __future__ import annotations

from app.analysis.engine import Finding as LanguageFinding
from app.analysis.engine import analyze_text, mask_code
from app.analysis.lexicon import Lexicon
from app.analysis.text import is_russian_text
from app.audit.finding import AuditFinding, Severity, Verdict
from app.audit.registry import Capability
from app.audit.snapshot import PageSnapshot

_SEVERITY = {
    "foreign_word": Severity.HIGH,
    "foreign_phrase": Severity.HIGH,
    "cyrillic_loanspelling": Severity.MEDIUM,
    "possible_trademark": Severity.LOW,
    "possible_name": Severity.LOW,
    "unrecognized_word": Severity.INFO,
}


class StateLanguageCheck:
    """Переносит текущий лингвистический движок в реестр проверок."""

    id = "lang/state-language"
    family = "lang"
    capabilities = frozenset({Capability.STATIC})

    def __init__(
        self,
        lexicon: Lexicon,
        *,
        exceptions: set[str] | None = None,
        trademarks: set[str] | None = None,
    ) -> None:
        self._lexicon = lexicon
        self._exceptions = exceptions
        self._trademarks = trademarks

    def run(self, snapshot: PageSnapshot) -> list[AuditFinding]:
        if not snapshot.ok or not snapshot.text.strip():
            return []
        analysis_text = mask_code(snapshot.text, snapshot.code_ranges)
        if not is_russian_text(analysis_text):
            return []
        findings = analyze_text(
            snapshot.text,
            self._lexicon,
            exceptions=self._exceptions,
            trademarks=self._trademarks,
            analysis_text=analysis_text,
        )
        return [self._to_audit(finding, snapshot) for finding in findings]

    def _to_audit(self, finding: LanguageFinding, snapshot: PageSnapshot) -> AuditFinding:
        location = next(
            (label for start, end, label in snapshot.locations
             if start <= finding.position < end),
            None,
        )
        block_hash = next(
            (key for start, end, key in snapshot.blocks
             if start <= finding.position < end),
            None,
        )
        return AuditFinding(
            check_id=self.id,
            family=self.family,
            verdict=Verdict.VIOLATION,
            title=finding.word,
            severity=_SEVERITY.get(finding.violation_type, Severity.MEDIUM),
            subject=finding.word,
            normal_form=finding.normal_form,
            category=finding.violation_type,
            confidence=finding.confidence,
            norm_ref=finding.norm_ref,
            context=finding.context,
            position=finding.position,
            evidence={
                "page_url": snapshot.final_url or snapshot.url,
                "location": location,
                "block_hash": block_hash,
            },
        )
