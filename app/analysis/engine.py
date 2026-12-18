"""Движок лингвистических правил «Ревизор».

Юридическая рамка (актуально на 12.2026):
- ст. 10.1 Закона РФ «О защите прав потребителей» (в силе с 01.03.2026,
  введена ФЗ №168-ФЗ): информация для публичного ознакомления потребителей
  размещается на русском языке; иноязычная версия допустима при идентичности.
- ст. 5 ч. 5 п. 1 ФЗ «О рекламе» (38-ФЗ): в рекламе не допускаются
  иностранные слова и выражения, искажающие смысл информации.
- ФЗ №53-ФЗ «О государственном языке РФ»: русский — обязательный язык
  информирования.
- Исключения: товарные знаки, фирменные наименования, термины из
  нормативных словарей.

Движок выдаёт находки с типом, уверенностью и ссылкой на норму.
"""
import re
from collections.abc import Iterator
from dataclasses import dataclass
from unicodedata import normalize

from app.analysis.lexicon import Lexicon
from app.analysis.tokenizer import Token, tokenize

# --- Нормы права для привязки находок ---------------------------------------
NORM_CONSUMER_INFO = "ст. 10.1 Закона о защите прав потребителей"
NORM_ADVERTISING = "ст. 5 ч. 5 ФЗ «О рекламе» (38-ФЗ)"
NORM_STATE_LANG = "ФЗ №53-ФЗ «О государственном языке РФ»"

# --- Статические исключения: сокращения, технические термины ----------------
_STATIC_EXCEPTIONS = {
    # канцелярские сокращения
    "обл", "респ", "ул", "д", "г", "стр", "оф", "кв", "т", "тел",
    "ао", "ооо", "пао", "зао", "тм", "ип", "инн", "кпп", "огрн",
    "руб", "коп",
    # техническое
    "info", "www", "http", "https", "html", "css", "js",
    "api", "url", "pdf", "jpg", "jpeg", "png", "gif", "svg", "webp",
    "json", "xml", "ajax", "cdn", "ssl", "tls", "dns", "ftp",
    "browser",
    # валюты и языковые метки
    "usd", "eur", "cny", "rub", "gbp", "jpy", "kzt", "byn", "amd",
    "azn", "kgs", "uzs", "tjs", "mnt", "en", "ru",
}

# Кириллические англицизмы: характерные суффиксы и корни.
# Используется только для понижения/повышения confidence, не как вердикт.
# Для слов, известных pymorphy, проверяем только строгие суффиксы —
# корни («сайт», «бизнес») дают слишком много ложных срабатываний.
_ANGLO_SUFFIXES = [
    r"стайл$", r"шоп$", r"стор$", r"хаб$", r"плей$", r"бук$", r"каст$",
    r"фуд$", r"фит$", r"чат$", r"бокс$", r"мол$", r"ворк$",
    r"кей$", r"сет$", r"^крамбл$", r"^лайфхак$",
]
_ANGLO_ROOTS = [
    "лайф", "маркет", "менедж", "бренд", "тренд", "хайп", "дедлайн",
    "кейс", "релиз", "апдейт", "фейк", "оффер", "профит",
    "стартап", "юзер", "контент", "холдинг", "бизнес", "дизайн",
    "онлайн", "оффлайн", "принтер", "монитор", "сайт", "блог",
]

# Полностью освоенные заимствования: есть в «Словаре иностранных слов»,
# но в массовом употреблении не считаются нарушением.
_ASSIMILATED = {
    "сайт", "бизнес", "менеджер", "дизайн", "онлайн", "оффлайн",
    "маркетинг", "тренд", "кейс", "рейтинг", "супер", "гипер",
    "маркет", "бренд", "контент", "холдинг", "юзер", "стартап",
    "принтер", "монитор", "блог", "кофе", "кафе", "кино", "радио",
    "телефон", "компьютер", "факс", "мультфильм",
}

_ROMAN_RE = re.compile(r"^[IVXLCDM]+$", re.IGNORECASE)
_ADDRESS = re.compile(
    r"(?<![\w.+-])(?:mailto:)?[\w.+-]+@(?:[\w-]+\.)+[a-zа-яё]{2,}\b|"
    r"\b(?:https?://|www\.)[^\s<>«»]+|"
    r"(?<![\w.-])(?:[\w-]+\.)+(?:ru|com|net|org|io|рф|online|shop|info|biz|site|dev|su|"
    r"[a-zа-яё]{2,63}(?=[/?#]))\b(?:[/?#][^\s<>«»]*)?",
    re.IGNORECASE,
)
_MIXED_DIGIT_RE = re.compile(r"[а-яА-ЯёЁa-zA-Z][0-9]|[0-9][а-яА-ЯёЁa-zA-Z]")
_STANDARD_NUMBER = re.compile(r'\bISO(?:/IEC)?[ \u00a0\u202f]+\d{1,6}\b')


