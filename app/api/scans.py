"""API сканирований сайтов."""
import asyncio
import json
import logging
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.responses import StreamingResponse
from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import SessionLocal, get_db
from app.jobs import enqueue
from app.models import Job, Page, Scan, Violation
from app.schemas import (
    PageOut,
    ScanCreate,
    ScanDetail,
    ScanDiffItem,
    ScanDiffOut,
    ScanGroupedItem,
    ScanOut,
    ViolationOut,
)
from app.services import export as export_svc
from app.services.urls import normalize_url
from app.config import settings

logger = logging.getLogger(__name__)
router = APIRouter()


def _validate_url(url: str) -> str:
    try:
        return normalize_url(url)
    except ValueError:
        raise HTTPException(status_code=400, detail="Некорректный URL") from None


@router.post("/scans", response_model=ScanOut, status_code=201)
async def create_scan(body: ScanCreate, db: AsyncSession = Depends(get_db)) -> ScanOut:
    url = _validate_url(body.url)
    max_depth = min(body.max_depth, settings.max_depth_limit)
    max_pages = min(body.max_pages, settings.max_pages_limit)

    stats = {"pages_processed": 0, "total_violations": 0, "queue_size": 0}
    if body.rescan_hours:
        # series_id связывает автопроверки в цепочку — diff работает
        # между любыми двумя сканами серии
        stats["rescan_hours"] = body.rescan_hours
        stats["series_id"] = "pending"  # подставим id после flush

    scan = Scan(
        id=str(uuid.uuid4()),
        url=url,
        status="queued",
        max_depth=max_depth,
        max_pages=max_pages,
        render_mode=body.render_mode,
        stats=stats,
    )
    db.add(scan)
    await db.flush()
    if body.rescan_hours:
        scan.stats = {**stats, "series_id": scan.id}

    job = await enqueue(db, "scan_site", {"scan_id": scan.id})
    scan.job_id = job.id
    await db.commit()
    await db.refresh(scan)
    logger.info("scan %s created (job %s) for %s", scan.id, job.id, url)
    return ScanOut.model_validate(scan)


@router.get("/scans", response_model=list[ScanOut])
async def list_scans(db: AsyncSession = Depends(get_db)) -> list[ScanOut]:
    rows = (
        await db.execute(select(Scan).order_by(Scan.created_at.desc()).limit(200))
    ).scalars().all()
    return [ScanOut.model_validate(r) for r in rows]


@router.get("/scans/{scan_id}", response_model=ScanDetail)
async def get_scan(scan_id: str, db: AsyncSession = Depends(get_db)) -> ScanDetail:
    scan = await db.get(Scan, scan_id)
    if scan is None:
        raise HTTPException(status_code=404, detail="Скан не найден")

    # Счётчики нарушений по страницам — один GROUP BY запрос
    counts = dict(
        (
            await db.execute(
                select(Violation.page_id, func.count())
                .where(Violation.scan_id == scan_id)
                .group_by(Violation.page_id)
            )
        ).all()
    )
    pages = (
        await db.execute(
            select(Page).where(Page.scan_id == scan_id).order_by(Page.depth, Page.url)
        )
    ).scalars().all()

    out = ScanOut.model_validate(scan)
    detail = ScanDetail(**out.model_dump())
    detail.pages = [
        PageOut.model_validate(p).model_copy(update={"violations_count": counts.get(p.id, 0)})
        for p in pages
    ]
    return detail


