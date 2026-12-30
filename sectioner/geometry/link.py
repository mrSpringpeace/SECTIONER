"""Spojení samostatných křivek do smyček a otevřených čar."""
from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace

import numpy as np
from scipy.spatial import cKDTree
from shapely.geometry import Point, Polygon

from .boolean import fine
from .curves import Arc, Bezier, Contour, Ellipse, Line, Path, Pt, Segment

SAME = 2e-3        # bližší konce jsou pro CAD týž bod
SHORT = 0.1        # do této velikosti se mezera zavře posunutím konce, větší přemostí úsečka


@dataclass(frozen=True)
class Gap:
    """Volný konec čáry a k němu nejbližší jiný volný konec."""
    p: Pt
    q: Pt

    @property
    def size(self) -> float:
        return math.dist(self.p, self.q)


@dataclass(frozen=True)
class Strand:
    """Souvislý sled úseků. ``joined`` jsou mezery, které se při spojování zavřely."""
    path: Path
    gaps: tuple[Gap, ...] = ()
    joined: tuple[Gap, ...] = ()


def _same(a: Segment, b: Segment) -> bool:
    ends = min(max(math.dist(a.p, b.p), math.dist(a.q, b.q)), max(math.dist(a.p, b.q), math.dist(a.q, b.p)))
    whole = math.dist(a.p, a.q) < SAME and math.dist(b.p, b.q) < SAME
    if whole and all(isinstance(s, Arc) for s in (a, b)):           # celá kružnice může začínat jinde
        return math.dist(a.center, b.center) < SAME and abs(a.radius - b.radius) < SAME
    return ends < SAME and math.dist(a.mid, b.mid) < SAME


class Known:
    """Množina úseků, která pozná tentýž úsek nakreslený znovu."""

    def __init__(self) -> None:
        self._cells: dict[tuple[int, int], list[Segment]] = defaultdict(list)

    @staticmethod
    def _cell(s: Segment) -> tuple[int, int]:
        spot = s.center if isinstance(s, Arc) else s.mid
        return math.floor(spot[0]), math.floor(spot[1])

    def __contains__(self, s: Segment) -> bool:
        y, z = self._cell(s)
        near = (self._cells.get((y + i, z + j), ()) for i in (-1, 0, 1) for j in (-1, 0, 1))
        return any(_same(s, t) for cell in near for t in cell)

    def add(self, segments: Iterable[Segment]) -> list[Segment]:
        """Přidá úseky a vrátí ty nové. Úseky nulové délky zahodí."""
        fresh = []
        for s in segments:
            if s.length >= SAME and s not in self:
                self._cells[self._cell(s)].append(s)
                fresh.append(s)
        return fresh


def distinct(segments: Iterable[Segment]) -> list[Segment]:
    """Vynechá úseky nulové délky a úseky, které leží přesně na jiném."""
    return Known().add(segments)


class _Clusters:
    """Sloučené koncové body; konec úseku ``i`` má číslo ``2i`` (začátek) nebo ``2i + 1``."""

    def __init__(self, ends: Sequence[Pt]):
        self._parent = list(range(len(ends)))
        for a, b in cKDTree(np.array(ends)).query_pairs(SAME):
            self.join(a, b)

    def find(self, i: int) -> int:
        while self._parent[i] != i:
            self._parent[i] = self._parent[self._parent[i]]
            i = self._parent[i]
        return i

    def join(self, a: int, b: int) -> None:
        self._parent[self.find(a)] = self.find(b)

    def members(self) -> dict[int, list[int]]:
        out = defaultdict(list)
        for i in range(len(self._parent)):
            out[self.find(i)].append(i)
        return out