@dataclass
class Finding:
    word: str
    normal_form: str
    violation_type: str
    confidence: float   # 0..1
    norm_ref: str | None
    context: str
    position: int


_LABELS = {"email", "e-mail", "cookie", "cookies", "online", "offline", "horeca"}
_ACTIONS = set("""
    login logout register subscribe unsubscribe download upload checkout cancel search
    sign log add buy order read book join learn try get start send submit save share
    continue next back close open apply pay view select accept decline reset delete
""".split())
_TERMS = _ACTIONS | set("""
    team club food sale free delivery service festival show chefs shipping support
    site website web internet smart shop store marketing manager office premium
    standard basic mini maxi super hyper ultra mega menu home cart basket contacts
    contact news help about more catalog catalogue wishlist profile settings password
    account feedback discount price payment reservation booking cashback newsletter
""".split())
_CONTEXT_END = r'\b[^\S\r\n]*(?:[:—–-][^\S\r\n]*)?[«“"]?\Z'
_PERSON = re.compile(
    r"\b(?:автор|шеф|повар|спикер|эксперт|доктор|гость|директор|основатель|врач|"
    r"режисс[её]р|тренер|дизайнер|фотограф|фото|ведущий|интервью с|выступал[аи]?|выступил[аи]?)"
    + _CONTEXT_END, re.I,
)
_BRAND = re.compile(
    r"\b(?:бренд|марка|компани[яи]|сервис|платформа|приложение|производитель|ресторан[а]?)"
    + _CONTEXT_END, re.I,
)
_BUTTON = re.compile(r"\b(?:кнопк[ауе]|нажмите|выберите|пункт меню)" + _CONTEXT_END, re.I)
_PARTICLES = {"de", "del", "da", "di", "du", "van", "von", "der", "la"}
_CONNECTORS = {"of", "for", "to", "and", "or", "the", "in", "on", "with"}


def is_known_label(value: str) -> bool:
    word = value.lower()
    return word in _TERMS or word in _LABELS


def mask_code(text: str, ranges: list[tuple[int, int]]) -> str:
    """Маскируем технические фрагменты с сохранением позиций и границ фраз."""
    if not ranges:
        return text
    parts = []
    previous = 0
    for start, end in ranges:
        parts.extend((text[previous:start], '\n' * (end - start)))
        previous = end
    parts.append(text[previous:])
    return ''.join(parts)


def _latin_type(raw: str, prefix: str) -> str:
    words = raw.split()
    generic = "foreign_phrase" if len(words) > 1 else "foreign_word"
    if raw.lower() in _LABELS or _BUTTON.search(prefix):
        return generic
    if _BRAND.search(prefix):
        return "possible_trademark"
    # Двух заглавных букв недостаточно для имени. Роль важнее регистра фамилии.
    if _PERSON.search(prefix) and all(w[0].isupper() or w in _PARTICLES for w in words):
        return "possible_name"
    if re.search(r"[a-z][A-Z]", raw) or (raw.istitle() and len(words) == 1 and raw.lower() not in _TERMS):
        return "possible_trademark"
    return generic


