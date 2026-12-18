"""Согласие и трекеры: модели наблюдений, дифф и находки.

Сбор доказательств живёт в browser.py; здесь только логика, которую можно
тестировать без Chromium.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

from app.audit.finding import AuditFinding, Severity, Verdict
from app.audit.snapshot import PageSnapshot
from app.audit.trackers import (
    host_of,
    is_third_party,
    tracker_for_cookie,
    tracker_for_storage_key,
    tracker_name,
)

NORM_CONSENT = "ч. 1 ст. 9 152-ФЗ: согласие до обработки персональных данных"
NORM_COOKIE = "ст. 6 152-ФЗ: законное основание обработки cookie"

STATES = ("pre", "accept", "reject")


@dataclass(slots=True)
class BannerInfo:
    found: bool = False
    text: str = ""
    accept: bool = False
    reject: bool = False
    save: bool = False


@dataclass(slots=True)
class ConsentObservation:
    state: str
    snapshot: PageSnapshot
    banner: BannerInfo = field(default_factory=BannerInfo)
    clicked: str | None = None
    error: str | None = None


@dataclass(slots=True)
class ConsentAuditResult:
    url: str
    observations: dict[str, ConsentObservation]
    findings: list[AuditFinding]

    def to_dict(self) -> dict[str, Any]:
        return {
            "url": self.url,
            "observations": {
                state: {
                    "banner": asdict(obs.banner),
                    "clicked": obs.clicked,
                    "error": obs.error,
                    "snapshot": {
                        "ok": obs.snapshot.ok,
                        "status_code": obs.snapshot.status_code,
                        "final_url": obs.snapshot.final_url,
                        "text_length": len(obs.snapshot.text),
                        "requests": [asdict(r) for r in obs.snapshot.requests],
                        "cookies": [asdict(c) for c in obs.snapshot.cookies],
                        "storage": obs.snapshot.storage,
                        "service_workers": obs.snapshot.service_workers,
                    },
                }
                for state, obs in self.observations.items()
            },
            "findings": [
                {
                    **asdict(finding),
                    "verdict": str(finding.verdict),
                    "severity": str(finding.severity),
                }
                for finding in self.findings
            ],
        }


@dataclass(slots=True, frozen=True)
class TrackerHit:
    name: str
    hosts: tuple[str, ...] = ()
    requests: int = 0
    cookies: tuple[str, ...] = ()
    storage_keys: tuple[str, ...] = ()


def trackers_in(snapshot: PageSnapshot) -> dict[str, TrackerHit]:
    """Агрегирует известные трекеры по имени вендора."""
    acc: dict[str, dict[str, Any]] = {}

    def entry(name: str) -> dict[str, Any]:
        return acc.setdefault(name, {
            "hosts": set(), "requests": 0, "cookies": set(), "storage_keys": set(),
        })

    for request in snapshot.requests:
        host = host_of(request.url)
        if name := tracker_name(host):
            item = entry(name)
            item["hosts"].add(host)
            item["requests"] += 1
    for cookie in snapshot.cookies:
        if name := tracker_for_cookie(cookie.name) or tracker_name(cookie.domain):
            entry(name)["cookies"].add(cookie.name)
    for kind, items in snapshot.storage.items():
        for key in items:
            if name := tracker_for_storage_key(key):
                entry(name)["storage_keys"].add(f"{kind}:{key}")

    return {
        name: TrackerHit(
            name=name,
            hosts=tuple(sorted(data["hosts"])),
            requests=data["requests"],
            cookies=tuple(sorted(data["cookies"])),
            storage_keys=tuple(sorted(data["storage_keys"])),
        )
        for name, data in sorted(acc.items())
    }


def third_party_hosts(snapshot: PageSnapshot) -> list[str]:
    return sorted({
        host
        for request in snapshot.requests
        if (host := host_of(request.url)) and is_third_party(request.url, snapshot.url)
    })


def _finding(
    check: str, verdict: Verdict, title: str, **kwargs: Any,
) -> AuditFinding:
    return AuditFinding(
        check_id=f"consent/{check}", family="consent", verdict=verdict, title=title, **kwargs,
    )


def build_consent_findings(observations: dict[str, ConsentObservation]) -> list[AuditFinding]:
    pre = observations.get("pre")
    if pre is None or pre.error or not pre.snapshot.ok:
        detail = (pre.error or pre.snapshot.error) if pre else "Замер до согласия не выполнен"
        return [_finding(
            "capture", Verdict.NOT_CHECKED,
            "Не удалось снять страницу для аудита согласий",
            detail=detail or "", severity=Severity.INFO,
        )]

    findings: list[AuditFinding] = []
    pre_trackers = trackers_in(pre.snapshot)

    if pre.banner.found:
        findings.append(_finding(
            "banner", Verdict.OK, "Cookie-баннер найден",
            severity=Severity.INFO, detail=pre.banner.text[:500],
            evidence={"accept": pre.banner.accept, "reject": pre.banner.reject},
        ))
    else:
        findings.append(_finding(
            "banner", Verdict.NEEDS_REVIEW, "Cookie-баннер не найден автоматически",
            severity=Severity.LOW,
            detail="Возможно, баннер показывается по условию или устроен нестандартно.",
        ))

    if pre_trackers:
        findings.append(_finding(
            "trackers-before-consent", Verdict.VIOLATION,
            f"Трекеры до согласия: {len(pre_trackers)}",
            severity=Severity.HIGH,
            subject=", ".join(pre_trackers),
            norm_ref=NORM_CONSENT,
            detail="Счётчики загрузились до выбора пользователя.",
            evidence={"trackers": [asdict(hit) for hit in pre_trackers.values()]},
        ))
    else:
        hosts = third_party_hosts(pre.snapshot)
        if hosts:
            findings.append(_finding(
                "third-party-before-consent", Verdict.NEEDS_REVIEW,
                "Сторонние запросы до согласия без известных трекеров",
                severity=Severity.LOW,
                detail="Проверьте вручную: " + ", ".join(hosts[:10]),
                evidence={"hosts": hosts[:50]},
            ))
        else:
            findings.append(_finding(
                "trackers-before-consent", Verdict.OK,
                "Трекеры до согласия не обнаружены",
            ))

    if pre.banner.found:
        if not pre.banner.reject:
            findings.append(_finding(
                "reject-available", Verdict.VIOLATION,
                "В баннере нет кнопки отказа",
                severity=Severity.MEDIUM, norm_ref=NORM_CONSENT,
                detail="Пользователь может только согласиться.",
            ))
        else:
            reject = observations.get("reject")
            reject_trackers = (
                trackers_in(reject.snapshot) if reject and reject.snapshot.ok else {}
            )
            if reject_trackers:
                findings.append(_finding(
                    "trackers-after-reject", Verdict.VIOLATION,
                    f"Трекеры после отказа: {len(reject_trackers)}",
                    severity=Severity.HIGH,
                    subject=", ".join(reject_trackers),
                    norm_ref=NORM_COOKIE,
                    detail="Пользователь отказался, но обработка продолжилась.",
                    evidence={"trackers": [asdict(hit) for hit in reject_trackers.values()]},
                ))
            elif reject is not None:
                findings.append(_finding(
                    "trackers-after-reject", Verdict.OK,
                    "После отказа трекеры не обнаружены",
                ))

    accept = observations.get("accept")
    if accept is not None and accept.snapshot.ok:
        added = sorted(set(trackers_in(accept.snapshot)) - set(pre_trackers))
        findings.append(_finding(
            "accept-delta", Verdict.OK,
            f"После принятия добавились трекеры: {len(added)}" if added
            else "После принятия новых трекеров нет",
            severity=Severity.INFO, evidence={"trackers": added},
        ))

    return findings
