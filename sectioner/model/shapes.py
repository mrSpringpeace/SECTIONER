"""Parametrické tvary s pojmenovanými hranami.

Jméno hrany ani bodu nezávisí na rozměrech, aby na ně šlo trvale kotvit. Rádius 0 proto
hranu nezruší, jen ji zkrátí na nulu.
"""
from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from functools import cached_property

from shapely.geometry import MultiPolygon, Polygon

from ..calc.area import Moments, polygon_moments, region_moments
from ..geometry.boolean import to_polygon
from ..geometry.curves import Arc, Chain, Contour, Edge, Ellipse, Line, Pt, Region, Segment
from ..i18n import tr


class ShapeError(ValueError):
    """Z rozměrů nejde tvar sestavit; ``dim`` je klíč rozměru, který vadí."""

    def __init__(self, message: str, dim: str = ""):
        super().__init__(message)
        self.dim = dim


@dataclass(frozen=True)
class DimDef:
    key: str
    label: str
    default: float | None = None   # None = nepovinný, dopočítá se
    hint: str = ""


@dataclass(frozen=True)
class BuiltShape:
    region: Region
    edges: dict[str, Edge]
    corners: dict[str, Pt] = field(default_factory=dict)
    paths: dict[str, Chain] = field(default_factory=dict)    # celé strany čáry
    curves: dict[str, Segment] = field(default_factory=dict)  # nakreslené úseky volného tvaru nebo čáry
    walls: tuple[tuple[Segment, float], ...] = ()    # střednice s tloušťkou; prázdné = není známá
    # která čela stěn se stýkají: 2·i je začátek a 2·i + 1 konec stěny i; None = stěny navazují po řadě
    joints: tuple[tuple[int, int], ...] | None = None
    summed: bool = False                             # veličiny jsou součet stěn, ne sjednocený tvar

    @cached_property
    def moments(self) -> Moments:
        return polygon_moments(self.strips) if self.summed else region_moments(self.region)

    @cached_property
    def strips(self) -> MultiPolygon:
        """Rovné stěny jako obdélníky, které se smějí překrývat."""
        out = []
        for s, t in self.walls:
            (ty, tz), h = s.tangent, t / 2       # type: ignore[union-attr]
            out.append(Polygon([(s.p[0] + tz * h, s.p[1] - ty * h), (s.q[0] + tz * h, s.q[1] - ty * h),
                                (s.q[0] - tz * h, s.q[1] + ty * h), (s.p[0] - tz * h, s.p[1] + ty * h)]))
        return MultiPolygon(out)

    @cached_property
    def polygon(self) -> Polygon:
        """Jemný mnohoúhelník v místních osách; drží se kvůli rychlému posouvání dílů."""
        return to_polygon(self.region)

    @cached_property
    def points(self) -> dict[str, Pt]:
        """Všechny body, za které jde díl uchopit nebo na ně kotvit."""
        out: dict[str, Pt] = {"centroid": self.moments.centroid, **self.corners}
        for name, e in self.edges.items():
            out[f"{name}.a"], out[f"{name}.mid"], out[f"{name}.b"] = e.a, e.mid, e.b
            if isinstance(e.seg, Arc | Ellipse):
                out[f"{name}.center"] = e.seg.center
        return out


@dataclass(frozen=True)
class ShapeKind:
    key: str
    label: str
    group: str
    dims: tuple[DimDef, ...]
    build: Callable[[dict[str, float]], BuiltShape]


@dataclass(frozen=True)
class _V:
    """Vrchol obrysu: hrana, která z něj vede, a případné zaoblení."""
    y: float
    z: float
    edge: str
    arc: str = ""
    r: float = 0.0
    dim: str = ""