# SQLite не поддерживает COUNT(DISTINCT) OVER — группировка через GROUP BY.
# «Голые» колонки (word, context, page_url) берутся из произвольной строки
# группы — это и есть «пример» нарушения.
_GROUPED_SQL = text(
    """
    WITH repeated AS (
        SELECT normal_form, violation_type, block_hash
        FROM violations
        WHERE scan_id = :sid AND block_hash IS NOT NULL
        GROUP BY normal_form, violation_type, block_hash
        HAVING COUNT(DISTINCT page_id) > 1
    )
    SELECT v.normal_form, v.violation_type, v.word,
           MAX(v.confidence) AS confidence, v.norm_ref,
           v.context, p.url AS page_url,
           GROUP_CONCAT(DISTINCT v.location) AS locations,
           COUNT(DISTINCT r.block_hash) AS repeated_blocks,
           COUNT(DISTINCT CASE WHEN r.block_hash IS NOT NULL THEN v.page_id END) AS repeated_pages,
           COUNT(*) AS cnt, COUNT(DISTINCT v.page_id) AS pc
    FROM violations v
    LEFT JOIN pages p ON p.id = v.page_id
    LEFT JOIN repeated r ON r.block_hash = v.block_hash AND r.normal_form = v.normal_form
                        AND r.violation_type = v.violation_type
    WHERE v.scan_id = :sid
    GROUP BY v.normal_form, v.violation_type
    ORDER BY cnt DESC, pc DESC
    LIMIT 1000
    """
)


async def _grouped_dicts(db: AsyncSession, scan_id: str) -> list[dict]:
    rows = (await db.execute(_GROUPED_SQL, {"sid": scan_id})).mappings().all()
    return [
        {
            "word": r["word"],
            "normal_form": r["normal_form"],
            "violation_type": r["violation_type"],
            "confidence": r["confidence"],
            "norm_ref": r["norm_ref"],
            "count": r["cnt"],
            "page_count": r["pc"],
            "example_context": r["context"] or "",
            "example_url": r["page_url"],
            "locations": sorted(r["locations"].split(",")) if r["locations"] else [],
            "repeated_blocks": r["repeated_blocks"],
            "repeated_pages": r["repeated_pages"],
        }
        for r in rows
    ]


@router.get("/scans/{scan_id}/grouped", response_model=list[ScanGroupedItem])
async def get_scan_grouped(scan_id: str, db: AsyncSession = Depends(get_db)) -> list[ScanGroupedItem]:
    """Группировка нарушений силами SQL — без выгрузки всех строк."""
    exists = await db.get(Scan, scan_id)
    if exists is None:
        raise HTTPException(status_code=404, detail="Скан не найден")
    return [ScanGroupedItem(**g) for g in await _grouped_dicts(db, scan_id)]


@router.get("/scans/{scan_id}/export")
async def export_scan(
    scan_id: str,
    db: AsyncSession = Depends(get_db),
    format: str = Query("xlsx", pattern="^(xlsx|pdf)$"),
) -> Response:
    """Экспорт отчёта: xlsx (Excel) или pdf."""
    scan = await db.get(Scan, scan_id)
    if scan is None:
        raise HTTPException(status_code=404, detail="Скан не найден")

    grouped = await _grouped_dicts(db, scan_id)
    rows = export_svc.build_rows(grouped)
    stats = scan.stats
    status = {
        "completed": "Завершена", "partial": "Завершена частично", "failed": "Ошибка проверки",
        "stopped": "Остановлена", "paused": "На паузе", "queued": "В очереди",
    }.get(scan.status, "Проверка продолжается")
    meta = f"{status} · Обработано страниц: {stats.get('pages_processed', 0)}"
    if "pages_analyzed" in stats:
        meta += (f" · Проверено: {stats['pages_analyzed']} · Пропущено: {stats.get('pages_skipped', 0)}"
                 f" · Ошибок: {stats.get('pages_failed', 0)}")
        if stats.get("limit_reached"):
            meta += " · Достигнут лимит страниц"
        if stats.get("sitemap_timeout"):
            meta += " · Карта сайта не ответила вовремя"
        if stats.get("render_warnings"):
            meta += f" · Возможна неполная загрузка в браузере: {stats['render_warnings']} стр."
    else:
        meta += " · Точный охват неизвестен"
    meta += f" · Замечаний: {stats.get('total_violations', 0)}"
    slug = scan_id[:8]

    if format == "xlsx":
        content = export_svc.to_xlsx(scan.url, rows, meta)
        media = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        ext = "xlsx"
    else:
        content = export_svc.to_pdf(scan.url, rows, meta)
        media = "application/pdf"
        ext = "pdf"

    return Response(
        content=content,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="revizor-report-{slug}.{ext}"'},
    )


