"""API аудитов сайта: согласия и трекеры."""
import shutil
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.config import settings
from app.audit.diff import compare_audits
from app.db import get_db
from app.jobs import enqueue
from app.models import AuditRun, Job
from app.schemas import (
    AuditDiffItemOut,
    AuditDiffOut,
    AuditFindingOut,
    AuditRunDetail,
    AuditRunOut,
    ConsentAuditCreate,
)
from app.services import export as export_svc
from app.services.urls import normalize_url

router = APIRouter(prefix="/audits", tags=["audits"])

_VERDICT_ORDER = {"violation": 0, "needs_review": 1, "not_checked": 2, "ok": 3}
_SHOT_STATES = {"pre", "accept", "reject"}


def _url(raw: str) -> str:
    try:
        return normalize_url(raw)
    except ValueError:
        raise HTTPException(status_code=400, detail="Некорректный URL") from None


async def _load_run(db: AsyncSession, audit_id: str) -> AuditRun | None:
    return (
        await db.execute(
            select(AuditRun)
            .options(selectinload(AuditRun.findings))
            .where(AuditRun.id == audit_id)
        )
    ).scalar_one_or_none()


@router.post("", response_model=AuditRunOut, status_code=201)
async def create_audit(
    body: ConsentAuditCreate, db: AsyncSession = Depends(get_db),
) -> AuditRunOut:
    run = AuditRun(
        id=str(uuid.uuid4()), url=_url(body.url), kind="site",
        status="queued", stats={"viewport": body.viewport},
    )
    db.add(run)
    await db.flush()
    job = await enqueue(db, "site_audit", {"audit_id": run.id})
    run.job_id = job.id
    await db.commit()
    await db.refresh(run)
    return AuditRunOut.model_validate(run)


@router.get("", response_model=list[AuditRunOut])
async def list_consent_audits(
    db: AsyncSession = Depends(get_db),
) -> list[AuditRunOut]:
    rows = (
        await db.execute(
            select(AuditRun)
            .where(AuditRun.kind == "site")
            .order_by(AuditRun.created_at.desc())
            .limit(100)
        )
    ).scalars().all()
    return [AuditRunOut.model_validate(row) for row in rows]


