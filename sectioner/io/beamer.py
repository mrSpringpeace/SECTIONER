"""Hotový obrys průřezu ve tvaru, který čte BEAMER."""
from __future__ import annotations

import json
import os

from shapely.geometry import Polygon

from ..geometry.tolerances import CHORD
from ..model.resolve import Resolved
from .files import write_text


def _tolerance(radius: float) -> float:
    return min(CHORD, radius * 1e-4)


def _points(ring) -> list[dict[str, float]]:
    return [{"y": round(y, 7), "z": round(z, 7)} for y, z in list(ring.coords)[:-1]]


def _body(p: Polygon) -> dict:
    return {"points": _points(p.exterior), "holes": [_points(h) for h in p.interiors]}


def beamer_section(resolved: Resolved, joined: bool = True) -> dict | None:
    """Mnohoúhelníkový průřez, nebo None, když je prázdný nebo má zadání chybu.

    Bez ``joined`` zůstanou dotýkající se díly oddělenými tělesy.
    """
    asm = resolved.assembly
    if resolved.errors or not asm.top:
        return None
    bodies = asm.joined_with(_tolerance) if joined else asm.separate_with(_tolerance)
    return {"type": "polygon", "bodies": [_body(p) for p in bodies]}


def save_beamer(path: str | os.PathLike, name: str, resolved: Resolved, joined: bool = True) -> bool:
    section = beamer_section(resolved, joined)
    if section is None:
        return False
    write_text(path, json.dumps({"name": name, "section": section}, ensure_ascii=False, indent=1))
    return True
