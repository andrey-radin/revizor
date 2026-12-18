"""Реквизиты продавца по ст. 10.1 Закона о защите прав потребителей.

Проверяем текст видимой страницы: наименование, ИНН, ОГРН, адрес, контакты.
Отсутствие на главной не доказывает нарушение, поэтому вердикт — review,
а в доказательствах остаются ссылки на контакты и «о компании».
"""
from __future__ import annotations

import re
from urllib.parse import urljoin

from lxml import html as lxml_html

from app.audit.finding import AuditFinding, Severity, Verdict
from app.audit.registry import Capability
from app.audit.snapshot import PageSnapshot

NORM_REQUISITES = "ст. 10.1 Закона о защите прав потребителей: сведения о продавце"

_MARKERS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("наименование", re.compile(r"\b(ООО|АО|ПАО|ЗАО|ИП)\b")),
    ("ИНН", re.compile(r"\bИНН\b[^\d]{0,10}\d{10,12}\b", re.I)),
    ("ОГРН", re.compile(r"\bОГРН(?:ИП)?\b[^\d]{0,10}\d{13,15}\b", re.I)),
    ("адрес", re.compile(
        r"(\bадрес\b|\bг\.\s*[А-ЯЁ]|\bул\.\s|\bулица\b|\bпроспект\b|\bд\.\s*\d)", re.I)),
    ("контакты", re.compile(
        r"((\+7|8)[\s\-(]*\d{3}[\s\-)]*\d{3}[\s\-]*\d{2}[\s\-]*\d{2}|\b[\w.+-]+@[\w-]+\.[a-zа-яё]{2,}\b)",
        re.I)),
)

_CANDIDATE = re.compile(
    r"(contact|about|company|requisit|legal|seller|реквизит|контакт|о-?компани|о-?нас|продав)",
    re.I,
)


def _text(node) -> str:  # noqa: ANN001 - lxml-элемент
    return " ".join((node.text_content() or "").split())


def rank_candidate_links(urls: list[str]) -> list[str]:
    """Сначала контакты, затем реквизиты, затем «о компании»."""
    def score(url: str) -> int:
        low = url.lower()
        if re.search(r"контакт|contact", low):
            return 0
        if re.search(r"реквизит|requisit|seller|продав", low):
            return 1
        if re.search(r"о-?компани|о-?нас|about|company", low):
            return 2
        return 3

    return sorted(dict.fromkeys(urls), key=lambda url: (score(url), url))


def _candidate_links(html: str, base_url: str) -> list[str]:
    if not html.strip():
        return []
    try:
        root = lxml_html.document_fromstring(html)
    except Exception:
        return []
    found: list[str] = []
    for link in root.xpath("//a[@href]"):
        href = (link.get("href") or "").strip()
        if not href or href.startswith(("#", "javascript:", "mailto:", "tel:")):
            continue
        if _CANDIDATE.search(href) or _CANDIDATE.search(_text(link)):
            url = urljoin(base_url, href)
            if url not in found:
                found.append(url)
    return found[:10]


class RequisitesCheck:
    """Поиск обязательных сведений о продавце в тексте страницы."""

    id = "requisites/seller-info"
    family = "requisites"
    capabilities = frozenset({Capability.STATIC})

    def run(self, snapshot: PageSnapshot) -> list[AuditFinding]:
        text = snapshot.text or ""
        if not snapshot.ok or not text.strip():
            return [AuditFinding(
                check_id=self.id, family=self.family, verdict=Verdict.NOT_CHECKED,
                title="Текст страницы недоступен для проверки реквизитов",
                severity=Severity.INFO, norm_ref=NORM_REQUISITES,
            )]

        found = [label for label, pattern in _MARKERS if pattern.search(text)]
        missing = [label for label, _ in _MARKERS if label not in found]
        candidates = _candidate_links(snapshot.html, snapshot.final_url or snapshot.url)

        if not missing:
            return [AuditFinding(
                check_id=self.id, family=self.family, verdict=Verdict.OK,
                title="Сведения о продавце найдены",
                severity=Severity.INFO, subject=", ".join(found),
                norm_ref=NORM_REQUISITES,
                evidence={
                    "page_url": snapshot.final_url or snapshot.url,
                    "found": found, "missing": [], "candidate_urls": candidates,
                },
            )]

        title = ("Сведения о продавце не найдены" if not found
                 else f"Сведения о продавце неполные: нет {', '.join(missing)}")
        detail = "Поиск по тексту страницы."
        if candidates:
            detail += " Возможные страницы с реквизитами: " + ", ".join(candidates[:5]) + "."
        return [AuditFinding(
            check_id=self.id, family=self.family, verdict=Verdict.NEEDS_REVIEW,
            title=title, severity=Severity.MEDIUM,
            subject=", ".join(found), norm_ref=NORM_REQUISITES, detail=detail,
            evidence={
                "page_url": snapshot.final_url or snapshot.url,
                "found": found, "missing": missing, "candidate_urls": candidates,
            },
        )]
