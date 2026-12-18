"""Сравнение двух прогонов аудита по идентификаторам проверок.

Сравниваем на уровне check_id и вердиктов, а не отдельных слов: заголовки
сводок меняются от прогона к прогону, а идентификатор проверки стабилен.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from app.audit.finding import AuditFinding

VERDICTS = ("violation", "needs_review", "not_checked", "ok")
_STATUS_ORDER = {"worsened": 0, "new": 1, "improved": 2, "fixed": 3, "common": 4}


@dataclass(slots=True)
class AuditDiffItem:
    check_id: str
    title: str
    status: str
    current: dict[str, int]
    baseline: dict[str, int]


@dataclass(slots=True)
class AuditDiff:
    items: list[AuditDiffItem] = field(default_factory=list)

    def counts(self) -> dict[str, int]:
        out = {status: 0 for status in _STATUS_ORDER}
        for item in self.items:
            out[item.status] += 1
        return out


def _group(findings: list[AuditFinding]) -> dict[str, Counter]:
    groups: dict[str, Counter] = {}
    for finding in findings:
        groups.setdefault(finding.check_id, Counter())[str(finding.verdict)] += 1
    return groups


def _status(current: Counter, baseline: Counter) -> str:
    if not baseline:
        return "new"
    if not current:
        return "fixed"
    for verdict in ("violation", "needs_review", "not_checked"):
        if current.get(verdict, 0) != baseline.get(verdict, 0):
            return "worsened" if current.get(verdict, 0) > baseline.get(verdict, 0) else "improved"
    return "common"


def _title(findings: list[AuditFinding]) -> str:
    for verdict in ("violation", "needs_review", "not_checked", "ok"):
        for finding in findings:
            if str(finding.verdict) == verdict:
                return finding.title
    return findings[0].title if findings else ""


def compare_audits(
    current: list[AuditFinding], baseline: list[AuditFinding],
) -> AuditDiff:
    cur, base = _group(current), _group(baseline)
    items: list[AuditDiffItem] = []
    for check_id in set(cur) | set(base):
        c, b = cur.get(check_id, Counter()), base.get(check_id, Counter())
        items.append(AuditDiffItem(
            check_id=check_id,
            title=(_title([f for f in current if f.check_id == check_id])
                   or _title([f for f in baseline if f.check_id == check_id])),
            status=_status(c, b),
            current={v: c.get(v, 0) for v in VERDICTS if c.get(v)},
            baseline={v: b.get(v, 0) for v in VERDICTS if b.get(v)},
        ))
    items.sort(key=lambda item: (_STATUS_ORDER[item.status], item.check_id))
    return AuditDiff(items=items)
