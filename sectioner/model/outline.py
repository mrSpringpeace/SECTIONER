"""Volný obrys a čára s tloušťkou: z uzlů a oblouků sestaví tvar s trvale pojmenovanými hranami."""
from __future__ import annotations

import math
from collections.abc import Callable
from functools import lru_cache

import shapely
from shapely.geometry import Polygon

from ..geometry.boolean import fine, to_polygon
from ..geometry.curves import Arc, Bezier, Chain, Contour, Edge, Ellipse, Line, Pt, Region, Segment, Transform
from ..geometry.stroke import Step, StrokeError, offset_path
from ..i18n import tr
from .document import Outline
from .shapes import BuiltShape, ShapeError
from .sketch import ENode as _Node
from .sketch import Given, given, solved


def _arc_by_radius(p: Pt, q: Pt, r: float) -> Arc:
    chord = math.dist(p, q)
    size = abs(r)
    if size < chord / 2 * (1 - 1e-9):
        raise ShapeError(tr("Rádius {r} je menší než polovina vzdálenosti uzlů.", r=f"{size:g}"))
    half = math.asin(min(1.0, chord / 2 / size))
    side = 1 if r > 0 else -1
    ty, tz = (q[0] - p[0]) / chord, (q[1] - p[1]) / chord
    depth = size * math.cos(half) * side
    center = ((p[0] + q[0]) / 2 - tz * depth, (p[1] + q[1]) / 2 + ty * depth)
    return Arc(center, size, math.atan2(p[1] - center[1], p[0] - center[0]), 2 * half * side)


def _arc_by_ellipse(p: Pt, q: Pt, a: float, b: float, turn: float) -> Ellipse:
    """Kratší oblouk elipsy; po zúžení poloos na jedničku je to oblouk kružnice."""
    size, other, rotation = abs(a), abs(b), math.radians(turn)
    if not size or not other:
        raise ShapeError(tr("Poloosa elipsy musí být větší než nula."))
    back = Transform(-rotation)
    (py, pz), (qy, qz) = back.direction(p), back.direction(q)
    start, end = (py / size, pz / other), (qy / size, qz / other)
    if math.dist(start, end) > 2 * (1 + 1e-9):
        raise ShapeError(tr("Elipsa s poloosami {a} a {b} na vzdálenost uzlů nestačí.", a=f"{size:g}",
                            b=f"{other:g}"))
    unit = _arc_by_radius(start, end, math.copysign(1.0, a))
    center = Transform(rotation).direction((unit.center[0] * size, unit.center[1] * other))
    return Ellipse(center, size, other, rotation, unit.start, unit.sweep)


def arc_through(p: Pt, via: Pt, q: Pt) -> Arc:
    ay, az, by, bz = via[0] - p[0], via[1] - p[1], q[0] - p[0], q[1] - p[1]
    cross = 2 * (ay * bz - az * by)
    scale = max(math.hypot(ay, az), math.hypot(by, bz))
    if abs(cross) <= 1e-9 * scale**2:
        raise ShapeError(tr("Oblouk nejde vést: jeho body leží v přímce."))
    a, b = ay * ay + az * az, by * by + bz * bz
    center = (p[0] + (bz * a - az * b) / cross, p[1] + (ay * b - by * a) / cross)
    start = math.atan2(p[1] - center[1], p[0] - center[0])
    end = math.atan2(q[1] - center[1], q[0] - center[0])
    # průchozí bod vpravo od tětivy znamená oblouk proti směru hodin
    sweep = (end - start) % (2 * math.pi) if cross > 0 else -((start - end) % (2 * math.pi))
    return Arc(center, math.dist(center, p), start, sweep)


def _segment(p: Pt, node: _Node) -> Segment:
    _, _, q, via, r, ell, bez = node
    if math.dist(p, q) < 1e-9:
        raise ShapeError(tr("Dva sousední uzly leží na stejném místě."))
    if via is not None:
        return arc_through(p, via, q)
    if ell is not None:
        return _arc_by_ellipse(p, q, *ell)
    if bez is not None:
        return Bezier((p, *bez, q))
    return Line(p, q) if r is None else _arc_by_radius(p, q, r)


def _loop(nodes: tuple[_Node, ...], ccw: bool) -> tuple[Contour, dict[str, Edge]]:
    following = nodes[1:] + nodes[:1]
    segments = [_segment(n[2], m) for n, m in zip(nodes, following, strict=True)]
    names = [n[1] for n in nodes]
    contour = Contour(tuple(segments))
    if (contour.signed_area > 0) != ccw:
        contour = contour.reversed()
        names.reverse()
    return contour, {name: Edge(s) for name, s in zip(names, contour.segments, strict=True)}


def _ring(contour: Contour) -> Polygon:
    points = contour.flatten(fine)
    ring = Polygon(points) if len(points) > 2 else Polygon()
    if ring.area < 1e-9:
        raise ShapeError(tr("Obrys nemá žádnou plochu."))
    if not ring.is_valid:
        raise ShapeError(tr("Obrys protíná sám sebe."))
    return ring


