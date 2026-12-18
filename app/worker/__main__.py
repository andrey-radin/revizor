"""Воркер фоновых задач: поллит SQLite-очередь jobs и исполняет их.

Запуск: python -m app.worker
Держит в памяти лексикон и справочники — перечитывает при изменении БД.
"""
import asyncio
import logging
import signal
import sys
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.analysis.lexicon import Lexicon, load_lexicon
from app.audit.runner import run_site_audit
from app.config import settings
from app.db import SessionLocal, init_db
from app.jobs import claim_next, enqueue, finish_job
from app.models import Job, Scan
from app.scraper.site_scan import run_site_scan
from app.services import references

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("worker")

POLL_INTERVAL_S = 2.0
REFRESH_INTERVAL_S = 30.0  # периодическое обновление справочников
SCHEDULE_INTERVAL_S = 60.0  # проверка due-расписаний автопроверок


async def _maybe_schedule_scans() -> None:
    """Автопроверки: для каждой серии (stats.series_id) с rescan_hours
    запускаем новый скан, когда последний завершённый старше интервала.
    Новый скан — новая строка в scans: история и diff сохраняются."""
    async with SessionLocal() as s:
        rows = (
            await s.execute(
                select(Scan).where(Scan.stats.isnot(None))
            )
        ).scalars().all()

    now = datetime.now(timezone.utc)
    # series_key -> самый свежий скан серии (любой статус)
    latest: dict[str, Scan] = {}
    for sc in rows:
        st = sc.stats or {}
        rh = st.get("rescan_hours")
        if not rh:
            continue
        key = st.get("series_id") or sc.id
        cur = latest.get(key)
        if cur is None or sc.created_at > cur.created_at:
            latest[key] = sc

    for key, sc in latest.items():
        st = sc.stats or {}
        rh = int(st["rescan_hours"])
        # серия ещё работает — не дублируем
        if sc.status not in ("completed", "partial", "failed"):
            continue
        # SQLite может вернуть naive datetime — приводим к UTC
        finished = sc.finished_at or sc.created_at
        if finished.tzinfo is None:
            finished = finished.replace(tzinfo=timezone.utc)
        due = finished + timedelta(hours=rh)
        if now < due:
            continue
        async with SessionLocal() as s:
            # Пользователь мог отменить расписание после выборки серий.
            fresh = await s.get(Scan, sc.id)
            if (fresh is None or fresh.status not in ("completed", "partial", "failed")
                    or (fresh.stats or {}).get("rescan_hours") != rh):
                continue
            new_scan = Scan(
                id=str(uuid.uuid4()),
                url=sc.url,
                status="queued",
                max_depth=sc.max_depth,
                max_pages=sc.max_pages,
                render_mode=sc.render_mode,
                stats={
                    "pages_processed": 0,
                    "total_violations": 0,
                    "queue_size": 0,
                    "rescan_hours": rh,
                    "series_id": key,
                },
            )
            s.add(new_scan)
            await s.flush()
            job = await enqueue(s, "scan_site", {"scan_id": new_scan.id})
            new_scan.job_id = job.id
            await s.commit()
        logger.info(
            "scheduled rescan: series %s -> new scan %s (%s)",
            key[:8], new_scan.id[:8], sc.url,
        )


async def _dispatch(job: Job, lexicon: Lexicon) -> str:
    if job.type == "scan_site":
        scan_id = job.payload.get("scan_id")
        if not scan_id:
            return "failed"
        status = await run_site_scan(scan_id, job.id, lexicon)
        return status
    if job.type == "site_audit":
        audit_id = job.payload.get("audit_id")
        if not audit_id:
            return "failed"
        return await run_site_audit(audit_id, lexicon)
    logger.error("unknown job type: %s", job.type)
    return "failed"


async def main() -> None:
    await init_db()

    async with SessionLocal() as s:
        lexicon = await load_lexicon(s)
        await references.load_references(s)

    logger.info("worker started, polling jobs every %.1fs", POLL_INTERVAL_S)

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:
            pass  # Windows

    last_refresh = asyncio.get_running_loop().time()
    last_schedule = 0.0
    while not stop.is_set():
        try:
            async with SessionLocal() as s:
                job = await claim_next(s)
                await s.commit()

            now = asyncio.get_running_loop().time()
            if now - last_refresh >= REFRESH_INTERVAL_S:
                async with SessionLocal() as s:
                    await references.load_references(s, force=True)
                last_refresh = now
            if now - last_schedule >= SCHEDULE_INTERVAL_S:
                try:
                    await _maybe_schedule_scans()
                except Exception as e:
                    logger.exception("scheduler error: %s", e)
                last_schedule = now

            if job is None:
                try:
                    await asyncio.wait_for(stop.wait(), timeout=POLL_INTERVAL_S)
                except asyncio.TimeoutError:
                    pass
                continue

            logger.info("job %s (%s) started", job.id, job.type)
            try:
                final = await _dispatch(job, lexicon)
                async with SessionLocal() as s:
                    await finish_job(s, job.id, final)
                    await s.commit()
                logger.info("job %s finished: %s", job.id, final)
            except Exception as e:
                logger.exception("job %s failed: %s", job.id, e)
                async with SessionLocal() as s:
                    await finish_job(s, job.id, "failed", error=str(e))
                    if job.type == "scan_site" and job.payload.get("scan_id"):
                        scan = await s.get(Scan, job.payload["scan_id"])
                        if scan and scan.status in ("queued", "running", "pause_requested", "stop_requested"):
                            scan.status = "failed"
                            scan.finished_at = datetime.now(timezone.utc)
                            scan.stats = {**scan.stats, "status_detail": "processing_error"}
                    await s.commit()
        except Exception as e:
            logger.exception("worker loop error: %s", e)
            await asyncio.sleep(POLL_INTERVAL_S)

    logger.info("worker stopped")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        sys.exit(0)