def _outline(vertices: list[_V], corners: dict[str, Pt] | None = None) -> BuiltShape:
    """Obrys proti směru hodin z vrcholů; zaoblí vypuklé rohy i kouty."""
    n = len(vertices)
    heads = []
    for v, w in zip(vertices, vertices[1:] + vertices[:1], strict=True):
        length = math.hypot(w.y - v.y, w.z - v.z)
        heads.append(((w.y - v.y) / length, (w.z - v.z) / length, length))
    trims, arcs = [], []
    for i, v in enumerate(vertices):
        (uy, uz, _), (wy, wz, _) = heads[i - 1], heads[i]
        turn = math.atan2(uy * wz - uz * wy, uy * wy + uz * wz)
        trim = v.r * math.tan(abs(turn) / 2)
        side = 1 if turn > 0 else -1
        start = (v.y - uy * trim, v.z - uz * trim)
        center = (start[0] - uz * v.r * side, start[1] + uy * v.r * side)
        arcs.append(Arc(center, v.r, math.atan2(uz, uy) - side * math.pi / 2, turn))
        trims.append(trim)
    segments: list[Segment] = []
    edges: dict[str, Edge] = {}
    for i, v in enumerate(vertices):
        w, k = vertices[(i + 1) % n], (i + 1) % n
        uy, uz, length = heads[i]
        if trims[i] + trims[k] > length + 1e-9:
            worst = max((v, w), key=lambda x: x.r)
            raise ShapeError(tr("Rádius {dim} se do tvaru nevejde.", dim=worst.dim), worst.dim)
        if v.arc:
            segments.append(arcs[i])
            edges[v.arc] = Edge(arcs[i])
        p = (v.y + uy * trims[i], v.z + uz * trims[i])
        q = (w.y - uy * trims[k], w.z - uz * trims[k])
        if trims[i] + trims[k] >= length - 1e-9:
            q = p
        line = Line(p, q, (uy, uz))
        segments.append(line)
        edges[v.edge] = Edge(line)
    return BuiltShape(Region(Contour(tuple(segments))), edges, corners or {})


def _midline(t: float, r: float, *points: Pt) -> tuple[tuple[Segment, float], ...]:
    """Střednice ohýbaného profilu z rohů střednice; ohyby mají střední rádius ``r + t/2``."""
    walls: list[tuple[Segment, float]] = []
    start, middle = points[0], r + t / 2
    for p, v, q in zip(points, points[1:], points[2:], strict=False):
        a, b = math.dist(p, v), math.dist(v, q)
        (uy, uz), (wy, wz) = ((v[0] - p[0]) / a, (v[1] - p[1]) / a), ((q[0] - v[0]) / b, (q[1] - v[1]) / b)
        turn = math.atan2(uy * wz - uz * wy, uy * wy + uz * wz)
        trim, side = middle * math.tan(abs(turn) / 2), math.copysign(1.0, turn)
        end = (v[0] - uy * trim, v[1] - uz * trim)
        center = (end[0] - uz * middle * side, end[1] + uy * middle * side)
        walls += [(Line(start, end), t),
                  (Arc(center, middle, math.atan2(uz, uy) - side * math.pi / 2, turn), t)]
        start = (v[0] + wy * trim, v[1] + wz * trim)
    return (*walls, (Line(start, points[-1]), t))


def _straight(*rows: tuple[float, Sequence[Pt]]) -> tuple[tuple[Segment, float], ...]:
    """Rovné stěny z lomených čar s tloušťkou."""
    return tuple((Line(p, q), t) for t, points in rows for p, q in zip(points, points[1:], strict=False))


def _need(condition: bool, dim: str, message: str) -> None:
    if not condition:
        raise ShapeError(message, dim)


def _too_small(dim: str) -> str:
    return tr("Rozměr {dim} je proti ostatním příliš malý.", dim=dim)


def _toe(d: dict[str, float], *thicknesses: float) -> float:
    limit = min(thicknesses)
    r = d.get("r2", limit)
    _need(r <= limit + 1e-12, "r2", tr("Rádius r2 nesmí být větší než tloušťka."))
    return r


def _rect(d):
    y, z = d["b"] / 2, d["h"] / 2
    shape = _outline([_V(-y, -z, "bottom"), _V(y, -z, "right"), _V(y, z, "top"), _V(-y, z, "left")],
                    {"corner_bl": (-y, -z), "corner_br": (y, -z), "corner_tr": (y, z), "corner_tl": (-y, z)})
    long = Line((-y, 0.0), (y, 0.0)) if y >= z else Line((0.0, -z), (0.0, z))
    return replace(shape, walls=((long, 2 * min(y, z)),))


