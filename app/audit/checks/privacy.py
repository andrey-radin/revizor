"""Проверки 152-ФЗ по статическому HTML: политика и формы.

Проверяем только разметку: наличие ссылки на политику и признаков согласия
рядом с полями. Юридический вывод остаётся за человеком, поэтому спорные
случаи получают needs_review, а не «нарушений нет».
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urljoin

from lxml import html as lxml_html

from app.audit.finding import AuditFinding, Severity, Verdict
from app.audit.registry import Capability
from app.audit.snapshot import PageSnapshot

NORM_POLICY = "ст. 18.1 152-ФЗ: опубликованная политика обработки персональных данных"
NORM_CONSENT = "ст. 9 152-ФЗ: согласие на обработку персональных данных"

_POLICY_HREF = re.compile(
    r"(privacy|policy|personal[-_]?data|persondata|politika|konfidencial|confidential|"
    r"согласи|обработк)", re.I,
)
_POLICY_TEXT = re.compile(
    r"(политик\w*\s+(?:конфиденциальности|обработки)|обработк\w*\s+персональных\s+данных|"
    r"конфиденциальн\w*|privacy\s+policy|personal\s+data)", re.I,
)
_CONSENT = re.compile(
    r"(соглас|персональн\w*\s+данн|политик\w*\s+конфиденциальности|privacy)", re.I,
)
_OFFER_HREF = re.compile(
    r"(offer|oferta|terms|agreement|dogovor|оферт|соглашени|договор)", re.I,
)
_OFFER_TEXT = re.compile(
    r"(оферт|пользовательск\w*\s+соглашени|условия использования|публичн\w*\s+договор|"
    r"terms of use)", re.I,
)
_FIELD_PERSONAL = re.compile(
    r"(e-?mail|mail|phone|tel|mobile|name|fio|first|last|surname|имя|фамил|телефон|почт|"
    r"address|адрес|login|user|passport|inn|snils|birth|датарожд|город|city)", re.I,
)
_SKIP_INPUT = {"hidden", "submit", "button", "reset", "image", "file"}
_IGNORED_FIELDS = {"search", "q", "query", "s"}
_MAX_FORMS = 10

# Признаки, что перед нами действительно политика, а не любая страница.
_POLICY_PAGE_MARKER = re.compile(
    r"(политик\w*\s+(?:конфиденциальности|обработки)|персональн\w*\s+данн|"
    r"privacy\s+policy|personal\s+data)", re.I,
)

# Обязательные по смыслу разделы политики (ст. 18.1 152-ФЗ).
# Поиск по тексту не доказывает полноту содержания — спорные случаи идут в review.
_POLICY_SECTIONS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("оператор", re.compile(r"(оператор|ООО\b|АО\b|ИП\b|ИНН)", re.I)),
    ("цели обработки", re.compile(r"(цел[ьи]\s+обработки|для чего.{0,40}обработ)", re.I)),
    ("правовые основания", re.compile(r"(правов\w+\s+основани|основани\w+\s+обработки)", re.I)),
    ("перечень данных", re.compile(
        r"(перечень\s+(?:обрабатываемых\s+)?персональных|категори\w+\s+персональных|"
        r"какие данные|файлы cookie|ip-адрес)", re.I)),
    ("способы обработки", re.compile(
        r"(способ\w*\s+обработки|автоматизированн|неавтоматизированн)", re.I)),
    ("сроки хранения", re.compile(
        r"(хранени\w*\s+персональн|срок\w*\s+(?:обработки|хранения)|хранится|хранятся|"
        r"уничтожа\w*|в\s+течение\s+\d+\s*(?:год|лет|месяц|дн))", re.I)),
    ("права субъекта", re.compile(
        r"(права\s+субъект|отозвать\s+согласи|отзыв\s+согласи|требовать\s+(?:уточн|удал))", re.I)),
)


@dataclass(slots=True)
class _FormInfo:
    index: int
    action: str
    fields: list[str]
    consent_checkbox: bool
    consent_text: bool
    policy_link: bool


def _text(node) -> str:  # noqa: ANN001 - lxml-элемент
    return " ".join((node.text_content() or "").split())


def _label_text(root, field) -> str:  # noqa: ANN001 - lxml-элементы
    parts = [
        field.get("name", ""), field.get("id", ""), field.get("placeholder", ""),
        field.get("aria-label", ""), field.get("type", ""),
    ]
    ident = field.get("id")
    if ident:
        for label in root.xpath("//label[@for]"):
            if label.get("for") == ident:
                parts.append(_text(label))
    parent = field.getparent()
    if parent is not None and parent.tag == "label":
        parts.append(_text(parent))
    return " ".join(parts)


def _container(form):  # noqa: ANN001, ANN202 - lxml-элемент
    parent = form.getparent()
    return parent if parent is not None else form


def _consent_signals(container) -> tuple[bool, bool]:  # noqa: ANN001
    checkbox = any(
        _CONSENT.search(_label_text(container, box))
        for box in container.xpath(".//input[@type='checkbox']")
    )
    text = _text(container)
    consent_text = bool(
        (re.search(r"(нажимая|отправляя|подтвержда)", text, re.I) and _CONSENT.search(text))
        or re.search(r"(согласен|соглашаюсь).{0,80}(обработк|персональн)", text, re.I)
    )
    return checkbox, consent_text


def _policy_link(container, base_url: str) -> str | None:  # noqa: ANN001
    for link in container.xpath(".//a[@href]"):
        href = (link.get("href") or "").strip()
        if not href or href.startswith(("#", "javascript:", "mailto:", "tel:")):
            continue
        if _POLICY_HREF.search(href) or _POLICY_TEXT.search(_text(link)):
            return urljoin(base_url, href)
    return None


def _form_info(root, form, index: int, base_url: str) -> _FormInfo | None:  # noqa: ANN001
    fields: list[str] = []
    for field in form.xpath(".//input|.//textarea|.//select"):
        kind = (field.get("type") or "").lower()
        if kind in _SKIP_INPUT:
            continue
        label = _label_text(root, field)
        if kind in {"email", "tel"} or _FIELD_PERSONAL.search(label):
            name = (field.get("name") or field.get("id") or kind or "поле").strip()
            if name.lower() not in _IGNORED_FIELDS:
                fields.append(name)
    if not fields:
        return None
    container = _container(form)
    checkbox, consent_text = _consent_signals(container)
    return _FormInfo(
        index=index,
        action=(form.get("action") or "").strip(),
        fields=list(dict.fromkeys(fields)),
        consent_checkbox=checkbox,
        consent_text=consent_text,
        policy_link=bool(_policy_link(container, base_url)),
    )


class PrivacyCheck:
    """Ссылка на политику и признаки согласия в формах."""

    id = "privacy/forms-and-policy"
    family = "privacy"
    capabilities = frozenset({Capability.STATIC})

    def run(self, snapshot: PageSnapshot) -> list[AuditFinding]:
        if not snapshot.ok or not snapshot.html.strip():
            return [AuditFinding(
                check_id=self.id, family=self.family, verdict=Verdict.NOT_CHECKED,
                title="HTML страницы недоступен для проверки 152-ФЗ",
                severity=Severity.INFO,
                detail="Нужен снимок страницы с исходным HTML.",
            )]
        try:
            root = lxml_html.document_fromstring(snapshot.html)
        except Exception as exc:
            return [AuditFinding(
                check_id=self.id, family=self.family, verdict=Verdict.NOT_CHECKED,
                title="Не удалось разобрать HTML для проверки 152-ФЗ",
                severity=Severity.INFO, detail=str(exc)[:300],
            )]

        base_url = snapshot.final_url or snapshot.url
        findings: list[AuditFinding] = []

        policy = _policy_link(root, base_url)
        if policy:
            findings.append(AuditFinding(
                check_id="privacy/policy-link", family=self.family, verdict=Verdict.OK,
                title="Ссылка на политику обработки данных найдена",
                severity=Severity.INFO, subject=policy, norm_ref=NORM_POLICY,
                evidence={"url": policy},
            ))
        else:
            findings.append(AuditFinding(
                check_id="privacy/policy-link", family=self.family,
                verdict=Verdict.NEEDS_REVIEW,
                title="Ссылка на политику обработки данных не найдена",
                severity=Severity.MEDIUM, norm_ref=NORM_POLICY,
                detail="Проверьте вручную: политика может быть по другому адресу "
                       "или в подвале, скрытом от обхода.",
            ))

        forms: list[_FormInfo] = []
        for index, form in enumerate(root.xpath("//form")):
            if len(forms) >= _MAX_FORMS:
                break
            if info := _form_info(root, form, index, base_url):
                forms.append(info)

        for info in forms:
            has_consent = info.consent_checkbox or info.consent_text
            findings.append(AuditFinding(
                check_id="privacy/form-consent", family=self.family,
                verdict=Verdict.OK if has_consent else Verdict.VIOLATION,
                title=("Форма собирает согласие перед отправкой" if has_consent
                       else "Форма собирает персональные данные без согласия"),
                severity=Severity.INFO if has_consent else Severity.HIGH,
                subject=", ".join(info.fields),
                norm_ref=None if has_consent else NORM_CONSENT,
                detail=f"Форма #{info.index + 1}" + (f" → {info.action}" if info.action else ""),
                evidence={
                    "form_index": info.index,
                    "action": info.action,
                    "fields": info.fields,
                    "consent_checkbox": info.consent_checkbox,
                    "consent_text": info.consent_text,
                    "policy_link": info.policy_link,
                },
            ))
        return findings


class OfferCheck:
    """Ссылка на оферту или пользовательское соглашение."""

    id = "privacy/offer-link"
    family = "privacy"
    capabilities = frozenset({Capability.STATIC})

    def run(self, snapshot: PageSnapshot) -> list[AuditFinding]:
        if not snapshot.ok or not snapshot.html.strip():
            return [AuditFinding(
                check_id=self.id, family=self.family, verdict=Verdict.NOT_CHECKED,
                title="HTML недоступен для проверки оферты",
                severity=Severity.INFO,
            )]
        try:
            root = lxml_html.document_fromstring(snapshot.html)
        except Exception:
            return [AuditFinding(
                check_id=self.id, family=self.family, verdict=Verdict.NOT_CHECKED,
                title="Не удалось разобрать HTML для проверки оферты",
                severity=Severity.INFO,
            )]

        base_url = snapshot.final_url or snapshot.url
        urls: list[str] = []
        for link in root.xpath("//a[@href]"):
            href = (link.get("href") or "").strip()
            if not href or href.startswith(("#", "javascript:", "mailto:", "tel:")):
                continue
            if _OFFER_HREF.search(href) or _OFFER_TEXT.search(_text(link)):
                url = urljoin(base_url, href)
                if url not in urls:
                    urls.append(url)

        if urls:
            return [AuditFinding(
                check_id=self.id, family=self.family, verdict=Verdict.OK,
                title="Ссылка на оферту или условия найдена",
                severity=Severity.INFO, subject=urls[0],
                evidence={"urls": urls[:10]},
            )]
        return [AuditFinding(
            check_id=self.id, family=self.family, verdict=Verdict.NEEDS_REVIEW,
            title="Ссылка на оферту или условия не найдена",
            severity=Severity.LOW,
            detail="Проверьте вручную: документ может быть в подвале или на отдельной странице.",
        )]


class PolicyContentCheck:
    """Проверка страницы, на которую ведёт ссылка на политику."""

    id = "privacy/policy-content"
    family = "privacy"
    capabilities = frozenset({Capability.STATIC})

    def run(self, snapshot: PageSnapshot) -> list[AuditFinding]:
        if not snapshot.ok:
            if snapshot.status_code in (404, 410):
                return [AuditFinding(
                    check_id=self.id, family=self.family, verdict=Verdict.VIOLATION,
                    title=f"Политика по ссылке недоступна: HTTP {snapshot.status_code}",
                    severity=Severity.HIGH, subject=snapshot.url, norm_ref=NORM_POLICY,
                )]
            return [AuditFinding(
                check_id=self.id, family=self.family, verdict=Verdict.NOT_CHECKED,
                title="Не удалось открыть страницу политики",
                severity=Severity.INFO, subject=snapshot.url,
                detail=(snapshot.error or snapshot.reason or "")[:300],
            )]

        text = snapshot.text or ""
        url = snapshot.final_url or snapshot.url
        if len(text) < 200:
            return [AuditFinding(
                check_id=self.id, family=self.family, verdict=Verdict.NEEDS_REVIEW,
                title="Страница политики подозрительно короткая",
                severity=Severity.MEDIUM, subject=url, norm_ref=NORM_POLICY,
                detail=f"Извлечено символов: {len(text)}.",
            )]
        if not _POLICY_PAGE_MARKER.search(text):
            return [AuditFinding(
                check_id=self.id, family=self.family, verdict=Verdict.NEEDS_REVIEW,
                title="Страница по ссылке не похожа на политику обработки данных",
                severity=Severity.MEDIUM, subject=url, norm_ref=NORM_POLICY,
                detail="В тексте нет слов о политике, персональных данных или их обработке.",
            )]

        found = [name for name, pattern in _POLICY_SECTIONS if pattern.search(text)]
        missing = [name for name, _ in _POLICY_SECTIONS if name not in found]
        findings = [AuditFinding(
            check_id=self.id, family=self.family, verdict=Verdict.OK,
            title="Политика обработки данных открывается",
            severity=Severity.INFO, subject=url, norm_ref=NORM_POLICY,
            evidence={"sections_found": found, "text_length": len(text)},
        )]
        if missing:
            findings.append(AuditFinding(
                check_id="privacy/policy-sections", family=self.family,
                verdict=Verdict.NEEDS_REVIEW,
                title=f"В политике не найдены разделы: {len(missing)}",
                severity=Severity.MEDIUM, subject=", ".join(missing),
                norm_ref=NORM_POLICY,
                detail="Поиск по тексту, а не юридическая оценка полноты политики.",
                evidence={"missing": missing, "found": found},
            ))
        return findings
