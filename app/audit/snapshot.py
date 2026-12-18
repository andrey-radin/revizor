"""Снимок страницы — единственный вход для всех проверок.

Один обход страницы собирает текст, структуру, а в следующих фазах — сетевые
запросы, cookie, storage и скриншот. Проверки не ходят в сеть сами: они
работают только с уже собранным доказательством.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True, frozen=True)
class RequestRecord:
    """Сетевой запрос, снятый через браузер (фаза согласий)."""

    url: str
    method: str = "GET"
    resource_type: str = "other"
    status: int | None = None
    third_party: bool = False


@dataclass(slots=True, frozen=True)
class CookieRecord:
    """Cookie, установленная до или после согласия."""

    name: str
    domain: str = ""
    path: str = "/"


@dataclass(slots=True)
class PageSnapshot:
    url: str
    final_url: str = ""
    ok: bool = False
    status_code: int = 0
    fetch_engine: str = "http"
    html: str = ""
    text: str = ""
    links: list[str] = field(default_factory=list)
    locations: list[tuple[int, int, str]] = field(default_factory=list)
    blocks: list[tuple[int, int, str]] = field(default_factory=list)
    code_ranges: list[tuple[int, int]] = field(default_factory=list)
    dynamic: bool = False
    error: str | None = None
    reason: str | None = None
    elapsed_ms: int = 0
    # Заполняются браузерным обходом в следующих фазах.
    requests: list[RequestRecord] = field(default_factory=list)
    cookies: list[CookieRecord] = field(default_factory=list)
    storage: dict[str, dict[str, str]] = field(default_factory=dict)
    service_workers: list[str] = field(default_factory=list)
    screenshot: bytes | None = None
    # pre / accept / reject для прогона согласия.
    consent_state: str | None = None

    @classmethod
    def from_fetch(cls, fetch: Any, *, elapsed_ms: int = 0) -> "PageSnapshot":
        """Собирает снимок из FetchResult, не импортируя краулер (нет цикла)."""
        return cls(
            url=fetch.url,
            final_url=fetch.final_url or fetch.url,
            ok=fetch.ok,
            status_code=fetch.status_code,
            fetch_engine=fetch.engine,
            html=fetch.html,
            text=fetch.text,
            links=list(fetch.links),
            locations=list(fetch.locations),
            blocks=list(fetch.blocks),
            code_ranges=list(fetch.code_ranges),
            dynamic=fetch.dynamic,
            error=fetch.error,
            reason=fetch.reason,
            elapsed_ms=elapsed_ms,
        )
