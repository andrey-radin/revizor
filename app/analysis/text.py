"""Текстовые эвристики, общие для сканера и аудита."""
import re


def is_russian_text(text: str) -> bool:
    """Доля кириллицы среди букв ≥ 20% (или >100 кирилл. символов)."""
    if not text:
        return False
    cyr = len(re.findall(r"[Ѐ-ӿ]", text))
    if cyr > 100:
        return True
    letters = len(re.findall(r"[a-zA-ZЀ-ӿ]", text))
    return letters > 0 and cyr / letters > 0.2
