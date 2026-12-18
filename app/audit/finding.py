"""Единая модель находки аудита.

Находка отвечает не только «что нашли», но и «насколько этому верить»:
verdict отделяет подтверждённое нарушение от ручной проверки и неудачи.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class Verdict(StrEnum):
    VIOLATION = "violation"        # нарушение с доказательством
    OK = "ok"                      # проверено, нарушений нет
    NEEDS_REVIEW = "needs_review"  # автоматически доказать нельзя, нужен человек
    NOT_CHECKED = "not_checked"    # проверить не удалось


class Severity(StrEnum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFO = "info"


@dataclass(slots=True)
class AuditFinding:
    """Общая находка для всех семейств проверок.

    Поля subject/normal_form/category/confidence/context/position повторяют
    контракт языкового движка, чтобы миграция не теряла данные. Для новых
    семейств достаточно subject + evidence.
    """

    check_id: str
    family: str
    verdict: Verdict
    title: str
    severity: Severity = Severity.MEDIUM
    subject: str = ""
    normal_form: str = ""
    category: str = ""
    confidence: float = 0.0
    detail: str = ""
    norm_ref: str | None = None
    context: str = ""
    position: int = 0
    evidence: dict[str, Any] = field(default_factory=dict)