def _units(text: str, excluded: set[str]) -> Iterator[Token]:
    """Объединяем заголовки в пределах строки, сохраняя исходный срез."""
    masked = _ADDRESS.sub(lambda m: " " * len(m[0]), text)
    masked = _STANDARD_NUMBER.sub(lambda m: ' ' * len(m[0]), masked)
    tokens = tokenize(masked)
    boundaries = excluded | _LABELS | _STATIC_EXCEPTIONS
    # Сначала ищем многословные записи, пока не объединили соседние надписи.
    starts = {w.split(" ", 1)[0] for w in excluded if " " in w}
    if starts:
        max_words = max(w.count(" ") + 1 for w in excluded)
        skip: set[int] = set()
        for index, token in enumerate(tokens):
            phrase = token["normal_form"]
            if phrase not in starts:
                continue
            for j in range(index + 1, min(index + max_words, len(tokens))):
                gap = text[tokens[j - 1]["end"]:tokens[j]["start"]]
                if not re.fullmatch(r"[ \u00a0\u202f]+", gap):
                    break
                phrase += " " + tokens[j]["normal_form"]
                if phrase in excluded:
                    skip.update(range(index, j + 1))
        tokens = [token for index, token in enumerate(tokens) if index not in skip]
    i = 0
    while i < len(tokens):
        first = tokens[i]
        i += 1
        nf = first["normal_form"]
        if nf in excluded or normalize("NFC", first["raw_text"].lower()) in excluded:
            continue
        if (first["language_hint"] != "en" or not first["raw_text"][0].isupper()
                or nf in boundaries or len(nf) < 2):
            yield first
            continue
        end = first["end"]
        parts = [nf]
        limit = min(i + 7, len(tokens))
        for j in range(i, limit):
            tok = tokens[j]
            if not re.fullmatch(r"[ \u00a0\u202f]+", text[end:tok["start"]]):
                break
            word = tok["normal_form"]
            year = len(parts) >= 2 and re.fullmatch(r"(?:19|20)\d\d", word)
            if word in boundaries:
                break
            if not year and (tok["language_hint"] != "en" or len(word) < 2):
                break
            if not year and not tok["raw_text"][0].isupper():
                # Частицы имён и связки не захватываем в конце строки.
                if word in _PARTICLES or word in _CONNECTORS:
                    following = tokens[j + 1] if j + 1 < limit else None
                    joins = (following and following["language_hint"] == "en"
                             and following["raw_text"][0].isupper()
                             and len(following["normal_form"]) >= 2
                             and following["normal_form"] not in boundaries
                             and re.fullmatch(r"[ \u00a0\u202f]+", text[tok["end"]:following["start"]]))
                    if not joins and not (nf in {"sign", "log"} and word == "in"):
                        break
                elif nf not in _ACTIONS or word not in {"now", "more", "out", "up"}:
                    break
            parts.append(word)
            end = tok["end"]
            i += 1
            if year:
                break
        yield {**first, "normal_form": " ".join(parts), "raw_text": text[first["start"]:end], "end": end}


def _is_anglicism_cyrillic(word: str, strict: bool = False) -> bool:
    w = word.lower()
    if len(w) < 4:
        return False
    # «-естор/-истор» — русские слова на -тор (инвестор, транзистор),
    # а не заимствованный «-стор» (шопстор, фудстор).
    suffix_hit = any(
        re.search(s, w) for s in _ANGLO_SUFFIXES
        if not (s == r"стор$" and re.search(r"[аеёиоуыэюя]стор$", w))
    )
    if strict:
        return suffix_hit
    return suffix_hit or any(r in w for r in _ANGLO_ROOTS)


def _is_roman_numeral(word: str) -> bool:
    return bool(_ROMAN_RE.match(word))


def _context_around(text: str, start: int, end: int, radius: int = 60) -> str:
    s = max(0, start - radius)
    e = min(len(text), end + radius)
    return re.sub(r"\s+", " ", text[s:e]).strip()


