"""Soubor ``.sect``: JSON se zadáním průřezu a s hotovým obrysem pro jiné programy."""
from __future__ import annotations

import json
import os
from dataclasses import asdict
from pathlib import Path
from typing import Any

from ..i18n import tr
from ..model.document import (
    LINE,
    NET,
    ArcSpec,
    Array,
    CustomPoint,
    Document,
    GeomRef,
    Net,
    Node,
    Operation,
    Outline,
    Part,
    Piece,
    Placement,
    Rule,
    Wall,
)
from ..model.expr import format_number
from ..model.resolve import Resolved
from ..model.sketch import KINDS
from .beamer import beamer_section
from .files import write_text

# 2 přidává řady, čáry s tloušťkou a elipsy, 3 spliny, 4 sítě stěn a čtyřhranné trubky, 5 kóty a vazby
VERSION = 5


class SectError(ValueError):
    """Soubor nejde načíst; zpráva je určená uživateli."""


# ── zápis ───────────────────────────────────────────────────────────────────

def _compact(value: Any) -> Any:
    if isinstance(value, dict):
        return {k: _compact(v) for k, v in value.items() if v is not None and (k != "rules" or v)}
    if isinstance(value, list | tuple):
        return [_compact(v) for v in value]
    return value


def _version(doc: Document) -> int:
    """Nejstarší verze formátu, která průřez popíše celý, aby ho otevřel i starší program."""
    oldest = 1
    for p in doc.parts.values():
        nodes = [n for loop in p.outline.loops for n in loop] if p.outline else []
        if p.array or p.kind in (LINE, "ellipse") or any(n.arc and n.arc.ell for n in nodes):
            oldest = max(oldest, 2)
        if any(n.arc and n.arc.bez for n in nodes):
            oldest = max(oldest, 3)
        if p.kind in (NET, "box"):
            oldest = max(oldest, 4)
        if p.outline and p.outline.rules:
            oldest = 5
    return oldest


def dumps(doc: Document, resolved: Resolved, joined: bool = True) -> str:
    data: dict[str, Any] = {"format": "sect", "version": _version(doc), "units": "mm", "name": doc.name, "model": {
        "parameters": [{"name": k, "value": v} for k, v in doc.parameters.items()],
        "parts": [_compact(asdict(p)) for p in doc.parts.values()],
        "operations": [asdict(o) for o in doc.operations.values()],
        "accepted": [list(pair) for pair in doc.accepted]}}
    section = beamer_section(resolved, joined)
    if section is not None:
        data["section"] = section
    return json.dumps(data, ensure_ascii=False, indent=1) + "\n"


def save_sect(path: str | os.PathLike, doc: Document, resolved: Resolved, joined: bool = True) -> bool:
    """Uloží průřez. Vrátí False, když kvůli chybě v zadání chybí hotový obrys."""
    text = dumps(doc, resolved, joined)
    write_text(path, text)
    return not resolved.errors and bool(resolved.assembly.top)


# ── čtení ───────────────────────────────────────────────────────────────────

class _Reader:
    """Položka souboru s kontrolou typů; ``where`` popisuje místo pro hlášení."""

    def __init__(self, data: Any, where: str):
        if not isinstance(data, dict):
            raise self.wrong(where)
        self.data, self.where = data, where

    @staticmethod
    def wrong(where: str) -> SectError:
        return SectError(tr("Soubor je poškozený: {where}.", where=where))

    def text(self, key: str, default: str | None = None) -> str:
        """Text nebo výraz; ručně psané soubory smí mít místo výrazu číslo."""
        value = self.data.get(key, default)
        if isinstance(value, int | float) and not isinstance(value, bool):
            return format_number(value)
        if not isinstance(value, str):
            raise self.wrong(f"{self.where}.{key}")
        return value

    def flag(self, key: str, default: bool = False) -> bool:
        value = self.data.get(key, default)
        if not isinstance(value, bool):
            raise self.wrong(f"{self.where}.{key}")
        return value

    def choice(self, key: str, allowed: tuple[str, ...], default: str | None = None) -> Any:
        value = self.data.get(key, default)
        if value not in allowed:
            raise self.wrong(f"{self.where}.{key}")
        return value

    def items(self, key: str) -> list[Any]:
        value = self.data.get(key, [])
        if not isinstance(value, list):
            raise self.wrong(f"{self.where}.{key}")
        return value

    def readers(self, key: str) -> list[_Reader]:
        return [_Reader(v, f"{self.where}.{key}[{i}]") for i, v in enumerate(self.items(key))]

    def child(self, key: str) -> _Reader | None:
        value = self.data.get(key)
        return None if value is None else _Reader(value, f"{self.where}.{key}")

    def texts(self, key: str) -> list[str]:
        value = self.items(key)
        return [_Reader({"value": v}, f"{self.where}.{key}").text("value") for v in value]

    def pair(self, key: str) -> tuple[str, str]:
        value = self.texts(key)
        if len(value) != 2:
            raise self.wrong(f"{self.where}.{key}")
        return value[0], value[1]


def _placement(r: _Reader | None) -> Placement:
    if r is None:
        return Placement()
    kind = r.choice("kind", ("origin", "point", "edge"), "origin")
    t = r.child("target")
    target = None
    if t:
        target = GeomRef(t.text("part"), t.text("name"), t.text("instance") if "instance" in t.data else None)
    if kind != "origin" and target is None:
        raise r.wrong(f"{r.where}.target")
    return Placement(r.text("ref", "centroid"), kind, target, r.choice("datum", ("a", "mid", "b"), "mid"),
                     r.text("d1", "0"), r.text("d2", "0"), r.text("angle", "0"),
                     r.flag("relative_angle"), r.flag("mirror"))


