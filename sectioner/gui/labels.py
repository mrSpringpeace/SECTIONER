"""Čitelná jména hran a bodů. Vnitřní jména jsou stálá a anglická."""
from __future__ import annotations

from ..i18n import tr

_WORDS = {
    "web": "stojina", "stem": "stojina", "flange": "pásnice", "lip": "lem", "bend": "ohyb", "fillet": "kout",
    "toe": "zaoblení", "end": "čelo", "out": "vně", "in": "uvnitř", "l": "vlevo", "r": "vpravo",
    "top": "nahoře", "bottom": "dole", "left": "vlevo", "right": "vpravo", "tip": "konec", "h": "pásnice",
    "v": "stojiny", "heel": "pata", "base": "základna", "corner": "roh", "bl": "vlevo dole",
    "br": "vpravo dole", "tl": "vlevo nahoře", "tr": "vpravo nahoře",
}
_WHOLE = {
    "top": "horní hrana", "bottom": "dolní hrana", "left": "levá hrana", "right": "pravá hrana",
    "rim": "obvod", "bore": "otvor", "start": "čelo na začátku", "end": "čelo na konci",
}
_SIDES = {"left": "celá levá strana", "right": "celá pravá strana"}
_FIRST = {"top": "horní pásnice", "bottom": "dolní pásnice"}
_WHERE = {"a": "začátek", "mid": "střed", "b": "konec", "center": "střed oblouku"}
_POINTS = {"centroid": "těžiště", "origin": "počátek dílu"}
DATUMS = {"a": "od začátku", "mid": "od středu", "b": "od konce"}


def _words(name: str) -> str:
    return " ".join(tr(_WORDS[w]) if w in _WORDS else w for w in name.split("_"))


def edge_label(name: str) -> str:
    if name in _WHOLE:
        return tr(_WHOLE[name])
    first, _, rest = name.partition("_")
    if first[:1] == "w" and first[1:].isdigit():
        return tr("stěna {n}", n=first[1:]) + (f" {_words(rest)}" if rest else "")
    if first[:1] == "e" and first[1:].isdigit():
        return tr("hrana {n}", n=first[1:]) + (f" {_words(rest)}" if rest else "")
    if first in _FIRST and rest:
        return f"{tr(_FIRST[first])} {_words(rest)}"
    return _words(name)


def path_label(name: str) -> str:
    """Strana čáry jako jedna dráha přes všechny její hrany."""
    return tr(_SIDES[name]) if name in _SIDES else edge_label(name)


def point_label(name: str) -> str:
    if name in _POINTS:
        return tr(_POINTS[name])
    if ":" in name:
        return tr("řídicí bod u uzlu {n}", n=name.partition(":")[0].removeprefix("n"))
    if name[:1] == "n" and name[1:].isdigit():
        return tr("uzel {n}", n=name[1:])
    edge, dot, where = name.rpartition(".")
    if dot and where in _WHERE:
        return f"{edge_label(edge)} – {tr(_WHERE[where])}"
    return _words(name)


def source_texts() -> list[str]:
    """Texty, které se překládají přes proměnnou; hlídá je test překladu."""
    tables = (_WORDS, _WHOLE, _SIDES, _FIRST, _WHERE, _POINTS, DATUMS)
    return [text for table in tables for text in table.values()]