def _round(r: float, bore: float) -> BuiltShape:
    rim = Arc((0.0, 0.0), r, 0.0, 2 * math.pi)
    edges, holes = {"rim": Edge(rim)}, ()
    if bore > 0:
        inner = Arc((0.0, 0.0), bore, 0.0, -2 * math.pi)
        edges["bore"], holes = Edge(inner), (Contour((inner,)),)
    return BuiltShape(Region(Contour((rim,)), holes), edges,
                      {"right": (r, 0.0), "top": (0.0, r), "left": (-r, 0.0), "bottom": (0.0, -r)},
                      walls=((Arc((0.0, 0.0), (r + bore) / 2, 0.0, 2 * math.pi), r - bore),) if bore > 0 else ())


def _circle(d):
    return _round(d["d"] / 2, 0.0)


def _tube(d):
    _need(2 * d["t"] < d["d"], "t", tr("Tloušťka musí být menší než polovina průměru."))
    return _round(d["d"] / 2, d["d"] / 2 - d["t"])


def _box(d):
    y, z, t = d["b"] / 2, d["h"] / 2, d["t"]
    tf = d.get("tf", t)
    _need(y > t, "t", tr("Tloušťka musí být menší než polovina šířky."))
    _need(z > tf, "tf" if "tf" in d else "t", tr("Tloušťka musí být menší než polovina výšky."))
    shape = _outline([_V(-y, -z, "bottom"), _V(y, -z, "right"), _V(y, z, "top"), _V(-y, z, "left")],
                     {"corner_bl": (-y, -z), "corner_br": (y, -z), "corner_tr": (y, z), "corner_tl": (-y, z)})
    p, q = y - t, z - tf
    names = ("bottom_in", "left_in", "top_in", "right_in")
    points = ((p, -q), (-p, -q), (-p, q), (p, q))
    inside = [Line(a, b) for a, b in zip(points, points[1:] + points[:1], strict=True)]
    m, n = y - t / 2, z - tf / 2
    low, high = [(-m, -n), (m, -n)], [(m, n), (-m, n)]
    return replace(shape, region=Region(shape.region.outer, (Contour(tuple(inside)),)),
                   edges=shape.edges | {k: Edge(s) for k, s in zip(names, inside, strict=True)},
                   walls=_straight((tf, low), (t, [low[1], high[0]]), (tf, high), (t, [high[1], low[0]])))


def _ellipse(d):
    y, z = d["b"] / 2, d["h"] / 2
    rim = Ellipse((0.0, 0.0), y, z, 0.0, 0.0, 2 * math.pi)
    edges, holes = {"rim": Edge(rim)}, ()
    if "t" in d:
        _need(d["t"] < rim.tightest, "t", tr("Tloušťka musí být menší než nejmenší poloměr křivosti {r}.",
                                             r=f"{rim.tightest:.4g}"))
        inner = replace(rim, sweep=-2 * math.pi, offset=-d["t"])
        edges["bore"], holes = Edge(inner), (Contour((inner,)),)
    walls = ((replace(rim, offset=-d["t"] / 2), d["t"]),) if "t" in d else ()
    return BuiltShape(Region(Contour((rim,)), holes), edges,
                      {"right": (y, 0.0), "top": (0.0, z), "left": (-y, 0.0), "bottom": (0.0, -z)}, walls=walls)


def _angle(d):
    h, b, t = d["h"], d["b"], d["t"]
    tf = d.get("tf", t)
    _need(b > t, "b", _too_small("b"))
    _need(h > tf, "h", _too_small("h"))
    shape = _outline([
        _V(0, 0, "flange_out"), _V(b, 0, "flange_end"), _V(b, tf, "flange_in"),
        _V(t, tf, "web_in"), _V(t, h, "web_end"), _V(0, h, "web_out"),
    ], {"heel": (0, 0), "tip_h": (b, 0), "tip_v": (0, h)})
    return replace(shape, walls=((Line((b, tf / 2), (t / 2, tf / 2)), tf), (Line((t / 2, tf / 2), (t / 2, h)), t)))


