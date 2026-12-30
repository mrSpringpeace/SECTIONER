"""Zadání průřezu: parametry, díly, kotvy a operace. Všechna čísla jsou texty s výrazem."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

OUTLINE = "outline"   # druh dílu s volným obrysem
LINE = "line"         # čára s tloušťkou
NET = "net"           # síť stěn z řezu modelem


class ModelError(ValueError):
    """Úpravu nejde provést; zpráva je určená uživateli."""


@dataclass(frozen=True)
class GeomRef:
    """Odkaz na pojmenovanou hranu nebo bod dílu. ``instance`` je číslo kusu řady od 2."""
    part: str
    name: str
    instance: str | None = None


@dataclass
class Placement:
    ref: str = "centroid"
    kind: Literal["origin", "point", "edge"] = "origin"
    target: GeomRef | None = None
    datum: Literal["a", "mid", "b"] = "mid"
    d1: str = "0"
    d2: str = "0"
    angle: str = "0"
    relative_angle: bool = False
    mirror: bool = False


@dataclass
class CustomPoint:
    """Vlastní bod dílu, zadaný v místních osách od jiného jeho bodu."""
    name: str
    base: str = "centroid"
    dy: str = "0"
    dz: str = "0"


@dataclass
class ArcSpec:
    """Křivka do uzlu: oblouk daný bodem, kterým prochází, rádiusem, nebo poloosami elipsy a jejich
    natočením, anebo spline daný dvěma řídicími body.

    Kladný rádius nebo první poloosa zatáčí doleva.
    """
    via: tuple[str, str] | None = None
    r: str | None = None
    ell: tuple[str, str, str] | None = None
    bez: tuple[str, str, str, str] | None = None


@dataclass
class Node:
    """Uzel obrysu. ``edge`` je trvalé jméno hrany, která z uzlu vychází."""
    id: str
    edge: str
    y: str
    z: str
    arc: ArcSpec | None = None


@dataclass
class Rule:
    """Kóta nebo vazba. ``a`` a ``b`` jsou uzly, hrany nebo středy oblouků ``<hrana>.c``, ``value`` má jen kóta."""
    id: str
    kind: str
    a: str
    b: str = ""
    value: str = ""


@dataclass
class Outline:
    """První smyčka je vnější obrys, další jsou díry. Čára s tloušťkou má smyčku jednu a smí být otevřená."""
    loops: list[list[Node]] = field(default_factory=list)
    closed: bool = True
    rules: list[Rule] = field(default_factory=list)


@dataclass
class Wall:
    """Stěna sítě z uzlu ``a`` do ``b``. ``off`` posouvá její střednici doleva od spojnice uzlů."""
    id: str
    a: str
    b: str
    t: str
    off: str = "0"


@dataclass
class Net:
    """Síť stěn. S ``merged`` se překryvy v uzlech sjednotí, jinak se plochy stěn sčítají."""
    nodes: dict[str, tuple[str, str]] = field(default_factory=dict)
    walls: list[Wall] = field(default_factory=list)
    merged: bool = False


@dataclass
class Piece:
    """Výjimka jednoho kusu řady: posun po dráze, nebo vynechání."""
    shift: str = "0"
    omit: bool = False


@dataclass
class Array:
    """Řada. Prázdný počet znamená kolik se vejde, prázdná rozteč rovnoměrné rozdělení ke konci dráhy."""
    count: str = ""
    pitch: str = ""
    end: str = "0"                 # odsazení posledního kusu od konce dráhy
    direction: str = "0"           # směr řady bez dráhy [°]
    pieces: dict[str, Piece] = field(default_factory=dict)


@dataclass
class Part:
    id: str
    name: str
    kind: str
    dims: dict[str, str] = field(default_factory=dict)
    placement: Placement = field(default_factory=Placement)
    points: list[CustomPoint] = field(default_factory=list)
    outline: Outline | None = None
    free: bool = False             # tažením se neukotví ani na něj nic jiného
    side: Literal["mid", "left", "right"] = "mid"    # kam od nakreslené čáry leží tloušťka
    array: Array | None = None
    net: Net | None = None


@dataclass
class Operation:
    id: str
    name: str
    kind: Literal["union", "difference", "intersection"]
    target: str
    tools: list[str] = field(default_factory=list)
    free: bool = False


@dataclass
class Document:
    name: str = ""
    parameters: dict[str, str] = field(default_factory=dict)
    parts: dict[str, Part] = field(default_factory=dict)
    operations: dict[str, Operation] = field(default_factory=dict)
    accepted: list[tuple[str, str]] = field(default_factory=list)   # potvrzené mezery a překryvy

    def new_id(self, prefix: str = "p") -> str:
        used = set(self.parts) | set(self.operations)
        i = 1
        while f"{prefix}{i}" in used:
            i += 1
        return f"{prefix}{i}"

    def new_name(self, base: str) -> str:
        used = {p.name for p in self.parts.values()} | {o.name for o in self.operations.values()}
        i = 1
        while f"{base} {i}" in used:
            i += 1
        return f"{base} {i}"

    def label(self, item: str) -> str:
        """Jméno dílu, kusu řady nebo operace pro uživatele."""
        base, _, number = item.partition("#")
        found = self.parts.get(base) or self.operations.get(base)
        return (f"{found.name} #{number}" if number else found.name) if found else item


def piece_id(part_id: str, n: int | str | None) -> str:
    """Označení kusu řady v průřezu; první kus je sám díl."""
    return f"{part_id}#{n}" if n else part_id


def ref_to(item: str, name: str) -> GeomRef:
    """Odkaz na bod nebo hranu dílu či kusu řady."""
    part, _, number = item.partition("#")
    return GeomRef(part, name, number or None)


def part_of(item: str) -> str:
    """Díl, kterému kus řady patří; ostatní označení se nemění."""
    return item.partition("#")[0]


def map_expressions(doc: Document, fn: Callable[[str], str]) -> None:
    """Projde a případně přepíše všechny výrazy v dokumentu."""
    for name, text in doc.parameters.items():
        doc.parameters[name] = fn(text)
    for part in doc.parts.values():
        map_part_expressions(part, fn)


def map_part_expressions(part: Part, fn: Callable[[str], str]) -> None:
    part.dims = {k: fn(v) for k, v in part.dims.items()}
    p = part.placement
    p.d1, p.d2, p.angle = fn(p.d1), fn(p.d2), fn(p.angle)
    for c in part.points:
        c.dy, c.dz = fn(c.dy), fn(c.dz)
    if part.array:
        a = part.array
        a.count, a.pitch, a.end, a.direction = fn(a.count), fn(a.pitch), fn(a.end), fn(a.direction)
        for piece in a.pieces.values():
            piece.shift = fn(piece.shift)
    if part.net:
        part.net.nodes = {k: (fn(y), fn(z)) for k, (y, z) in part.net.nodes.items()}
        for wall in part.net.walls:
            wall.t, wall.off = fn(wall.t), fn(wall.off)
    for rule in part.outline.rules if part.outline else ():
        if rule.value:
            rule.value = fn(rule.value)
    for loop in part.outline.loops if part.outline else ():
        for node in loop:
            node.y, node.z = fn(node.y), fn(node.z)
            if node.arc and node.arc.via:
                node.arc.via = (fn(node.arc.via[0]), fn(node.arc.via[1]))
            if node.arc and node.arc.ell:
                a, b, turn = node.arc.ell
                node.arc.ell = (fn(a), fn(b), fn(turn))
            if node.arc and node.arc.bez:
                node.arc.bez = tuple(map(fn, node.arc.bez))
            if node.arc and node.arc.r is not None:
                node.arc.r = fn(node.arc.r)
