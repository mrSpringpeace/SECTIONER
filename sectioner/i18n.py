"""Angličtina a čeština. Zdrojové texty jsou české, ``tr`` je podle volby přeloží."""
from __future__ import annotations

from .i18n_en import EN

DEFAULT = "en"
_language = DEFAULT


def set_language(code: str) -> None:
    global _language
    _language = code if code in ("cs", "en") else DEFAULT


def language() -> str:
    return _language


def tr(text: str, **values: object) -> str:
    """Přeloží text a doplní do něj hodnoty ``{jmeno}``."""
    if _language == "en":
        text = EN.get(text, text)
    return text.format(**values) if values else text