def _ext_l(d):
    h, b, tw, tf, r1 = d["h"], d["b"], d["tw"], d["tf"], d["r1"]
    _need(b > tw, "b", _too_small("b"))
    _need(h > tf, "h", _too_small("h"))
    r2 = _toe(d, tw, tf)
    shape = _outline([
        _V(0, 0, "flange_out"), _V(b, 0, "flange_end"), _V(b, tf, "flange_in", "toe_h", r2, "r2"),
        _V(tw, tf, "web_in", "fillet", r1, "r1"), _V(tw, h, "web_end", "toe_v", r2, "r2"),
        _V(0, h, "web_out"),
    ], {"heel": (0, 0), "tip_h": (b, 0), "tip_v": (0, h)})
    heel = (tw / 2, tf / 2)
    return replace(shape, walls=_straight((tf, [(b, tf / 2), heel]), (tw, [heel, (tw / 2, h)])))


def _ext_t(d):
    h, y, s, tf, r1 = d["h"], d["b"] / 2, d["tw"] / 2, d["tf"], d["r1"]
    _need(y > s, "b", _too_small("b"))
    _need(h > tf, "h", _too_small("h"))
    r2 = _toe(d, tf)
    r3 = d.get("r3", s)
    _need(r3 <= s + 1e-12, "r3", tr("Rádius r3 nesmí být větší než polovina tloušťky stojiny."))
    shape = _outline([
        _V(-y, 0, "flange_out"), _V(y, 0, "flange_end_r"), _V(y, tf, "flange_in_r", "toe_r", r2, "r2"),
        _V(s, tf, "web_r", "fillet_r", r1, "r1"), _V(s, h, "web_end", "tip_r", r3, "r3"),
        _V(-s, h, "web_l", "tip_l", r3, "r3"), _V(-s, tf, "flange_in_l", "fillet_l", r1, "r1"),
        _V(-y, tf, "flange_end_l", "toe_l", r2, "r2"),
    ], {"base": (0, 0), "corner_l": (-y, 0), "corner_r": (y, 0), "stem_top": (0, h)})
    walls = _straight((tf, [(-y, tf / 2), (0, tf / 2), (y, tf / 2)]), (2 * s, [(0, tf), (0, h)]))
    return replace(shape, walls=walls, joints=((1, 2), (1, 4)))


def _ext_u(d):
    h, b, tw, tf, r1 = d["h"], d["b"], d["tw"], d["tf"], d["r1"]
    _need(b > tw, "b", _too_small("b"))
    _need(h > 2 * tf, "h", _too_small("h"))
    r2 = _toe(d, tf)
    shape = _outline([
        _V(0, 0, "bottom_out"), _V(b, 0, "bottom_end"), _V(b, tf, "bottom_in", "toe_bottom", r2, "r2"),
        _V(tw, tf, "web_in", "fillet_bottom", r1, "r1"), _V(tw, h - tf, "top_in", "fillet_top", r1, "r1"),
        _V(b, h - tf, "top_end", "toe_top", r2, "r2"), _V(b, h, "top_out"), _V(0, h, "web_out"),
    ], {"heel_bottom": (0, 0), "heel_top": (0, h), "tip_bottom": (b, 0), "tip_top": (b, h)})
    low, high = (tw / 2, tf / 2), (tw / 2, h - tf / 2)
    return replace(shape, walls=_straight((tf, [(b, low[1]), low]), (tw, [low, high]), (tf, [high, (b, high[1])])))


