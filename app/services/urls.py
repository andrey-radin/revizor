"""Нормализация адресов сайтов для API."""
from urllib.parse import urlparse


def normalize_url(url: str) -> str:
    """Добавляет схему и проверяет, что адрес похож на сайт.

    Raises:
        ValueError: адрес пустой или без домена.
    """
    url = url.strip()
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    parsed = urlparse(url)
    if not parsed.netloc or "." not in parsed.netloc:
        raise ValueError("Некорректный URL")
    return url
