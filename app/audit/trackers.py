"""Каталог известных трекеров и грубая классификация сторон запроса.

Это подсказка аудита, а не вердикт: совпадение по домену говорит «здесь
вероятно счётчик», а решение о нарушении формулирует находка с доказательством.
"""
from __future__ import annotations

from urllib.parse import urlparse

# Проверяем суффикс домена: региональный поддомен google-analytics.com
# относится к Google Analytics. Специфичные домены идут раньше общих.
_TRACKERS: tuple[tuple[str, str], ...] = (
    ("mc.yandex.ru", "Яндекс.Метрика"),
    ("yandexmetrica.com", "Яндекс.Метрика"),
    ("an.yandex.ru", "Яндекс Реклама"),
    ("awaps.yandex.ru", "Яндекс Реклама"),
    ("google-analytics.com", "Google Analytics"),
    ("googletagmanager.com", "Google Tag Manager"),
    ("doubleclick.net", "Google Ads"),
    ("googlesyndication.com", "Google Ads"),
    ("googleadservices.com", "Google Ads"),
    ("google.com/pagead", "Google Ads"),
    ("connect.facebook.net", "Meta Pixel"),
    ("facebook.net", "Meta Pixel"),
    ("top-fwz1.mail.ru", "Mail.ru Top"),
    ("top.mail.ru", "Mail.ru Top"),
    ("vk.com", "VK"),
    ("vk.ru", "VK"),
    ("connect.ok.ru", "OK"),
    ("tiktok.com", "TikTok"),
    ("hotjar.com", "Hotjar"),
    ("clarity.ms", "Microsoft Clarity"),
    ("mixpanel.com", "Mixpanel"),
    ("amplitude.com", "Amplitude"),
    ("segment.com", "Segment"),
    ("jivosite", "JivoSite"),
    ("jivo.ru", "JivoSite"),
    ("calltouch.ru", "Calltouch"),
    ("roistat.com", "Roistat"),
    ("mindbox.ru", "Mindbox"),
    ("retailrocket", "RetailRocket"),
    ("criteo.com", "Criteo"),
    ("criteo.net", "Criteo"),
    ("adroll.com", "AdRoll"),
    ("hubspot.com", "HubSpot"),
    ("hs-scripts.com", "HubSpot"),
    ("intercom.io", "Intercom"),
)

# Cookie, по имени которых виден вендор (значения не собираем).
_COOKIE_TRACKERS: dict[str, str] = {
    "_ga": "Google Analytics",
    "_gid": "Google Analytics",
    "_gat": "Google Analytics",
    "_gcl_au": "Google Ads",
    "_ym_uid": "Яндекс.Метрика",
    "_ym_d": "Яндекс.Метрика",
    "_ym_isad": "Яндекс.Метрика",
    "ymex": "Яндекс.Метрика",
    "_fbp": "Meta Pixel",
    "_hjid": "Hotjar",
    "tmr_lvid": "Mail.ru Top",
    "_tt_enable_cookie": "TikTok",
    "_ttp": "TikTok",
}

# Префиксы ключей localStorage/sessionStorage.
_STORAGE_TRACKERS: tuple[tuple[str, str], ...] = (
    ("_ga", "Google Analytics"),
    ("_gid", "Google Analytics"),
    ("_ym_", "Яндекс.Метрика"),
    ("ymex", "Яндекс.Метрика"),
    ("_fbp", "Meta Pixel"),
    ("_hjid", "Hotjar"),
    ("tmr_", "Mail.ru Top"),
    ("_tt", "TikTok"),
)


def tracker_name(host: str | None) -> str | None:
    host = (host or "").lower().rstrip(".")
    if not host:
        return None
    for domain, name in _TRACKERS:
        if host == domain or host.endswith("." + domain):
            return name
    return None


def tracker_for_cookie(name: str) -> str | None:
    return _COOKIE_TRACKERS.get((name or "").lower())


def tracker_for_storage_key(key: str) -> str | None:
    key = (key or "").lower()
    for prefix, name in _STORAGE_TRACKERS:
        if key.startswith(prefix):
            return name
    return None


def host_of(url: str) -> str:
    try:
        return (urlparse(url).hostname or "").lower()
    except ValueError:
        return ""


def _base_domain(host: str) -> str:
    """Грубая база домена: последние две метки, для IP — целиком.

    Для составных зон вроде co.uk ошибается в сторону «свой»; это осознанно:
    аудит ориентирован на российские домены (.ru/.рф).
    """
    host = host.lower().strip(".")
    labels = host.split(".")
    if len(labels) <= 2:
        return host
    if all(part.isdigit() for part in labels):
        return host
    return ".".join(labels[-2:])


def is_third_party(request_url: str, page_url: str) -> bool:
    request, page = host_of(request_url), host_of(page_url)
    if not request or not page:
        return False
    return _base_domain(request) != _base_domain(page)