def _ext_z(d):
    h, s, tf, r1 = d["h"] / 2, d["tw"] / 2, d["tf"], d["r1"]
    right, left = d["b_bot"] - s, s - d["b_top"]
    _need(right > s, "b_bot", _too_small("b_bot"))
    _need(left < -s, "b_top", _too_small("b_top"))
    _need(h > tf, "h", _too_small("h"))
    r2 = _toe(d, tf)
    shape = _outline([
        _V(-s, -h, "bottom_out"), _V(right, -h, "bottom_end"),
        _V(right, tf - h, "bottom_in", "toe_bottom", r2, "r2"),
        _V(s, tf - h, "web_r", "fillet_bottom", r1, "r1"), _V(s, h, "top_out"), _V(left, h, "top_end"),
        _V(left, h - tf, "top_in", "toe_top", r2, "r2"), _V(-s, h - tf, "web_l", "fillet_top", r1, "r1"),
    ], {"heel_bottom": (-s, -h), "heel_top": (s, h), "tip_bottom": (right, -h), "tip_top": (left, h)})
    low, high = (0.0, tf / 2 - h), (0.0, h - tf / 2)
    return replace(shape, walls=_straight((tf, [(right, low[1]), low]), (2 * s, [low, high]),
                                          (tf, [high, (left, high[1])])))


def _ext_i(d):
    h, s, tb, tt, r1 = d["h"], d["tw"] / 2, d["tf_bot"], d["tf_top"], d["r1"]
    yb, yt = d["b_bot"] / 2, d["b_top"] / 2
    _need(yb > s, "b_bot", _too_small("b_bot"))
    _need(yt > s, "b_top", _too_small("b_top"))
    _need(h > tb + tt, "h", _too_small("h"))
    r2 = _toe(d, tb, tt)
    shape = _outline([
        _V(-yb, 0, "bottom_out"), _V(yb, 0, "bottom_end_r"),
        _V(yb, tb, "bottom_in_r", "toe_bottom_r", r2, "r2"), _V(s, tb, "web_r", "fillet_bottom_r", r1, "r1"),
        _V(s, h - tt, "top_in_r", "fillet_top_r", r1, "r1"), _V(yt, h - tt, "top_end_r", "toe_top_r", r2, "r2"),
        _V(yt, h, "top_out"), _V(-yt, h, "top_end_l"),
        _V(-yt, h - tt, "top_in_l", "toe_top_l", r2, "r2"), _V(-s, h - tt, "web_l", "fillet_top_l", r1, "r1"),
        _V(-s, tb, "bottom_in_l", "fillet_bottom_l", r1, "r1"),
        _V(-yb, tb, "bottom_end_l", "toe_bottom_l", r2, "r2"),
    ], {"base": (0, 0), "top": (0, h)})
    walls = _straight((tb, [(-yb, tb / 2), (0, tb / 2), (yb, tb / 2)]), (2 * s, [(0, tb), (0, h - tt)]),
                      (tt, [(-yt, h - tt / 2), (0, h - tt / 2), (yt, h - tt / 2)]))
    return replace(shape, walls=walls, joints=((1, 2), (1, 4), (5, 7), (7, 8)))


def _bent_l(d):
    h, b, t, r = d["h"], d["b"], d["t"], d["r"]
    _need(b > t, "b", _too_small("b"))
    _need(h > t, "h", _too_small("h"))
    shape = _outline([
        _V(0, 0, "flange_out", "bend_out", r + t, "r"), _V(b, 0, "flange_end"), _V(b, t, "flange_in"),
        _V(t, t, "web_in", "bend_in", r, "r"), _V(t, h, "web_end"), _V(0, h, "web_out"),
    ], {"heel": (0, 0), "tip_h": (b, 0), "tip_v": (0, h)})
    return replace(shape, walls=_midline(t, r, (b, t / 2), (t / 2, t / 2), (t / 2, h)))


def _bent_u(d):
    h, bb, bt, t, r = d["h"], d["b_bot"], d["b_top"], d["t"], d["r"]
    _need(bb > t, "b_bot", _too_small("b_bot"))
    _need(bt > t, "b_top", _too_small("b_top"))
    _need(h > 2 * t, "h", _too_small("h"))
    shape = _outline([
        _V(0, 0, "bottom_out", "bend_out_bottom", r + t, "r"), _V(bb, 0, "bottom_end"),
        _V(bb, t, "bottom_in"), _V(t, t, "web_in", "bend_in_bottom", r, "r"),
        _V(t, h - t, "top_in", "bend_in_top", r, "r"), _V(bt, h - t, "top_end"), _V(bt, h, "top_out"),
        _V(0, h, "web_out", "bend_out_top", r + t, "r"),
    ], {"heel_bottom": (0, 0), "heel_top": (0, h), "tip_bottom": (bb, 0), "tip_top": (bt, h)})
    return replace(shape, walls=_midline(t, r, (bb, t / 2), (t / 2, t / 2), (t / 2, h - t / 2), (bt, h - t / 2)))


