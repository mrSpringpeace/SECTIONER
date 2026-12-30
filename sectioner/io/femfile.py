"""Společné čtení souborů řešičů: řádky i s vloženými soubory a rozpoznání formátu."""
from __future__ import annotations

import gc
from collections.abc import Callable
from pathlib import Path, PureWindowsPath

from ..i18n import tr
from ..model.fem import FemModel

FEM_SUFFIXES = (".bdf", ".nas", ".dat", ".inp")
_DEEP = 10


class FemError(ValueError):
    """Model nejde přečíst; zpráva je určená uživateli."""


def area_only(area: float) -> str:
    """Důvod, proč se nepřevezme prut, o kterém soubor uvádí jen plochu a tuhosti."""
    return tr("soubor nepopisuje rozměry průřezu, plocha v jednotkách souboru je {area}", area=f"{area:.6g}")


def _text(path: Path) -> list[str]:
    try:
        raw = path.read_bytes()
    except OSError as e:
        why = f" {e.strerror}" if e.strerror else ""
        raise FemError(tr("Soubor {name} nejde otevřít.", name=path.name) + why) from None
    if b"\0" in raw[:4096]:
        raise FemError(tr("Soubor {name} není textový vstup řešiče.", name=path.name))
    try:
        return raw.decode("utf-8-sig").splitlines()
    except UnicodeDecodeError:
        return raw.decode("latin-1").splitlines()


def read_lines(path: Path, include: Callable[[list[str], int], tuple[str, int] | None],
               home: Path | None = None, depth: int = 0) -> list[str]:
    """Řádky souboru, vložené soubory na svém místě. Hledají se u souboru, který je vkládá, a u hlavního."""
    if depth > _DEEP:
        raise FemError(tr("Soubory se vkládají do kruhu."))
    home = home or path.parent
    lines = _text(path)
    if not any("INCLUDE" in s[:12].upper() for s in lines):
        return lines
    out: list[str] = []
    i = 0
    while i < len(lines):
        found = include(lines, i) if "INCLUDE" in lines[i][:12].upper() else None
        if found is None:
            out.append(lines[i])
            i += 1
            continue
        name, used = found
        spots = [folder / Path(*PureWindowsPath(name).parts) for folder in (path.parent, home)] if name else []
        spot = next((s for s in spots if s.is_file()), None)
        if spot is None:
            raise FemError(tr("Vložený soubor {name} chybí.", name=name))
        out += read_lines(spot, include, home, depth + 1)
        i += used
    return out


def read_fem(path: Path) -> FemModel:
    """Přečte model podle přípony; sporný obsah pozná podle klíčových slov."""
    from .abaqus import read_abaqus
    from .nastran import read_nastran
    head = [s.strip().upper() for s in _text(path)[:2000]]
    abaqus = any(s.startswith(("*NODE", "*HEADING", "*PART", "*ELEMENT", "*INCLUDE")) for s in head)
    running = gc.isenabled()
    gc.disable()             # statisíce karet by úklid paměti procházel pořád dokola
    try:
        model = read_abaqus(path) if abaqus else read_nastran(path)
    finally:
        if running:
            gc.enable()
    if not model.size:
        raise FemError(tr("V modelu nejsou žádné skořepiny ani pruty."))
    return model
