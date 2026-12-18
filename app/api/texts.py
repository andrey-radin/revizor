"""Проверка текста, файлов и отдельных страниц."""
import logging
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, File, HTTPException, Request, Response, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_db
from app.schemas import (
    CheckExportRequest,
    CheckTextRequest,
    CheckTextResponse,
    CheckUrlRequest,
    TextFindingOut,
)
from app.analysis.lexicon import Lexicon
from app.analysis.tokenizer import tokenize
from app.config import settings
from app.analysis.text import is_russian_text
from app.scraper.site_scan import fetch_page_with_fallback
from app.services import export as export_svc
from app.services.lexicon_cache import get_lexicon as _get_lexicon
from app.services.text_check import check_text, extract_text_from_file

logger = logging.getLogger(__name__)
router = APIRouter()

ALLOWED_EXTENSIONS = {"txt", "docx", "pdf"}


async def get_lexicon(session: AsyncSession = Depends(get_db)) -> Lexicon:
    return await _get_lexicon(session)


def _to_response(
    findings, total: int, text: str,
    source_url: str | None = None, note: str | None = None,
) -> CheckTextResponse:
    return CheckTextResponse(
        findings=[
            TextFindingOut(
                word=f.word,
                normal_form=f.normal_form,
                violation_type=f.violation_type,
                confidence=round(f.confidence, 3),
                norm_ref=f.norm_ref,
                context=f.context,
                start=f.position,
                end=f.position + len(f.word),
            )
            for f in findings
        ],
        total_tokens=total,
        findings_count=len(findings),
        text=text,
        source_url=source_url,
        note=note,
    )


@router.post("/check_text", response_model=CheckTextResponse)
async def check_text_endpoint(
    body: CheckTextRequest,
    lexicon: Lexicon = Depends(get_lexicon),
) -> CheckTextResponse:
    findings, total = await check_text(body.text, lexicon)
    return _to_response(findings, total, body.text)


@router.post("/check_text/upload", response_model=CheckTextResponse)
async def check_text_upload(
    file: UploadFile = File(...),
    lexicon: Lexicon = Depends(get_lexicon),
) -> CheckTextResponse:
    ext = (file.filename or "").rsplit(".", 1)[-1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Неподдерживаемый формат. Разрешены: {', '.join(sorted(ALLOWED_EXTENSIONS))}",
        )
    content = await file.read()
    max_bytes = settings.max_file_size_mb * 1024 * 1024
    if len(content) > max_bytes:
        raise HTTPException(status_code=413, detail=f"Файл превышает {settings.max_file_size_mb} МБ")
    try:
        text = extract_text_from_file(content, file.filename or "file")
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    if not text.strip():
        raise HTTPException(status_code=422, detail="Не удалось извлечь текст из файла")
    findings, total = await check_text(text, lexicon)
    return _to_response(findings, total, text)


@router.post("/check_url", response_model=CheckTextResponse)
async def check_url_endpoint(
    body: CheckUrlRequest,
    db: AsyncSession = Depends(get_db),
) -> CheckTextResponse:
    """Быстрая проверка одной страницы — без обхода сайта."""
    url = body.url.strip()
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise HTTPException(status_code=400, detail="Укажите полный URL вида https://…")

    lexicon = await _get_lexicon(db)
    res = await fetch_page_with_fallback(url)
    if not res.ok:
        raise HTTPException(
            status_code=422,
            detail=res.error or f"Не удалось загрузить страницу (HTTP {res.status_code or '?'})",
        )
    text = res.text or ""
    if len(text.strip()) < 50:
        raise HTTPException(status_code=422, detail="На странице слишком мало текста")

    # Как и в сканере: иноязычные страницы не проверяем — весь текст
    # «иностранный» по определению, находки были бы ложными.
    if not is_russian_text(text):
        return _to_response(
            [], len(tokenize(text)), text,
            source_url=url,
            note="Страница не содержит русского текста — проверка не выполнялась",
        )

    findings, total = await check_text(text, lexicon)
    return _to_response(findings, total, text, source_url=url)


@router.post("/check_export")
async def export_text_check(body: CheckExportRequest) -> Response:
    """Экспорт результатов проверки текста/файла/страницы в XLSX или PDF.

    Findings не персистятся — клиент присылает их обратно; группировка
    по (normal_form, violation_type) как в отчёте сканирования.
    """
    groups: dict[tuple[str, str], dict] = {}
    for f in body.findings:
        key = (f.normal_form, f.violation_type)
        g = groups.get(key)
        if g is None:
            groups[key] = g = {
                "word": f.word,
                "normal_form": f.normal_form,
                "violation_type": f.violation_type,
                "confidence": f.confidence,
                "norm_ref": f.norm_ref,
                "count": 0,
                "page_count": 0,
                "example_context": f.context,
                "example_url": None,
            }
        g["count"] += 1
        g["confidence"] = max(g["confidence"], f.confidence)
        if not g["norm_ref"] and f.norm_ref:
            g["norm_ref"] = f.norm_ref
        if not g["example_context"] and f.context:
            g["example_context"] = f.context

    rows = export_svc.build_rows(list(groups.values()))
    source = body.source or "Проверка текста"
    total_findings = len(body.findings)

    if body.format == "xlsx":
        content = export_svc.to_xlsx(source, rows)
        media = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        ext = "xlsx"
    else:
        meta = f"Замечаний: {total_findings}"
        content = export_svc.to_pdf(source, rows, meta)
        media = "application/pdf"
        ext = "pdf"

    return Response(
        content=content,
        media_type=media,
        headers={
            "Content-Disposition": (
                f'attachment; filename="lingua-text-report.{ext}"'
            )
        },
    )
