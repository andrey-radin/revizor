"""SQLAlchemy-модели «Ревизор». Единственный слой доступа к данным."""
import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def gen_uuid() -> str:
    return str(uuid.uuid4())


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


# ---------------------------------------------------------------------------
# Задачи фонового выполнения (SQLite-очередь вместо Redis/Celery)
# ---------------------------------------------------------------------------
class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=gen_uuid)
    type: Mapped[str] = mapped_column(String(30), nullable=False)  # scan_site
    payload: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="queued", index=True
    )  # queued/running/paused/stopped/completed/failed
    progress: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    result_ref: Mapped[str | None] = mapped_column(String(36), nullable=True)  # scan_id
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )


# ---------------------------------------------------------------------------
# Сканирования сайтов
# ---------------------------------------------------------------------------
class Scan(Base):
    __tablename__ = "scans"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=gen_uuid)
    job_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="queued", index=True
    )  # queued/running/paused/stopped/completed/failed
    max_depth: Mapped[int] = mapped_column(Integer, nullable=False, default=2)
    max_pages: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    render_mode: Mapped[str] = mapped_column(String(12), default="standard", server_default="standard")
    # Прогресс краулера — в БД, переживает рестарт процесса
    crawler_state: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    stats: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    pages: Mapped[list["Page"]] = relationship(
        "Page", back_populates="scan", cascade="all, delete-orphan"
    )
    violations: Mapped[list["Violation"]] = relationship(
        "Violation", back_populates="scan", cascade="all, delete-orphan"
    )


class Page(Base):
    __tablename__ = "pages"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=gen_uuid)
    scan_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("scans.id", ondelete="CASCADE"), nullable=False
    )
    url: Mapped[str] = mapped_column(Text, nullable=False)
    depth: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="ok")
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    text_length: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    skipped_reason: Mapped[str | None] = mapped_column(String(50), nullable=True)
    fetch_engine: Mapped[str | None] = mapped_column(String(20))
    http_status: Mapped[int | None] = mapped_column(Integer)
    elapsed_ms: Mapped[int | None] = mapped_column(Integer)
    links_count: Mapped[int | None] = mapped_column(Integer)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    scan: Mapped["Scan"] = relationship("Scan", back_populates="pages")
    violations: Mapped[list["Violation"]] = relationship(
        "Violation", back_populates="page", cascade="all, delete-orphan"
    )

    __table_args__ = (
        UniqueConstraint("scan_id", "url", name="uq_pages_scan_url"),
        Index("idx_pages_scan", "scan_id"),
    )


# ---------------------------------------------------------------------------
# Нарушения — нормализованные колонки для SQL-группировки
# ---------------------------------------------------------------------------
class Violation(Base):
    __tablename__ = "violations"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=gen_uuid)
    scan_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("scans.id", ondelete="CASCADE"), nullable=False
    )
    page_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("pages.id", ondelete="CASCADE"), nullable=True
    )
    word: Mapped[str] = mapped_column(Text, nullable=False)
    normal_form: Mapped[str] = mapped_column(Text, nullable=False)
    # foreign_word — иноязычное слово; cyrillic_loanspelling — англицизм
    # кириллицей; unrecognized_word — опечатка/неизвестное (информационно)
    violation_type: Mapped[str] = mapped_column(String(30), nullable=False)
    # Идентификатор проверки аудита, например lang/state-language
    check_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.5)
    # Ссылка на норму права, которую потенциально нарушает слово
    norm_ref: Mapped[str | None] = mapped_column(String(100), nullable=True)
    context: Mapped[str] = mapped_column(Text, nullable=False, default="")
    location: Mapped[str | None] = mapped_column(String(50))
    block_hash: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    scan: Mapped["Scan"] = relationship("Scan", back_populates="violations")
    page: Mapped["Page | None"] = relationship("Page", back_populates="violations")

    __table_args__ = (
        Index("idx_violations_scan", "scan_id"),
        Index("idx_violations_page", "page_id"),
        Index("idx_violations_word", "scan_id", "normal_form"),
    )


# ---------------------------------------------------------------------------
# Лексикон — официальные нормативные словари (9 шт. по распоряжениям Правительства)
# ---------------------------------------------------------------------------
class LexiconEntry(Base):
    __tablename__ = "lexicon"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    word: Mapped[str] = mapped_column(Text, nullable=False)
    normal_form: Mapped[str] = mapped_column(Text, nullable=False)
    pos: Mapped[str] = mapped_column(String(10), nullable=False, default="OTHER")
    source_dict: Mapped[str] = mapped_column(String(64), nullable=False)
    is_foreign: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    dict_version: Mapped[str] = mapped_column(String(20), nullable=False, default="")

    __table_args__ = (
        Index("idx_lexicon_nf", "normal_form"),
        Index("idx_lexicon_word", "word"),
        UniqueConstraint("word", "source_dict", name="uq_lexicon_word_dict"),
    )


# ---------------------------------------------------------------------------
# Справочники
# ---------------------------------------------------------------------------
class DictionaryMeta(Base):
    __tablename__ = "dictionaries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    version: Mapped[str] = mapped_column(String(30), nullable=False, default="")
    source: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    word_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    loaded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


class Trademark(Base):
    __tablename__ = "trademarks"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=gen_uuid)
    word: Mapped[str] = mapped_column(Text, nullable=False)
    normal_form: Mapped[str] = mapped_column(Text, nullable=False)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    __table_args__ = (Index("idx_trademarks_nf", "normal_form"),)


class GlobalException(Base):
    __tablename__ = "exceptions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=gen_uuid)
    word: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )


# ---------------------------------------------------------------------------
# Аудиты сайта: согласия, трекеры и будущие семейства проверок
# ---------------------------------------------------------------------------
class AuditRun(Base):
    __tablename__ = "audit_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=gen_uuid)
    job_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    kind: Mapped[str] = mapped_column(
        String(30), nullable=False, default="consent", server_default="consent"
    )
    # queued/running/completed/partial/failed
    status: Mapped[str] = mapped_column(
        String(20), nullable=False, default="queued", index=True
    )
    stats: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    started_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    finished_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

    findings: Mapped[list["AuditFinding"]] = relationship(
        "AuditFinding", back_populates="audit", cascade="all, delete-orphan"
    )


class AuditFinding(Base):
    __tablename__ = "audit_findings"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=gen_uuid)
    audit_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("audit_runs.id", ondelete="CASCADE"), nullable=False
    )
    check_id: Mapped[str] = mapped_column(String(100), nullable=False)
    family: Mapped[str] = mapped_column(String(30), nullable=False)
    # violation/ok/needs_review/not_checked
    verdict: Mapped[str] = mapped_column(String(20), nullable=False)
    severity: Mapped[str] = mapped_column(String(10), nullable=False, default="medium")
    title: Mapped[str] = mapped_column(Text, nullable=False)
    subject: Mapped[str] = mapped_column(Text, nullable=False, default="")
    normal_form: Mapped[str] = mapped_column(Text, nullable=False, default="")
    category: Mapped[str] = mapped_column(String(50), nullable=False, default="")
    confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    detail: Mapped[str] = mapped_column(Text, nullable=False, default="")
    norm_ref: Mapped[str | None] = mapped_column(String(200), nullable=True)
    context: Mapped[str] = mapped_column(Text, nullable=False, default="")
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    evidence: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )

    audit: Mapped["AuditRun"] = relationship("AuditRun", back_populates="findings")

    __table_args__ = (
        Index("idx_audit_findings_audit", "audit_id"),
        Index("idx_audit_findings_check", "audit_id", "check_id"),
    )
