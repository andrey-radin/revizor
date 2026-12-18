"""Базовые проверки доступности по WCAG 2.2 AA.

Это эвристики по HTML, а не сертификация: контраст, фокус и ARIA-поведение
требуют браузера и ручной проверки. Каждая находка несёт счётчик и примеры.
"""
from __future__ import annotations

from lxml import html as lxml_html

from app.audit.finding import AuditFinding, Severity, Verdict
from app.audit.registry import Capability
from app.audit.snapshot import PageSnapshot

NORM_A11Y = "WCAG 2.2 AA: 1.1.1, 1.3.1, 2.4.4, 3.1.1, 4.1.2"

_SKIP_INPUT = {"hidden", "submit", "button", "reset", "image"}


def _text(node) -> str:  # noqa: ANN001 - lxml-элемент
    return " ".join((node.text_content() or "").split())


def _accessible_name(root, field) -> str:  # noqa: ANN001
    if (value := field.get("aria-label", "").strip()):
        return value
    if (ids := field.get("aria-labelledby", "").strip()):
        names = []
        for ident in ids.split():
            for node in root.xpath("//*[@id=$ident]", ident=ident):
                names.append(_text(node))
        if " ".join(names).strip():
            return " ".join(names)
    if (ident := field.get("id")) is not None:
        for label in root.xpath("//label[@for]"):
            if label.get("for") == ident:
                return _text(label)
    parent = field.getparent()
    if parent is not None and parent.tag == "label":
        return _text(parent)
    return ""


class AccessibilityCheck:
    """Проверка стартовой страницы: язык, alt, подписи, имена, tabindex, h1."""

    id = "a11y/basics"
    family = "a11y"
    capabilities = frozenset({Capability.STATIC})

    def run(self, snapshot: PageSnapshot) -> list[AuditFinding]:
        if not snapshot.ok or not snapshot.html.strip():
            return [AuditFinding(
                check_id=self.id, family=self.family, verdict=Verdict.NOT_CHECKED,
                title="HTML недоступен для проверки доступности",
                severity=Severity.INFO,
            )]
        try:
            root = lxml_html.document_fromstring(snapshot.html)
        except Exception as exc:
            return [AuditFinding(
                check_id=self.id, family=self.family, verdict=Verdict.NOT_CHECKED,
                title="Не удалось разобрать HTML для проверки доступности",
                severity=Severity.INFO, detail=str(exc)[:300],
            )]

        page_url = snapshot.final_url or snapshot.url
        findings: list[AuditFinding] = []

        lang = (root.get("lang") or "").strip()
        findings.append(AuditFinding(
            check_id="a11y/page-language", family=self.family,
            verdict=Verdict.OK if lang else Verdict.VIOLATION,
            title="Язык страницы указан" if lang else "У html не указан lang",
            severity=Severity.INFO if lang else Severity.MEDIUM,
            subject=lang or "<html>", norm_ref=NORM_A11Y,
            evidence={"page_url": page_url},
        ))

        def add(
            check: str, title: str, nodes: list, *, severity: Severity,
            verdict: Verdict = Verdict.VIOLATION, describe=None,
        ) -> None:
            if not nodes:
                return
            examples = [(describe or self._describe)(node) for node in nodes[:20]]
            findings.append(AuditFinding(
                check_id=f"a11y/{check}", family=self.family, verdict=verdict,
                title=f"{title}: {len(nodes)}", severity=severity,
                subject=", ".join(examples[:5]), norm_ref=NORM_A11Y,
                detail="Примеры: " + ", ".join(examples[:5]),
                evidence={"page_url": page_url, "count": len(nodes), "examples": examples},
            ))

        images = [img for img in root.iter("img") if img.get("alt") is None]
        add("image-alt", "Изображения без alt", images, severity=Severity.MEDIUM,
            describe=lambda n: (n.get("src") or "<img>")[:80])

        fields = [
            field for field in root.xpath("//input|//select|//textarea")
            if (field.get("type") or "").lower() not in _SKIP_INPUT
            and not _accessible_name(root, field)
        ]
        add("form-label", "Поля формы без подписи", fields, severity=Severity.MEDIUM,
            describe=lambda n: (n.get("name") or n.get("id") or n.get("type") or n.tag)[:80])

        controls = [
            node for node in root.xpath("//button|//a[@href]")
            if not (
                _text(node) or node.get("aria-label") or node.get("aria-labelledby")
                or node.get("title")
            )
        ]
        add("control-name", "Кнопки и ссылки без доступного имени", controls,
            severity=Severity.MEDIUM,
            describe=lambda n: f"{n.tag}{((' ' + n.get('href')) if n.get('href') else '')}"[:80])

        positive = [
            node for node in root.xpath("//*[@tabindex]")
            if (node.get("tabindex") or "").strip().isdigit() and int(node.get("tabindex")) > 0
        ]
        add("tabindex", "Элементы с положительным tabindex", positive,
            severity=Severity.LOW, verdict=Verdict.NEEDS_REVIEW,
            describe=lambda n: f"{n.tag}[tabindex={n.get('tabindex')}]")

        if not root.xpath("//h1"):
            findings.append(AuditFinding(
                check_id="a11y/heading", family=self.family, verdict=Verdict.NEEDS_REVIEW,
                title="На странице нет заголовка h1", severity=Severity.LOW,
                norm_ref=NORM_A11Y, evidence={"page_url": page_url},
            ))
        return findings

    @staticmethod
    def _describe(node) -> str:  # noqa: ANN001
        return (node.tag if isinstance(node.tag, str) else "node")[:80]
