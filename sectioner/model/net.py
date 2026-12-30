"""Síť stěn: střednice skořepin z řezu modelem, které se smějí libovolně větvit.

Stěna je obdélník délka × tloušťka na spojnici dvou uzlů, případně odsazený do strany. Plocha a momenty
sítě jsou součtem těchto obdélníků, takže odpovídají řešiči; ``merged`` je sjednotí ve skutečný tvar.
"""
from __future__ import annotations

import math
from collections.abc import Callable
from functools import lru_cache

import shapely
from shapely.geometry import MultiPoint, Polygon

from ..geometry.boolean import pieces
from ..geometry.curves import Contour, Edge, Line, Pt, Region
from ..geometry.tolerances import JOIN
from ..i18n import tr
from .document import Net
from .shapes import BuiltShape, ShapeError

SNAP = 1e-6          # na tolik se zaokrouhlí body sjednoceného tvaru
_Wall = tuple[str, str, str, float, float]


def _faces(line: Line, t: float) -> tuple[Line, Line]:
    """Levý a pravý líc stěny, oba ve směru střednice."""
    ty, tz = line.tangent
    shift = (-tz * t / 2, ty * t / 2)
    return tuple(Line((line.p[0] + s * shift[0], line.p[1] + s * shift[1]),
                      (line.q[0] + s * shift[0], line.q[1] + s * shift[1])) for s in (1, -1))  # type: ignore


def _crossing(a: Line, b: Line) -> Pt | None:
    (uy, uz), (vy, vz) = a.tangent, b.tangent
    det = uy * vz - uz * vy
    if abs(det) < 0.02:
        return None
    s = ((b.p[0] - a.p[0]) * vz - (b.p[1] - a.p[1]) * vy) / det
    return a.p[0] + s * uy, a.p[1] + s * uz


def _bridge(a: tuple[Line, float], b: tuple[Line, float], corner: bool) -> tuple[Polygon, float]:
    """Klín mezi čely dvou stěn, které začínají ve společném uzlu, a mezera mezi čely.

    V rohu dvou stěn sahá až k průsečíku líců, takže obě plochy sečtené dají totéž co skutečný tvar.
    """
    (la, ra), (lb, rb) = _faces(*a), _faces(*b)
    points = [la.p, ra.p, lb.p, rb.p]
    reach = 2 * max(a[1], b[1])
    if corner:                                   # obě stěny vedou od uzlu, levý líc jedné navazuje na pravý druhé
        spots = [p for p in (_crossing(la, rb), _crossing(ra, lb)) if p]
        points += [p for p in spots if min(math.dist(p, a[0].p), math.dist(p, b[0].p)) < reach]
    gap = shapely.LineString((la.p, ra.p)).distance(shapely.LineString((lb.p, rb.p)))
    return MultiPoint(points).convex_hull, gap


@lru_cache(maxsize=256)
def _build(nodes: tuple[tuple[str, Pt], ...], walls: tuple[_Wall, ...], merged: bool) -> BuiltShape:
    place = dict(nodes)
    lines: list[tuple[Line, float]] = []
    ends: dict[str, list[int]] = {}
    for i, (_, a, b, t, off) in enumerate(walls):
        line = Line(place[a], place[b])
        if line.length < 1e-9:
            raise ShapeError(tr("Stěna sítě má nulovou délku."))
        ty, tz = line.tangent
        lines.append((Line((line.p[0] - tz * off, line.p[1] + ty * off),
                           (line.q[0] - tz * off, line.q[1] + ty * off)), t))
        ends.setdefault(a, []).append(2 * i)
        ends.setdefault(b, []).append(2 * i + 1)
    solids = [Polygon((left.p, right.p, right.q, left.q)) for left, right in (_faces(*w) for w in lines)]
    joints = tuple((row[0], other) for row in ends.values() for other in row[1:])
    for row in ends.values():
        from_node = [(lines[e // 2][0].reversed() if e % 2 else lines[e // 2][0], lines[e // 2][1]) for e in row]
        for k, w in enumerate(from_node[1:], 1):
            wedge, gap = min((_bridge(v, w, len(row) == 2) for v in from_node[:k]), key=lambda found: found[1])
            if merged and gap > JOIN:
                raise ShapeError(tr("Stěny na sebe kvůli odsazení nedoléhají, skutečné plochy nejdou určit."))
            if isinstance(wedge, Polygon):
                solids.append(wedge)
    found = pieces(shapely.union_all(solids, grid_size=SNAP))
    if len(found) != 1:
        raise ShapeError(tr("Stěny sítě spolu nesouvisejí."))
    holes = [h for h in found[0].interiors if not Polygon(h).buffer(-JOIN).is_empty]
    region = Region(_contour(found[0].exterior), tuple(map(_contour, holes)))
    edges: dict[str, Edge] = {}
    for (name, *_), (left, right) in zip(walls, (_faces(*w) for w in lines), strict=True):
        edges[f"{name}_l"], edges[f"{name}_r"] = Edge(left.reversed()), Edge(right)
    return BuiltShape(region, edges, {"origin": (0.0, 0.0), **place}, walls=tuple(lines), joints=joints,
                      summed=not merged)


def _contour(ring) -> Contour:
    points = list(ring.coords)
    return Contour(tuple(Line(p, q) for p, q in zip(points, points[1:], strict=False)))


def build_net(net: Net | None, number: Callable[[str], float]) -> BuiltShape:
    if net is None or not net.walls:
        raise ShapeError(tr("Síť nemá žádné stěny."))
    known: dict[str, float] = {}

    def value(text: str) -> float:               # tatáž tloušťka se opakuje u stovek stěn
        if text not in known:
            known[text] = number(text)
        return known[text]
    walls = []
    for w in net.walls:
        t = value(w.t)
        if t <= 0:
            raise ShapeError(tr("Tloušťka stěny musí být větší než nula."))
        if w.a not in net.nodes or w.b not in net.nodes:
            raise ShapeError(tr("Stěna sítě vede do uzlu, který chybí."))
        walls.append((w.id, w.a, w.b, t, value(w.off)))
    nodes = tuple((name, (value(y), value(z))) for name, (y, z) in net.nodes.items())
    return _build(nodes, tuple(walls), net.merged)