@router.get("/{audit_id}", response_model=AuditRunDetail)
async def get_audit(
    audit_id: str, db: AsyncSession = Depends(get_db),
) -> AuditRunDetail:
    run = await _load_run(db, audit_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Аудит не найден")
    detail = AuditRunDetail.model_validate(run)
    detail.findings = [
        AuditFindingOut.model_validate(finding)
        for finding in sorted(
            run.findings,
            key=lambda f: (_VERDICT_ORDER.get(f.verdict, 9), f.check_id, f.id),
        )
    ]
    return detail


@router.get("/{audit_id}/diff", response_model=AuditDiffOut)
async def get_audit_diff(
    audit_id: str,
    against: str | None = Query(None, description="id базового аудита"),
    db: AsyncSession = Depends(get_db),
) -> AuditDiffOut:
    """Сравнение с предыдущим прогоном того же URL или с указанным."""
    current = await _load_run(db, audit_id)
    if current is None:
        raise HTTPException(status_code=404, detail="Аудит не найден")

    explicit = against is not None
    if explicit:
        baseline = await _load_run(db, against)
        if baseline is None:
            raise HTTPException(status_code=404, detail="Базовый аудит не найден")
    else:
        baseline = (
            await db.execute(
                select(AuditRun)
                .options(selectinload(AuditRun.findings))
                .where(
                    AuditRun.kind == current.kind,
                    AuditRun.url == current.url,
                    AuditRun.id != current.id,
                    AuditRun.created_at <= current.created_at,
                )
                .order_by(AuditRun.created_at.desc(), AuditRun.id.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if baseline is None:
            # Первый прогон: пустой дифф вместо 404 и ошибки в консоли.
            return AuditDiffOut(
                current_id=current.id, baseline_id=None,
                new_count=0, fixed_count=0, improved_count=0,
                worsened_count=0, common_count=0, items=[],
            )

    diff = compare_audits(current.findings, baseline.findings)
    counts = diff.counts()
    return AuditDiffOut(
        current_id=current.id,
        baseline_id=baseline.id,
        new_count=counts["new"],
        fixed_count=counts["fixed"],
        improved_count=counts["improved"],
        worsened_count=counts["worsened"],
        common_count=counts["common"],
        items=[
            AuditDiffItemOut(
                check_id=item.check_id, title=item.title, status=item.status,
                current=item.current, baseline=item.baseline,
            )
            for item in diff.items
        ],
    )


@router.get("/{audit_id}/export")
async def export_audit(
    audit_id: str,
    format: str = Query("pdf", pattern="^(xlsx|pdf)$"),
    db: AsyncSession = Depends(get_db),
) -> Response:
    run = (
        await db.execute(
            select(AuditRun)
            .options(selectinload(AuditRun.findings))
            .where(AuditRun.id == audit_id)
        )
    ).scalar_one_or_none()
    if run is None:
        raise HTTPException(status_code=404, detail="Аудит не найден")

    findings = sorted(
        run.findings,
        key=lambda f: (_VERDICT_ORDER.get(f.verdict, 9), f.check_id, f.id),
    )
    rows = export_svc.build_audit_rows(findings)
    stats = run.stats or {}
    meta = f"Статус: {run.status} · Находок: {len(rows)}"
    if stats.get("pages_checked") is not None:
        meta += f" · Страниц проверено: {stats['pages_checked']}"
    observations = stats.get("observations")
    screenshots = [
        (state, path)
        for state in ("pre", "accept", "reject")
        if (path := settings.audit_shots_dir / audit_id / f"{state}.png").is_file()
    ]
    if format == "xlsx":
        content = export_svc.audit_to_xlsx(
            run.url, rows, meta, observations=observations,
        )
        media = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    else:
        content = export_svc.audit_to_pdf(
            run.url, rows, meta, observations=observations, screenshots=screenshots,
        )
        media = "application/pdf"
    return Response(
        content=content,
        media_type=media,
        headers={
            "Content-Disposition": f'attachment; filename="revizor-audit-{audit_id[:8]}.{format}"',
        },
    )


@router.post("/{audit_id}/stop")
async def stop_audit(audit_id: str, db: AsyncSession = Depends(get_db)) -> dict:
    run = await db.get(AuditRun, audit_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Аудит не найден")
    if run.status == "queued":
        run.status = "stopped"
        run.finished_at = datetime.now(timezone.utc)
        job = await db.get(Job, run.job_id) if run.job_id else None
        if job is not None and job.status == "queued":
            job.status = "stopped"
    elif run.status == "running":
        run.status = "stop_requested"
    else:
        return {"status": "ignored", "current": run.status}
    await db.commit()
    return {"status": "stopping" if run.status == "stop_requested" else "stopped"}


@router.get("/{audit_id}/screenshots/{state}")
async def audit_screenshot(
    audit_id: str, state: str, db: AsyncSession = Depends(get_db),
) -> FileResponse:
    if state not in _SHOT_STATES:
        raise HTTPException(status_code=404, detail="Скриншот не найден")
    if await db.get(AuditRun, audit_id) is None:
        raise HTTPException(status_code=404, detail="Аудит не найден")
    path = settings.audit_shots_dir / audit_id / f"{state}.png"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Скриншот не найден")
    return FileResponse(path, media_type="image/png")


@router.delete("/{audit_id}", status_code=204)
async def delete_audit(
    audit_id: str, db: AsyncSession = Depends(get_db),
) -> None:
    run = await db.get(AuditRun, audit_id)
    if run is None:
        raise HTTPException(status_code=404, detail="Аудит не найден")
    await db.delete(run)  # cascade удалит находки
    await db.commit()
    shutil.rmtree(settings.audit_shots_dir / audit_id, ignore_errors=True)