@router.post("/scans/{scan_id}/unschedule", response_model=dict)
async def unschedule_scan(scan_id: str, db: AsyncSession = Depends(get_db)) -> dict:
    """Отключить автопроверку для всей серии сканов этого URL."""
    scan = await db.get(Scan, scan_id)
    if scan is None:
        raise HTTPException(status_code=404, detail="Скан не найден")
    series = (scan.stats or {}).get("series_id") or scan.id

    rows = (
        await db.execute(select(Scan).where(Scan.url == scan.url))
    ).scalars().all()
    updated = 0
    for s in rows:
        st = dict(s.stats or {})
        if st.get("rescan_hours") and (st.get("series_id") or s.id) == series:
            st.pop("rescan_hours", None)
            s.stats = st
            updated += 1
    await db.commit()
    return {"status": "ok", "updated": updated}


@router.get("/scans/{scan_id}/diff", response_model=ScanDiffOut)
async def get_scan_diff(
    scan_id: str,
    against: str = Query(..., description="id базового скана для сравнения"),
    db: AsyncSession = Depends(get_db),
) -> ScanDiffOut:
    """Diff двух сканов по (normal_form, violation_type):
    new — есть в текущем, нет в базовом; fixed — наоборот; common — в обоих."""
    if scan_id == against:
        raise HTTPException(status_code=400, detail="Нельзя сравнить скан сам с собой")
    for sid in (scan_id, against):
        if await db.get(Scan, sid) is None:
            raise HTTPException(status_code=404, detail=f"Скан {sid[:8]}… не найден")

    cur = {(g["normal_form"], g["violation_type"]): g for g in await _grouped_dicts(db, scan_id)}
    base = {(g["normal_form"], g["violation_type"]): g for g in await _grouped_dicts(db, against)}

    items: list[ScanDiffItem] = []
    for key in set(cur) | set(base):
        c, b = cur.get(key), base.get(key)
        if c and not b:
            status, cc, bc = "new", c["count"], 0
        elif b and not c:
            status, cc, bc = "fixed", 0, b["count"]
        else:
            status, cc, bc = "common", c["count"], b["count"]
        src = c or b
        items.append(ScanDiffItem(
            word=src["word"],
            normal_form=src["normal_form"],
            violation_type=src["violation_type"],
            status=status,
            count_current=cc,
            count_baseline=bc,
            norm_ref=src["norm_ref"],
        ))

    order = {"new": 0, "fixed": 1, "common": 2}
    items.sort(key=lambda i: (order[i.status], -max(i.count_current, i.count_baseline)))

    return ScanDiffOut(
        current_id=scan_id,
        baseline_id=against,
        new_count=sum(1 for i in items if i.status == "new"),
        fixed_count=sum(1 for i in items if i.status == "fixed"),
        common_count=sum(1 for i in items if i.status == "common"),
        items=items,
    )


@router.get("/scans/{scan_id}/violations", response_model=list[ViolationOut])
async def get_scan_violations(
    scan_id: str, db: AsyncSession = Depends(get_db), limit: int = 5000
) -> list[ViolationOut]:
    """Плоский список нарушений с URL страниц (для таблицы на фронте)."""
    exists = await db.get(Scan, scan_id)
    if exists is None:
        raise HTTPException(status_code=404, detail="Скан не найден")
    rows = (
        await db.execute(
            select(Violation, Page.url)
            .outerjoin(Page, Page.id == Violation.page_id)
            .where(Violation.scan_id == scan_id)
            .order_by(Violation.normal_form, Violation.id)
            .limit(min(limit, 20000))
        )
    ).all()
    return [
        ViolationOut(
            id=v.id,
            word=v.word,
            normal_form=v.normal_form,
            violation_type=v.violation_type,
            check_id=v.check_id,
            confidence=v.confidence,
            norm_ref=v.norm_ref,
            context=v.context,
            page_url=url,
            location=v.location,
        )
        for v, url in rows
    ]


