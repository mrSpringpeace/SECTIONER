"""Zadání průřezu: parametry, díly, kotvy a operace. Všechna čísla jsou texty s výrazem."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

OUTLINE = "outline"   # druh dílu s volným obrysem
LINE = "line"         # čára s tloušťkou


class ModelError(ValueError):
    """Úpravu nejde provést; zpráva je určená uživateli."""


@dataclass(frozen=True)
class GeomRef:
    """Odkaz na pojmenovanou hranu nebo bod dílu. ``instance`` je vyhrazené pro kus řady."""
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
    """Oblouk do uzlu: bodem, kterým prochází, rádiusem, nebo poloosami elipsy a jejich natočením.

    Kladný rádius nebo první poloosa zatáčí doleva.
    """
    via: tuple[str, str] | None = None
    r: str | None = None
    ell: tuple[str, str, str] | None = None


@dataclass
class Node:
    """Uzel obrysu. ``edge`` je trvalé jméno hrany, která z uzlu vychází."""
    id: str
    edge: str
    y: str
    z: str
    arc: ArcSpec | None = None


@dataclass
class Outline:
    """První smyčka je vnější obrys, další jsou díry. Čára s tloušťkou má smyčku jednu a smí být otevřená."""
    loops: list[list[Node]] = field(default_factory=list)
    closed: bool = True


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
        """Jméno dílu nebo operace pro uživatele."""
        found = self.parts.get(item) or self.operations.get(item)
        return found.name if found else item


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
    for loop in part.outline.loops if part.outline else ():
        for node in loop:
            node.y, node.z = fn(node.y), fn(node.z)
            if node.arc and node.arc.via:
                node.arc.via = (fn(node.arc.via[0]), fn(node.arc.via[1]))
            if node.arc and node.arc.ell:
                a, b, turn = node.arc.ell
                node.arc.ell = (fn(a), fn(b), fn(turn))
            if node.arc and node.arc.r is not None:
                node.arc.r = fn(node.arc.r)
