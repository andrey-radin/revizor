"""Фундамент аудита: снимок страницы, находки и реестр проверок.

Проверка (Check) получает PageSnapshot и возвращает AuditFinding. Семейство
(family) объединяет проверки одной области: язык, согласия, политика.
"""
from app.audit.finding import AuditFinding, Severity, Verdict
from app.audit.registry import Capability, Check, CheckRegistry
from app.audit.snapshot import CookieRecord, PageSnapshot, RequestRecord

__all__ = [
    "AuditFinding",
    "Capability",
    "Check",
    "CheckRegistry",
    "CookieRecord",
    "PageSnapshot",
    "RequestRecord",
    "Severity",
    "Verdict",
]
