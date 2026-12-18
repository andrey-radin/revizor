"""Реестр проверок аудита.

Проверка сама объявляет, какие возможности обхода ей нужны (capabilities),
поэтому краулер запускает только минимально необходимый режим.
"""
from __future__ import annotations

from enum import StrEnum
from typing import Protocol

from app.audit.finding import AuditFinding
from app.audit.snapshot import PageSnapshot


class Capability(StrEnum):
    STATIC = "static"    # HTML/текст и структура страницы
    BROWSER = "browser"  # исполненный DOM, сетевые события, storage
    CONSENT = "consent"  # интерактивные прогоны согласия


class Check(Protocol):
    id: str
    family: str
    capabilities: frozenset[Capability]

    def run(self, snapshot: PageSnapshot) -> list[AuditFinding]: ...


class CheckRegistry:
    """Набор проверок одного прогона. Экземпляр создаётся на скан."""

    def __init__(self) -> None:
        self._checks: dict[str, Check] = {}

    def register(self, check: Check) -> Check:
        if check.id in self._checks:
            raise ValueError(f"Проверка {check.id} уже зарегистрирована")
        self._checks[check.id] = check
        return check

    def get(self, check_id: str) -> Check | None:
        return self._checks.get(check_id)

    def checks(self) -> list[Check]:
        return list(self._checks.values())

    def run(
        self, snapshot: PageSnapshot, available: set[Capability] | frozenset[Capability],
    ) -> list[AuditFinding]:
        findings: list[AuditFinding] = []
        for check in self._checks.values():
            if check.capabilities <= set(available):
                findings.extend(check.run(snapshot))
        return findings