@lru_cache(maxsize=512)
def _build(loops: tuple[tuple[_Node, ...], ...]) -> BuiltShape:
    contours, edges = [], {}
    for i, nodes in enumerate(loops):
        contour, named = _loop(nodes, ccw=i == 0)
        contours.append(contour)
        edges |= named
    outer, *holes = [_ring(c) for c in contours]
    for hole in holes:
        if not outer.contains(hole):
            raise ShapeError(tr("Díra neleží celá uvnitř obrysu."))
    for i, hole in enumerate(holes):
        if any(shapely.intersection(hole, h).area > 1e-9 for h in holes[:i]):
            raise ShapeError(tr("Díry se překrývají."))
    if not Polygon(outer.exterior, [h.exterior for h in holes]).is_valid:
        raise ShapeError(tr("Díra se dotýká okraje nebo jiné díry."))
    corners = {"origin": (0.0, 0.0), **{n[0]: n[2] for nodes in loops for n in nodes}}
    return BuiltShape(Region(contours[0], tuple(contours[1:])), edges, corners,
                      curves={name: e.seg for name, e in edges.items()})


@lru_cache(maxsize=512)
def _build_line(nodes: tuple[_Node, ...], closed: bool, side: str, t: float) -> BuiltShape:
    following = nodes[1:] + (nodes[:1] if closed else ())
    drawn = [_segment(n[2], m) for n, m in zip(nodes, following, strict=False)]
    names = [n[1] for n in nodes]
    to_left = {"mid": t / 2, "left": t, "right": 0.0}[side]
    try:
        left, right, middle = (offset_path(drawn, closed, d) for d in (to_left, to_left - t, to_left - t / 2))
    except StrokeError:
        raise ShapeError(tr("Čára je na své zakřivení příliš tlustá."), "t") from None
    edges: dict[str, Edge] = {}
    paths: dict[str, Chain] = {}

    def border(steps: list[Step], word: str) -> list[Segment]:
        row = [(i, Edge(s)) for i, s in steps]
        edges.update({f"{names[i]}_{word[0]}": e for i, e in row if i is not None})
        paths[word] = Chain(tuple(e for _, e in row[::-1]), closed)
        return [e.seg for _, e in row]
    there = border(right, "right")
    back = border([(i, s.reversed()) for i, s in left[::-1]], "left")
    if closed:
        rims = sorted((Contour(tuple(there)), Contour(tuple(back))), key=lambda c: -c.signed_area)
        region = Region(rims[0], (rims[1],))
        good = rims[0].signed_area > 0 > rims[1].signed_area
    else:
        end, start = Line(there[-1].q, back[0].p), Line(back[-1].q, there[0].p)
        edges |= {"start": Edge(start), "end": Edge(end)}
        region = Region(Contour((*there, end, *back, start)))
        good = True
    if not good or not to_polygon(region).is_valid:
        raise ShapeError(tr("Čára s touto tloušťkou protíná sama sebe."), "t")
    corners = {"origin": (0.0, 0.0), **{n[0]: n[2] for n in nodes}}
    return BuiltShape(region, edges, corners, paths, dict(zip(names, drawn, strict=False)),
                      tuple((s, t) for _, s in middle))


def build_line(outline: Outline | None, side: str, t: float | None, number: Callable[[str], float]) -> BuiltShape:
    """Sestaví čáru s tloušťkou ``t``; ``side`` říká, na které straně od nakreslené čáry leží."""
    nodes = outline.loops[0] if outline and outline.loops else []
    closed = bool(outline and outline.closed)
    curved = any(n.arc for n in nodes)
    if len(nodes) < (3 if closed and not curved else 2):
        raise ShapeError(tr("Uzavřená čára potřebuje aspoň tři uzly.") if closed
                         else tr("Čára potřebuje aspoň dva uzly."))
    if len(outline.loops) > 1:
        raise ShapeError(tr("Čára s tloušťkou nemůže mít díru."))
    if t is None or t <= 0:
        raise ShapeError(tr("Rozměr {dim} musí být větší než nula.", dim="t"), "t")
    return _build_line(_evaluated(outline, number)[0], closed, side, t)


def build_outline(outline: Outline | None, number: Callable[[str], float]) -> BuiltShape:
    """Sestaví tvar; ``number`` vyčíslí výraz."""
    if outline is None or not outline.loops:
        raise ShapeError(tr("Obrys nemá žádné uzly."))
    for nodes in outline.loops:
        curved = any(n.arc for n in nodes)
        if len(nodes) < (2 if curved else 3):
            raise ShapeError(tr("Obrys potřebuje aspoň tři uzly."))
    return _build(_evaluated(outline, number))


def _evaluated(outline: Outline, number: Callable[[str], float]) -> tuple[tuple[_Node, ...], ...]:
    """Uzly s čísly; kóty a vazby je případně posunou."""
    return solved(evaluate_outline(outline, number)) if outline.rules else _numbers(outline, number)


def evaluate_outline(outline: Outline, number: Callable[[str], float]) -> Given:
    return given(outline, _numbers(outline, number), number)


def _numbers(outline: Outline, number: Callable[[str], float]) -> tuple[tuple[_Node, ...], ...]:
    loops = []
    for nodes in outline.loops:
        loop: list[_Node] = []
        for n in nodes:
            via = r = ell = bez = None
            if n.arc and n.arc.via:
                via = (number(n.arc.via[0]), number(n.arc.via[1]))
            elif n.arc and n.arc.ell:
                ell = (number(n.arc.ell[0]), number(n.arc.ell[1]), number(n.arc.ell[2]))
            elif n.arc and n.arc.bez:
                y1, z1, y2, z2 = map(number, n.arc.bez)
                bez = (y1, z1), (y2, z2)
            elif n.arc:
                r = number(n.arc.r or "0")
            loop.append((n.id, n.edge, (number(n.y), number(n.z)), via, r, ell, bez))
        loops.append(tuple(loop))
    return tuple(loops)