def _walk(count: int, clusters: _Clusters) -> list[tuple[list[int], bool]]:
    """Sledy konců, kterými se do úseků vstupuje, a zda je sled uzavřený. Na rozvětvení sled končí."""
    members, used, out = clusters.members(), [False] * count, []

    def follow(end: int) -> list[int]:
        row = []
        while not used[end // 2]:
            used[end // 2] = True
            row.append(end)
            spot = members[clusters.find(end ^ 1)]
            if len(spot) != 2:
                break
            end = spot[0] if spot[1] == end ^ 1 else spot[1]
        return row
    for spot in members.values():
        if len(spot) != 2:
            for end in spot:
                if not used[end // 2]:
                    out.append(follow(end))
    out += [follow(2 * i) for i in range(count) if not used[i]]
    return [(row, clusters.find(row[0]) == clusters.find(row[-1] ^ 1)) for row in out]


def link(segments: Iterable[Segment], gap: float = 0.0) -> list[Strand]:
    """Spojí úseky do sledů. Volné konce do vzdálenosti ``gap`` spojí taky, nejbližší napřed."""
    segments = distinct(segments)
    if not segments:
        return []
    ends = [p for s in segments for p in (s.p, s.q)]
    clusters = _Clusters(ends)

    def loose() -> list[int]:
        return [spot[0] for spot in clusters.members().values() if len(spot) == 1]
    joined: dict[int, Gap] = {}
    free = loose()
    if gap > SAME and len(free) > 1:
        pairs = cKDTree(np.array([ends[i] for i in free])).query_pairs(gap)
        for a, b in sorted(pairs, key=lambda ab: (math.dist(ends[free[ab[0]]], ends[free[ab[1]]]), ab)):
            a, b = free[a], free[b]
            alone = a // 2 == b // 2 and segments[a // 2].length < 3 * math.dist(ends[a], ends[b])
            if a in joined or b in joined or alone:      # krátká čára se nezavírá sama do sebe
                continue
            joined[a] = joined[b] = Gap(ends[a], ends[b])
            clusters.join(a, b)
    free = loose()
    tree = cKDTree(np.array([ends[i] for i in free])) if len(free) > 1 else None

    def nearest(end: int) -> Gap | None:
        if tree is None or end not in free:
            return None
        _, found = tree.query(ends[end], 2)
        return Gap(ends[end], next(ends[free[i]] for i in found if free[i] != end))
    out = []
    for row, closed in _walk(len(segments), clusters):
        path: list[Segment] = []
        closing: list[Gap] = []
        for i, end in enumerate(row):
            before = row[i - 1] ^ 1
            if (i or closed) and end in joined and before in joined:
                closing.append(Gap(ends[before], ends[end]))
                if closing[-1].size > SHORT:
                    path.append(Line(ends[before], ends[end]))
            s = segments[end // 2]
            path.append(s.reversed() if end % 2 else s)
        gaps = [] if closed else [nearest(row[0]), nearest(row[-1] ^ 1)]
        out.append(Strand(Path(tuple(_divided(path)), closed), tuple(g for g in gaps if g), tuple(closing)))
    return out


def _divided(path: list[Segment]) -> list[Segment]:
    """Rozdělí úseky, které jedna hrana obrysu nepopíše: dlouhé oblouky elips a spline uzavřený do sebe."""
    out: list[Segment] = []
    for s in path:
        n = 1
        if isinstance(s, Ellipse):
            n = math.ceil(abs(s.sweep) / (0.9 * math.pi))
        elif isinstance(s, Bezier) and math.dist(s.p, s.q) < SAME:
            n = 2
        out += [replace(s, start=s.start + s.sweep * i / n, sweep=s.sweep / n) for i in range(n)] if n > 1 else [s]
    return out


def nest(loops: Sequence[Path]) -> list[list[int]]:
    """Přiřadí díry obrysům: každá skupina začíná pořadím vnějšího obrysu a pokračuje jeho dírami."""
    rings = []
    for path in loops:
        points = Contour(path.segments).flatten(fine)
        rings.append(Polygon(points).buffer(0) if len(points) > 2 else Polygon())
    order = sorted(range(len(rings)), key=lambda i: -rings[i].area)
    parent: dict[int, int | None] = {}
    depth: dict[int, int] = {}
    for k, i in enumerate(order):
        spot = rings[i].representative_point() if rings[i].area else Point(loops[i].segments[0].p)
        # nejmenší z větších obrysů, ve kterém smyčka leží celá
        holders = [j for j in order[:k] if rings[j].contains(spot)
                   and rings[i].difference(rings[j].buffer(SAME)).is_empty]
        parent[i] = holders[-1] if holders else None
        depth[i] = depth[holders[-1]] + 1 if holders else 0
    return [[i, *(j for j in order if parent[j] == i)] for i in order if depth[i] % 2 == 0]
