"""Выполнение аудита согласий в воркере и сохранение результата."""
from __future__ import annotations

import logging
from dataclasses import asdict
from datetime import datetime, timezone

from sqlalchemy import delete

from app.analysis.lexicon import Lexicon
from app.audit.browser import BrowserConsentAuditor
from app.audit.checks import run_static_checks
from app.audit.consent import ConsentAuditResult
from app.audit.crawl import CrawlLimits, crawl_site
from app.audit.finding import AuditFinding as AuditFindingData
from app.audit.finding import Severity, Verdict
from app.audit.site import legal_priorities, run_site_checks
from app.config import settings
from app.db import SessionLocal
from app.models import AuditFinding, AuditRun
from app.services import references

logger = logging.getLogger(__name__)


def _save_screenshots(audit_id: str, result: ConsentAuditResult) -> dict[str, bool]:
    """PNG состояний на диск: в SQLite их хранить незачем."""
    saved: dict[str, bool] = {}
    for state, observation in result.observations.items():
        shot = observation.snapshot.screenshot
        if not shot:
            saved[state] = False
            continue
        folder = settings.audit_shots_dir / audit_id
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{state}.png").write_bytes(shot)
        saved[state] = True
    return saved


def _stats(
    result: ConsentAuditResult,
    extra: dict | None = None,
    screenshots: dict[str, bool] | None = None,
) -> dict:
    verdicts: dict[str, int] = {}
    for finding in result.findings:
        key = str(finding.verdict)
        verdicts[key] = verdicts.get(key, 0) + 1
    payload = {
        "observations": {
            state: {
                "ok": observation.snapshot.ok,
                "requests": len(observation.snapshot.requests),
                "cookies": len(observation.snapshot.cookies),
                "banner": asdict(observation.banner),
                "clicked": observation.clicked,
                "error": observation.error,
                "screenshot": bool((screenshots or {}).get(state)),
            }
            for state, observation in result.observations.items()
        },
        "verdicts": verdicts,
    }
    if extra:
        payload.update(extra)
    return payload


def _status(result: ConsentAuditResult) -> str:
    pre = result.observations.get("pre")
    if pre is None or not pre.snapshot.ok:
        return "failed"
    if any(observation.error for observation in result.observations.values()):
        return "partial"
    return "completed"


def _stop_reader(audit_id: str):
    async def should_stop() -> bool:
        async with SessionLocal() as session:
            run = await session.get(AuditRun, audit_id)
            return run is None or run.status in ("stop_requested", "stopped")
    return should_stop


async def run_site_audit(audit_id: str, lexicon: Lexicon | None = None) -> str:
    """Исполняет прогон и записывает находки. Возвращает финальный статус.

    lexicon передаёт воркер: он уже держит словари в памяти.
    """
    async with SessionLocal() as session:
        run = await session.get(AuditRun, audit_id)
        if run is None:
            return "failed"
        url = run.url
        viewport = (run.stats or {}).get("viewport", "desktop")
        run.status = "running"
        run.started_at = run.started_at or datetime.now(timezone.utc)
        run.error = None
        await session.commit()

    should_stop = _stop_reader(audit_id)
    extra: dict = {"viewport": viewport}
    screenshots: dict[str, bool] = {}
    try:
        result = await BrowserConsentAuditor(viewport=viewport).run(
            url, should_stop=should_stop,
        )
        screenshots = _save_screenshots(audit_id, result)
    except Exception as exc:  # браузер и чужие страницы ошибаются часто
        logger.exception("site audit %s failed", audit_id)
        async with SessionLocal() as session:
            run = await session.get(AuditRun, audit_id)
            if run is not None:
                run.status = "failed"
                run.error = f"{type(exc).__name__}: {exc}"[:1000]
                run.finished_at = datetime.now(timezone.utc)
                await session.commit()
        return "failed"

    pre = result.observations.get("pre")
    if pre is not None and pre.snapshot.ok and not await should_stop():
        try:
            priorities = legal_priorities(run_static_checks(pre.snapshot))
            pages = await crawl_site(
                pre.snapshot.final_url or pre.snapshot.url,
                seed=pre.snapshot,
                priorities=priorities,
                limits=CrawlLimits(
                    max_pages=settings.audit_max_pages,
                    render_mode=settings.audit_render_mode,
                ),
                should_stop=should_stop,
            )
            site = run_site_checks(
                pages, lexicon=lexicon,
                exceptions=references.get_exceptions(),
                trademarks=references.get_trademarks(),
            )
            result.findings.extend(site.findings)
            extra.update({
                "pages_checked": site.pages_checked,
                "pages_ok": site.pages_ok,
                "families": site.families,
            })
        except Exception as exc:  # вспомогательные проверки не роняют прогон
            logger.exception("site audit %s: static checks failed", audit_id)
            result.findings.append(AuditFindingData(
                check_id="audit/static-checks", family="audit",
                verdict=Verdict.NOT_CHECKED,
                title="Статические проверки не выполнены",
                severity=Severity.INFO,
                detail=f"{type(exc).__name__}: {exc}"[:300],
            ))
            extra["static_error"] = f"{type(exc).__name__}: {exc}"[:300]

    status = _status(result)
    async with SessionLocal() as session:
        run = await session.get(AuditRun, audit_id)
        if run is None:
            return "failed"
        if run.status in ("stop_requested", "stopped"):
            status = "stopped"
        await session.execute(delete(AuditFinding).where(AuditFinding.audit_id == audit_id))
        for finding in result.findings:
            session.add(AuditFinding(
                audit_id=audit_id,
                check_id=finding.check_id,
                family=finding.family,
                verdict=str(finding.verdict),
                severity=str(finding.severity),
                title=finding.title,
                subject=finding.subject,
                normal_form=finding.normal_form,
                category=finding.category,
                confidence=finding.confidence,
                detail=finding.detail,
                norm_ref=finding.norm_ref,
                context=finding.context,
                position=finding.position,
                evidence=finding.evidence,
            ))
        run.stats = _stats(result, extra, screenshots)
        run.status = status
        run.error = None if status == "stopped" else next(
            (observation.error for observation in result.observations.values()
             if observation.error),
            None,
        )
        run.finished_at = datetime.now(timezone.utc)
        await session.commit()
    logger.info("site audit %s finished: %s", audit_id, status)
    return status