@router.get("/scans/{scan_id}/stream")
async def scan_stream(scan_id: str):
    """SSE-прогресс сканирования: статус + счётчики раз в секунду."""
    async def events():
        terminal = {"completed", "partial", "failed", "stopped", "paused"}
        last = None
        while True:
            async with SessionLocal() as s:
                scan = await s.get(Scan, scan_id)
                if scan is None:
                    yield f"data: {json.dumps({'status': 'not_found'})}\n\n"
                    return
                payload = {
                    "status": scan.status,
                    "pages_crawled": scan.stats.get("pages_processed", 0),
                    "violations_count": scan.stats.get("total_violations", 0),
                    "current_url": scan.stats.get("last_url"),
                    "error": None,
                }
            if payload != last:
                yield f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"
                last = payload
            if payload["status"] in terminal:
                return
            await asyncio.sleep(1.0)

    return StreamingResponse(events(), media_type="text/event-stream")


@router.post("/scans/{scan_id}/stop")
async def stop_scan(scan_id: str, db: AsyncSession = Depends(get_db)) -> dict:
    scan = await db.get(Scan, scan_id)
    if scan is None:
        raise HTTPException(status_code=404, detail="Скан не найден")
    if scan.status in ("queued",):
        scan.status = "stopped"
        scan.finished_at = datetime.now(timezone.utc)
        if scan.job_id:
            job = await db.get(Job, scan.job_id)
            if job and job.status == "queued":
                job.status = "stopped"
    elif scan.status == "running":
        scan.status = "stop_requested"
    else:
        return {"status": "ignored", "current": scan.status}
    await db.commit()
    return {"status": "stopping" if scan.status == "stop_requested" else "stopped"}


@router.post("/scans/{scan_id}/pause")
async def pause_scan(scan_id: str, db: AsyncSession = Depends(get_db)) -> dict:
    scan = await db.get(Scan, scan_id)
    if scan is None:
        raise HTTPException(status_code=404, detail="Скан не найден")
    if scan.status != "running":
        return {"status": "ignored", "current": scan.status}
    scan.status = "pause_requested"
    await db.commit()
    return {"status": "pausing"}


@router.post("/scans/{scan_id}/resume")
async def resume_scan(scan_id: str, db: AsyncSession = Depends(get_db)) -> dict:
    scan = await db.get(Scan, scan_id)
    if scan is None:
        raise HTTPException(status_code=404, detail="Скан не найден")
    if scan.status not in ("paused", "stopped", "failed", "pause_requested", "stop_requested"):
        return {"status": "ignored", "current": scan.status}

    scan.status = "queued"
    scan.finished_at = None
    if scan.job_id:
        job = await db.get(Job, scan.job_id)
        if job and job.status in ("completed", "failed", "stopped", "paused"):
            job.status = "queued"
            job.error = None
            await db.flush()
    else:
        job = await enqueue(db, "scan_site", {"scan_id": scan.id})
        scan.job_id = job.id
    await db.commit()
    return {"status": "resuming"}


@router.delete("/scans/{scan_id}", status_code=204)
async def delete_scan(scan_id: str, db: AsyncSession = Depends(get_db)) -> None:
    scan = await db.get(Scan, scan_id)
    if scan is None:
        raise HTTPException(status_code=404, detail="Скан не найден")
    await db.delete(scan)  # cascade удалит pages/violations
    await db.commit()
    logger.info("scan %s deleted", scan_id)


@router.delete("/scans", status_code=204)
async def clear_scans(db: AsyncSession = Depends(get_db)) -> None:
    """Полная очистка истории (личный инструмент — без подтверждений)."""
    await db.execute(delete(Violation))
    await db.execute(delete(Page))
    await db.execute(delete(Scan))
    await db.execute(delete(Job))
    await db.commit()
    logger.info("all scans cleared")