def _bent_z(d):
    h, s, t, r = d["h"] / 2, d["t"] / 2, d["t"], d["r"]
    right, left = d["b_bot"] - s, s - d["b_top"]
    _need(right > s, "b_bot", _too_small("b_bot"))
    _need(left < -s, "b_top", _too_small("b_top"))
    _need(h > t, "h", _too_small("h"))
    shape = _outline([
        _V(-s, -h, "bottom_out", "bend_out_bottom", r + t, "r"), _V(right, -h, "bottom_end"),
        _V(right, t - h, "bottom_in"), _V(s, t - h, "web_r", "bend_in_bottom", r, "r"),
        _V(s, h, "top_out", "bend_out_top", r + t, "r"), _V(left, h, "top_end"),
        _V(left, h - t, "top_in"), _V(-s, h - t, "web_l", "bend_in_top", r, "r"),
    ], {"heel_bottom": (-s, -h), "heel_top": (s, h), "tip_bottom": (right, -h), "tip_top": (left, h)})
    return replace(shape, walls=_midline(t, r, (right, s - h), (0.0, s - h), (0.0, h - s), (left, h - s)))


def _bent_hat(d):
    h, w, t, r = d["h"], d["b_top"] / 2, d["t"], d["r"]
    i = w - t
    e = i + d["b_lip"]
    _need(i > 0, "b_top", _too_small("b_top"))
    _need(d["b_lip"] > t, "b_lip", _too_small("b_lip"))
    _need(h > t, "h", _too_small("h"))
    big = r + t
    shape = _outline([
        _V(i, 0, "lip_out_r", "lip_bend_out_r", big, "r"), _V(e, 0, "lip_end_r"), _V(e, t, "lip_in_r"),
        _V(w, t, "web_out_r", "lip_bend_in_r", r, "r"), _V(w, h, "top_out", "top_bend_out_r", big, "r"),
        _V(-w, h, "web_out_l", "top_bend_out_l", big, "r"), _V(-w, t, "lip_in_l", "lip_bend_in_l", r, "r"),
        _V(-e, t, "lip_end_l"), _V(-e, 0, "lip_out_l"), _V(-i, 0, "web_in_l", "lip_bend_out_l", big, "r"),
        _V(-i, h - t, "top_in", "top_bend_in_l", r, "r"), _V(i, h - t, "web_in_r", "top_bend_in_r", r, "r"),
    ], {"base": (0, 0), "top": (0, h), "lip_tip_l": (-e, 0), "lip_tip_r": (e, 0)})
    return replace(shape, walls=_midline(
        t, r, (-e, t / 2), (t / 2 - w, t / 2), (t / 2 - w, h - t / 2), (w - t / 2, h - t / 2), (w - t / 2, t / 2),
        (e, t / 2)))


_H, _B = "výška", "šířka"
_TW, _TF, _T = "tloušťka stojiny", "tloušťka pásnice", "tloušťka"
_R1 = DimDef("r1", "rádius v koutě", 3)
_R2 = DimDef("r2", "zaoblení konců", None, "prázdné = tloušťka")
_R = DimDef("r", "vnitřní rádius ohybu", 3)


