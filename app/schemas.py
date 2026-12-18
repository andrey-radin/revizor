"""Pydantic-схемы API."""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, HttpUrl


# --- Сканирование -----------------------------------------------------------
RenderMode = Literal["fast", "standard", "full"]


class ScanCreate(BaseModel):
    render_mode: RenderMode = "standard"
    url: str = Field(min_length=8, max_length=2048)
    max_depth: int = Field(default=2, ge=0, le=5)
    max_pages: int = Field(default=100, ge=1, le=500)
    rescan_hours: int | None = Field(default=None, ge=1, le=24 * 31)


class ScanOut(BaseModel):
    render_mode: RenderMode
    id: str
    url: str
    status: str
    max_depth: int
    max_pages: int
    stats: dict
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None

    model_config = {"from_attributes": True}


class PageOut(BaseModel):
    id: str
    url: str
    depth: int
    status: str
    violations_count: int = 0
    text_length: int = 0
    skipped_reason: str | None = None
    fetch_engine: str | None = None
    http_status: int | None = None
    elapsed_ms: int | None = None
    links_count: int | None = None

    model_config = {"from_attributes": True}


ViolationType = Literal[
    "foreign_word",
    "cyrillic_loanspelling",
    "unrecognized_word",
    "possible_trademark",
    "possible_name",
    "foreign_phrase",
]


class ViolationOut(BaseModel):
    id: str
    word: str
    normal_form: str
    violation_type: str
    check_id: str | None = None
    confidence: float
    norm_ref: str | None
    context: str
    page_url: str | None = None
    location: str | None = None
    count: int = 1  # в grouped-выдаче

    model_config = {"from_attributes": True}


class ScanDetail(ScanOut):
    pages: list[PageOut] = []


class ScanGroupedItem(BaseModel):
    word: str
    normal_form: str
    violation_type: str
    confidence: float
    norm_ref: str | None
    count: int
    page_count: int
    example_context: str
    example_url: str | None
    locations: list[str] = Field(default_factory=list)
    repeated_pages: int = 0
    repeated_blocks: int = 0


# --- Diff сканов -------------------------------------------------------------
DiffStatus = Literal["new", "fixed", "common"]


class ScanDiffItem(BaseModel):
    word: str
    normal_form: str
    violation_type: str
    status: DiffStatus
    count_current: int
    count_baseline: int
    norm_ref: str | None = None


class ScanDiffOut(BaseModel):
    current_id: str
    baseline_id: str
    new_count: int
    fixed_count: int
    common_count: int
    items: list[ScanDiffItem]


# --- Проверка текста --------------------------------------------------------
class CheckTextRequest(BaseModel):
    text: str = Field(min_length=1, max_length=1_000_000)


class CheckUrlRequest(BaseModel):
    url: str = Field(min_length=8, max_length=2048)


class TextFindingOut(BaseModel):
    word: str
    normal_form: str
    violation_type: str
    confidence: float
    norm_ref: str | None
    context: str
    start: int = 0  # позиция в исходном тексте (символы)
    end: int = 0


class CheckTextResponse(BaseModel):
    findings: list[TextFindingOut]
    total_tokens: int
    findings_count: int
    text: str = ""  # исходный текст (для аннотированной разметки на фронте)
    source_url: str | None = None  # для /check_url — проверенная страница
    note: str | None = None        # пояснение (напр. страница не на русском)


# --- Справочники ------------------------------------------------------------
class TrademarkIn(BaseModel):
    word: str = Field(min_length=1, max_length=200)
    note: str | None = None


class TrademarkOut(BaseModel):
    id: str
    word: str
    normal_form: str
    note: str | None

    model_config = {"from_attributes": True}


class ExceptionIn(BaseModel):
    word: str = Field(min_length=1, max_length=200)


class ExceptionOut(BaseModel):
    id: str
    word: str

    model_config = {"from_attributes": True}


class ExceptionsBulkIn(BaseModel):
    words: list[str] = Field(min_length=1, max_length=5000)


class ExceptionsBulkOut(BaseModel):
    added: int
    skipped: int  # дубликаты и невалидные слова


# --- Экспорт проверки текста -------------------------------------------------
class TextExportFinding(BaseModel):
    word: str
    normal_form: str
    violation_type: str
    confidence: float
    norm_ref: str | None = None
    context: str = ""


class CheckExportRequest(BaseModel):
    source: str = ""  # URL, имя файла или «вставленный текст»
    findings: list[TextExportFinding] = Field(default_factory=list, max_length=50000)
    total_tokens: int = 0
    format: Literal["xlsx", "pdf"] = "pdf"


class DictionaryInfo(BaseModel):
    name: str
    version: str
    source: str
    word_count: int

    model_config = {"from_attributes": True}


class DictionariesResponse(BaseModel):
    dictionaries: list[DictionaryInfo]
    lexicon_total: int


class TopFinding(BaseModel):
    word: str
    normal_form: str
    violation_type: str
    count: int
    scans: int


class StatsOut(BaseModel):
    scans_total: int
    scans_active: int
    pages_total: int
    violations_total: int
    chars_analyzed: int
    dictionaries_total: int
    lexicon_total: int
    top_findings: list[TopFinding]


# --- Задачи -----------------------------------------------------------------
class JobOut(BaseModel):
    id: str
    type: str
    status: str
    progress: dict
    error: str | None
    result_ref: str | None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


# --- Аудиты сайта -------------------------------------------------------------
AuditViewport = Literal["desktop", "mobile"]


class ConsentAuditCreate(BaseModel):
    url: str = Field(min_length=8, max_length=2048)
    viewport: AuditViewport = "desktop"


class AuditFindingOut(BaseModel):
    id: str
    check_id: str
    family: str
    verdict: str
    severity: str
    title: str
    subject: str = ""
    detail: str = ""
    norm_ref: str | None = None
    evidence: dict = Field(default_factory=dict)

    model_config = {"from_attributes": True}


class AuditRunOut(BaseModel):
    id: str
    url: str
    kind: str
    status: str
    stats: dict
    error: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None

    model_config = {"from_attributes": True}


class AuditRunDetail(AuditRunOut):
    findings: list[AuditFindingOut] = Field(default_factory=list)


AuditDiffStatus = Literal["new", "fixed", "improved", "worsened", "common"]


class AuditDiffItemOut(BaseModel):
    check_id: str
    title: str
    status: AuditDiffStatus
    current: dict[str, int] = Field(default_factory=dict)
    baseline: dict[str, int] = Field(default_factory=dict)


class AuditDiffOut(BaseModel):
    current_id: str
    baseline_id: str | None
    new_count: int
    fixed_count: int
    improved_count: int
    worsened_count: int
    common_count: int
    items: list[AuditDiffItemOut] = Field(default_factory=list)