def analyze_text(
    text: str,
    lexicon: Lexicon,
    exceptions: set[str] | None = None,
    trademarks: set[str] | None = None,
    *,
    analysis_text: str | None = None,
) -> list[Finding]:
    """Токенизируем маскированную копию, контекст берём из оригинала."""
    if analysis_text is None:
        analysis_text = text
    elif len(analysis_text) != len(text):
        raise ValueError('Маскирование должно сохранять позиции символов')
    excluded = {" ".join(normalize("NFC", w).lower().split())
                for w in (exceptions or set()) | (trademarks or set())}
    # Справочник исключений может содержать прежнюю машинную лемму.
    if "крамбла" in excluded:
        excluded.add("крамбл")
    findings: list[Finding] = []

    for tok in _units(analysis_text, excluded):
        raw = tok["raw_text"]
        nf = tok["normal_form"].lower()
        lang = tok["language_hint"]
        if lang == "other":
            continue

        # --- исключения ---
        if nf in _STATIC_EXCEPTIONS or re.fullmatch(r"\d+-фз", nf):
            continue
        if nf == "охл" and text.startswith(".", tok["end"]):
            continue
        if nf == 'рец' and text.startswith('.', tok['end']) and re.search(
            r'\d[ \u00a0\u202f]+$', text[max(0, tok['start'] - 8):tok['start']]
        ):
            continue
        if nf == 'запеч' and re.match(r'\.\s+ролл\b', text[tok['end']:tok['end'] + 16], re.I):
            continue
        if _is_roman_numeral(raw):
            continue
        if _MIXED_DIGIT_RE.search(raw):
            continue
        # одиночные буквы: кириллица — инициалы/сокращения; латиница — переменные
        if len(raw) == 1:
            continue

        in_lexicon = lexicon.contains(nf)
        in_foreign_dict = lexicon.is_foreign_word(nf)

        # --- кириллица ---
        if lang == "ru":
            if (
                in_foreign_dict
                and nf not in _ASSIMILATED
                and _is_anglicism_cyrillic(nf)
            ):
                # Есть в «Словаре иностранных слов» И выглядит как заимствование —
                # подтверждённый англицизм (традиция/музей не флагаем: корней нет).
                findings.append(
                    Finding(
                        word=raw,
                        normal_form=nf,
                        violation_type="cyrillic_loanspelling",
                        confidence=0.55,
                        norm_ref=NORM_STATE_LANG,
                        context=_context_around(text, tok["start"], tok["end"]),
                        position=tok["start"],
                    )
                )
                continue
            if in_lexicon:
                continue
            # Имя собственное с заглавной — не нарушение
            if raw[0].isupper() and nf not in {"крамбл", "лайфхак"}:
                continue
            if tok["is_known"]:
                # Слово известно pymorphy, но нет в нормативных словарях.
                # Англицизмы — кандидат на проверку (низкая уверенность).
                if _is_anglicism_cyrillic(nf, strict=True):
                    findings.append(
                        Finding(
                            word=raw,
                            normal_form=nf,
                            violation_type="cyrillic_loanspelling",
                            confidence=0.35,
                            norm_ref=NORM_STATE_LANG,
                            context=_context_around(text, tok["start"], tok["end"]),
                            position=tok["start"],
                        )
                    )
                continue
            # Неизвестное pymorphy слово
            is_anglo = _is_anglicism_cyrillic(nf)
            findings.append(
                Finding(
                    word=raw,
                    normal_form=nf,
                    violation_type="cyrillic_loanspelling" if is_anglo else "unrecognized_word",
                    confidence=0.5 if is_anglo else 0.2,
                    norm_ref=NORM_STATE_LANG if is_anglo else None,
                    context=_context_around(text, tok["start"], tok["end"]),
                    position=tok["start"],
                )
            )
            continue

        # --- латиница ---
        if in_foreign_dict:
            findings.append(
                Finding(
                    word=raw,
                    normal_form=nf,
                    violation_type="foreign_word",
                    confidence=0.8,
                    norm_ref=f"{NORM_CONSUMER_INFO}; {NORM_ADVERTISING}",
                    context=_context_around(text, tok["start"], tok["end"]),
                    position=tok["start"],
                )
            )
            continue
        if in_lexicon:
            continue
        ctx = _context_around(text, tok["start"], tok["end"])
        kind = _latin_type(raw, analysis_text[max(0, tok["start"] - 48):tok["start"]])
        if kind in {"possible_name", "possible_trademark"}:
            findings.append(
                Finding(
                    word=raw,
                    normal_form=nf,
                    violation_type=kind,
                    confidence=0.2,
                    norm_ref=None,
                    context=ctx,
                    position=tok["start"],
                )
            )
        else:
            findings.append(
                Finding(
                    word=raw,
                    normal_form=nf,
                    violation_type=kind,
                    confidence=0.6,
                    norm_ref=f"{NORM_CONSUMER_INFO}; {NORM_ADVERTISING}",
                    context=ctx,
                    position=tok["start"],
                )
            )

    return findings


def group_findings(findings: list[Finding]) -> list[dict]:
    """Группировка (normal_form, violation_type) -> count + примеры контекстов.
    Для таблицы отчёта — вместо тысячи строк."""
    groups: dict[tuple[str, str], dict] = {}
    for f in findings:
        key = (f.normal_form, f.violation_type)
        g = groups.setdefault(
            key,
            {
                "word": f.word,
                "normal_form": f.normal_form,
                "violation_type": f.violation_type,
                "confidence": f.confidence,
                "norm_ref": f.norm_ref,
                "count": 0,
                "contexts": [],
            },
        )
        g["count"] += 1
        if len(g["contexts"]) < 3 and f.context:
            g["contexts"].append(f.context)
    return sorted(groups.values(), key=lambda g: -g["count"])