def _kinds() -> list[ShapeKind]:
    basic, bent, ext = "Základní tvary", "Ohýbané profily", "Tažené profily"
    return [
        ShapeKind("rect", "Obdélník", basic, (DimDef("b", _B, 40), DimDef("h", _H, 3)), _rect),
        ShapeKind("circle", "Kruh", basic, (DimDef("d", "průměr", 20),), _circle),
        ShapeKind("tube", "Trubka", basic, (DimDef("d", "vnější průměr", 20), DimDef("t", _T, 2)), _tube),
        ShapeKind("box", "Čtyřhranná trubka", basic,
                  (DimDef("b", _B, 40), DimDef("h", _H, 30), DimDef("t", "tloušťka svislých stěn", 2),
                   DimDef("tf", "tloušťka vodorovných stěn", None, "prázdné = stejná")), _box),
        ShapeKind("ellipse", "Elipsa", basic,
                  (DimDef("b", _B, 40), DimDef("h", _H, 24), DimDef("t", _T, None, "prázdné = plná")), _ellipse),
        ShapeKind("angle", "Úhelník L", basic,
                  (DimDef("h", _H, 30), DimDef("b", _B, 30), DimDef("t", _T, 3),
                   DimDef("tf", _TF, None, "prázdné = stejná")), _angle),
        ShapeKind("bent_l", "Ohýbaný L", bent,
                  (DimDef("h", _H, 25), DimDef("b", _B, 25), DimDef("t", _T, 1.5), _R), _bent_l),
        ShapeKind("bent_u", "Ohýbaný U", bent,
                  (DimDef("h", _H, 40), DimDef("b_top", "šířka nahoře", 20), DimDef("b_bot", "šířka dole", 20),
                   DimDef("t", _T, 1.5), _R), _bent_u),
        ShapeKind("bent_z", "Ohýbaný Z", bent,
                  (DimDef("h", _H, 40), DimDef("b_top", "šířka nahoře", 20), DimDef("b_bot", "šířka dole", 20),
                   DimDef("t", _T, 1.5), _R), _bent_z),
        ShapeKind("bent_hat", "Klobouk", bent,
                  (DimDef("h", _H, 25), DimDef("b_top", "šířka vrchu", 30), DimDef("b_lip", "šířka lemu", 15),
                   DimDef("t", _T, 1.5), _R), _bent_hat),
        ShapeKind("ext_l", "Tažený L", ext,
                  (DimDef("h", _H, 30), DimDef("b", _B, 30), DimDef("tw", _TW, 3), DimDef("tf", _TF, 3),
                   _R1, _R2), _ext_l),
        ShapeKind("ext_t", "Tažený T", ext,
                  (DimDef("h", _H, 30), DimDef("b", _B, 40), DimDef("tw", _TW, 3), DimDef("tf", _TF, 3), _R1,
                   _R2, DimDef("r3", "zaoblení stojiny", None, "prázdné = polovina tloušťky")), _ext_t),
        ShapeKind("ext_u", "Tažený U", ext,
                  (DimDef("h", _H, 40), DimDef("b", _B, 20), DimDef("tw", _TW, 3), DimDef("tf", _TF, 3),
                   _R1, _R2), _ext_u),
        ShapeKind("ext_z", "Tažený Z", ext,
                  (DimDef("h", _H, 40), DimDef("b_top", "šířka nahoře", 20), DimDef("b_bot", "šířka dole", 20),
                   DimDef("tw", _TW, 3), DimDef("tf", _TF, 3), _R1, _R2), _ext_z),
        ShapeKind("ext_i", "Tažený I", ext,
                  (DimDef("h", _H, 50), DimDef("b_top", "šířka nahoře", 40), DimDef("b_bot", "šířka dole", 40),
                   DimDef("tw", _TW, 3), DimDef("tf_top", "tloušťka horní pásnice", 3),
                   DimDef("tf_bot", "tloušťka dolní pásnice", 3), _R1, _R2), _ext_i),
    ]


SHAPES: dict[str, ShapeKind] = {k.key: k for k in _kinds()}


def build_shape(kind: str, dims: Mapping[str, float]) -> BuiltShape:
    if kind not in SHAPES:
        raise ShapeError(tr("Neznámý tvar „{kind}“.", kind=kind))
    values: dict[str, float] = {}
    for d in SHAPES[kind].dims:
        if d.key not in dims:
            _need(d.default is None, d.key, tr("Chybí rozměr {dim}.", dim=d.key))
            continue
        value = float(dims[d.key])
        if d.key.startswith("r"):
            _need(value >= 0, d.key, tr("Rádius {dim} nesmí být záporný.", dim=d.key))
        else:
            _need(value > 0, d.key, tr("Rozměr {dim} musí být větší než nula.", dim=d.key))
        values[d.key] = value
    return SHAPES[kind].build(values)