def _node(r: _Reader) -> Node:
    a = r.child("arc")
    arc = None
    if a:
        if "ell" in a.data:
            values = a.texts("ell")
            if len(values) != 3:
                raise r.wrong(f"{a.where}.ell")
            arc = ArcSpec(ell=(values[0], values[1], values[2]))
        elif "bez" in a.data:
            points = a.texts("bez")
            if len(points) != 4:
                raise r.wrong(f"{a.where}.bez")
            arc = ArcSpec(bez=(points[0], points[1], points[2], points[3]))
        else:
            arc = ArcSpec(via=a.pair("via")) if "via" in a.data else ArcSpec(r=a.text("r"))
    return Node(r.text("id"), r.text("edge"), r.text("y"), r.text("z"), arc)


def _outline(r: _Reader | None) -> Outline | None:
    if r is None:
        return None
    loops = []
    for i, loop in enumerate(r.items("loops")):
        holder = _Reader({"nodes": loop}, f"{r.where}.loops[{i}]")
        loops.append([_node(n) for n in holder.readers("nodes")])
    names = [x for loop in loops for n in loop for x in (n.id, n.edge)]
    if len(set(names)) != len(names):
        raise r.wrong(f"{r.where}.loops")
    rules = [Rule(k.text("id"), k.choice("kind", tuple(KINDS)), k.text("a"), k.text("b", ""), k.text("value", ""))
             for k in r.readers("rules")]
    if len({k.id for k in rules}) != len(rules):
        raise r.wrong(f"{r.where}.rules")
    return Outline(loops, r.flag("closed", True), rules)


def _net(r: _Reader | None) -> Net | None:
    if r is None:
        return None
    nodes = r.child("nodes")
    walls = [Wall(w.text("id"), w.text("a"), w.text("b"), w.text("t"), w.text("off", "0"))
             for w in r.readers("walls")]
    if nodes is None or len({w.id for w in walls}) != len(walls):
        raise r.wrong(f"{r.where}.walls")
    return Net({name: nodes.pair(name) for name in nodes.data}, walls, r.flag("merged"))


def _array(r: _Reader | None) -> Array | None:
    if r is None:
        return None
    pieces = r.child("pieces")
    found = {n: pieces.child(n) for n in pieces.data} if pieces else {}
    if any(p is None or not n.isdecimal() or str(int(n)) != n or int(n) < 2 for n, p in found.items()):
        raise r.wrong(f"{r.where}.pieces")
    return Array(r.text("count", ""), r.text("pitch", ""), r.text("end", "0"), r.text("direction", "0"),
                 {n: Piece(p.text("shift", "0"), p.flag("omit")) for n, p in found.items()})


def _part(r: _Reader) -> Part:
    dims = r.child("dims")
    if "#" in r.text("id"):                      # vyhrazené pro kusy řad
        raise r.wrong(f"{r.where}.id")
    return Part(r.text("id"), r.text("name"), r.text("kind"),
                {k: dims.text(k) for k in dims.data} if dims else {}, _placement(r.child("placement")),
                [CustomPoint(p.text("name"), p.text("base", "centroid"), p.text("dy", "0"), p.text("dz", "0"))
                 for p in r.readers("points")], _outline(r.child("outline")), r.flag("free"),
                r.choice("side", ("mid", "left", "right"), "mid"), _array(r.child("array")), _net(r.child("net")))


def _by_key(items: list[tuple[str, Any]], where: str) -> dict[str, Any]:
    out = dict(items)
    if len(out) != len(items):
        raise _Reader.wrong(where)
    return out


def loads(text: str) -> Document:
    try:
        raw = json.loads(text)
    except (ValueError, RecursionError):
        raise SectError(tr("Soubor není platný JSON.")) from None
    if not isinstance(raw, dict) or raw.get("format") != "sect":
        raise SectError(tr("Soubor není průřez SECTIONERu."))
    version = raw.get("version")
    if isinstance(version, int) and version > VERSION:
        raise SectError(tr("Soubor uložila novější verze programu."))
    if version not in range(1, VERSION + 1) or isinstance(version, bool | float) or "model" not in raw:
        raise _Reader.wrong("model" if version in range(1, VERSION + 1) else "version")
    if raw.get("units", "mm") != "mm":
        raise SectError(tr("Soubor není v milimetrech."))
    m = _Reader(raw["model"], "model")
    parts = _by_key([(p.id, p) for p in map(_part, m.readers("parts"))], "model.parts")
    operations = [Operation(r.text("id"), r.text("name"),
                            r.choice("kind", ("union", "difference", "intersection")),
                            r.text("target"), r.texts("tools"), r.flag("free")) for r in m.readers("operations")]
    named = _by_key([(o.id, o) for o in operations], "model.operations")
    if set(named) & set(parts):
        raise _Reader.wrong("model.operations")
    return Document(
        name=_Reader(raw, "").text("name", ""),
        parameters=_by_key([(r.text("name"), r.text("value")) for r in m.readers("parameters")],
                           "model.parameters"),
        parts=parts, operations=named,
        accepted=[_Reader({"pair": p}, "model.accepted").pair("pair") for p in m.items("accepted")])


def load_sect(path: str | os.PathLike) -> Document:
    try:
        text = Path(path).read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        raise SectError(tr("Soubor není průřez SECTIONERu.")) from None
    return loads(text)
