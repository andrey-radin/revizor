"""Статические проверки по страницам, собранным обходом."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.analysis.lexicon import Lexicon
from app.audit.checks import run_static_checks
from app.audit.checks.accessibility import AccessibilityCheck
from app.audit.checks.lang import StateLanguageCheck
from app.audit.checks.privacy import PolicyContentCheck
from app.audit.checks.requisites import rank_candidate_links
from app.audit.finding import AuditFinding, Severity, Verdict
from app.audit.snapshot import PageSnapshot

_POLICY_URL = re.compile(
    r"(privacy|policy|confidential|personal[-_]?data|политик|конфиденц)", re.I,
)


@dataclass(slots=True)
class SiteCheckSummary:
    pages_checked: int = 0
    pages_ok: int = 0
    findings: list[AuditFinding] = field(default_factory=list)
    families: dict[str, dict[str, int]] = field(default_factory=dict)


def legal_priorities(findings: list[AuditFinding]) -> list[str]:
    """Ссылки на политику и реквизиты, которые обход должен открыть первыми."""
    policies = [
        finding.subject for finding in findings
        if finding.check_id == "privacy/policy-link"
        and finding.verdict is Verdict.OK and finding.subject
    ]
    requisites: list[str] = []
    for finding in findings:
        if finding.check_id == "requisites/seller-info":
            requisites.extend(
                rank_candidate_links(list(finding.evidence.get("candidate_urls") or []))
            )
    return list(dict.fromkeys(policies + requisites))[:5]


def _is_policy_page(snapshot: PageSnapshot) -> bool:
    return bool(_POLICY_URL.search(snapshot.final_url or snapshot.url))


def _lang_summary(findings: list[AuditFinding]) -> AuditFinding | None:
    """Одна сводка вместо сотен слов: топ частых, счётчики и страницы."""
    if not findings:
        return None
    grouped: dict[tuple[str, str], dict] = {}
    pages: set[str] = set()
    for finding in findings:
        key = (finding.normal_form or finding.subject.lower(), finding.category)
        item = grouped.setdefault(key, {
            "word": finding.subject,
            "normal_form": finding.normal_form,
            "type": finding.category,
            "count": 0,
            "confidence": 0.0,
        })
        item["count"] += 1
        item["confidence"] = max(item["confidence"], finding.confidence)
        if page := finding.evidence.get("page_url"):
            pages.add(page)
    top = sorted(grouped.values(), key=lambda i: (-i["count"], -i["confidence"]))[:20]
    return AuditFinding(
        check_id="lang/state-language", family="lang", verdict=Verdict.VIOLATION,
        title=f"Языковые замечания: {len(findings)}",
        severity=Severity.MEDIUM,
        subject=", ".join(item["word"] for item in top[:8]),
        norm_ref="ФЗ №53-ФЗ «О государственном языке РФ»",
        detail=(
            f"Уникальных слов и выражений: {len(grouped)} · страниц с замечаниями: {len(pages)}. "
            "Показаны самые частые; подробный разбор — в отчёте проверки языка."
        ),
        evidence={"total": len(findings), "unique": len(grouped), "pages": len(pages), "top": top},
    )


def run_site_checks(
    pages: list[PageSnapshot],
    *,
    lexicon: Lexicon | None = None,
    exceptions: set[str] | None = None,
    trademarks: set[str] | None = None,
) -> SiteCheckSummary:
    summary = SiteCheckSummary(pages_checked=len(pages))
    collected: list[AuditFinding] = []
    lang_findings: list[AuditFinding] = []
    lang_check = (
        StateLanguageCheck(lexicon, exceptions=exceptions, trademarks=trademarks)
        if lexicon is not None else None
    )
    first_ok = True
    for snapshot in pages:
        if not snapshot.ok:
            continue
        summary.pages_ok += 1
        collected.extend(run_static_checks(snapshot))
        # Доступность проверяем на стартовой странице: там же самое
        # показательное меню и формы, а не на каждой статье.
        if first_ok:
            collected.extend(AccessibilityCheck().run(snapshot))
            first_ok = False
        if lang_check is not None:
            lang_findings.extend(lang_check.run(snapshot))
        if _is_policy_page(snapshot):
            collected.extend(PolicyContentCheck().run(snapshot))
    if lang_summary := _lang_summary(lang_findings):
        collected.append(lang_summary)

    seen: set[tuple] = set()
    for finding in collected:
        key = (
            finding.check_id, str(finding.verdict), finding.title, finding.subject,
            finding.evidence.get("action"),
        )
        if key in seen:
            continue
        seen.add(key)
        summary.findings.append(finding)
        family = summary.families.setdefault(finding.family, {})
        verdict = str(finding.verdict)
        family[verdict] = family.get(verdict, 0) + 1
    return summary
