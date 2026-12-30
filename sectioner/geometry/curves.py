"""Úsečky, oblouky, obrysy a jejich polohování.

Bod je dvojice (y, z) v mm. Obrys drží materiál po levé straně: vnější smyčka jde proti
směru hodin, díry po směru. Směr ven je tedy vždy vpravo od směru obrysu.
"""
from __future__ import annotations

import math
from bisect import bisect_right
from collections.abc import Callable
from dataclasses import dataclass, replace
from functools import cached_property
from itertools import accumulate

import numpy as np
from scipy.special import ellipeinc

from .bezier import Bezier

MERGE = 1e-5       # bližší body lomené čáry splynou, takže nepřesné napojení nevytvoří smyčku

Pt = tuple[float, float]
Tol = Callable[[float], float]


@dataclass(frozen=True)
class Transform:
    """Zrcadlení (y → −y), pak natočení o ``angle`` [rad], pak posun."""
    angle: float = 0.0
    dy: float = 0.0
    dz: float = 0.0
    mirror: bool = False

    def direction(self, v: Pt) -> Pt:
        y = -v[0] if self.mirror else v[0]
        c, s = math.cos(self.angle), math.sin(self.angle)
        return (c * y - s * v[1], s * y + c * v[1])

    def apply(self, p: Pt) -> Pt:
        y, z = self.direction(p)
        return (y + self.dy, z + self.dz)

    def then(self, other: Transform) -> Transform:
        dy, dz = other.apply((self.dy, self.dz))
        angle = other.angle + (-self.angle if other.mirror else self.angle)
        return Transform(angle, dy, dz, self.mirror != other.mirror)

    def inverse(self) -> Transform:
        back = Transform(self.angle if self.mirror else -self.angle, mirror=self.mirror)
        dy, dz = back.direction((-self.dy, -self.dz))
        return Transform(back.angle, dy, dz, self.mirror)

    def about(self, p: Pt) -> Transform:
        """Totéž natočení a zrcadlení, ale kolem bodu ``p``, který zůstane na místě."""
        y, z = self.direction(p)
        return Transform(self.angle, p[0] - y, p[1] - z, self.mirror)


@dataclass(frozen=True)
class Line:
    """Úsečka. ``heading`` drží směr hrany, která se zkrátila na nulu (třeba konec zaobleného ramene)."""
    p: Pt
    q: Pt
    heading: Pt | None = None

    @property
    def tangent(self) -> Pt:
        n = self.length
        if n < 1e-12:
            return self.heading or (1.0, 0.0)
        return ((self.q[0] - self.p[0]) / n, (self.q[1] - self.p[1]) / n)

    @property
    def length(self) -> float:
        return math.dist(self.p, self.q)

    @property
    def mid(self) -> Pt:
        return ((self.p[0] + self.q[0]) / 2, (self.p[1] + self.q[1]) / 2)

    def flatten(self, tol: float) -> list[Pt]:
        return [self.p, self.q]

    def transformed(self, tf: Transform) -> Line:
        return Line(tf.apply(self.p), tf.apply(self.q), self.heading and tf.direction(self.heading))

    def reversed(self) -> Line:
        return Line(self.q, self.p, self.heading and (-self.heading[0], -self.heading[1]))

    def support(self, d: Pt) -> float:
        return max(self.p[0] * d[0] + self.p[1] * d[1], self.q[0] * d[0] + self.q[1] * d[1])


@dataclass(frozen=True)
class Arc:
    """Oblouk; ``start`` a ``sweep`` v radiánech, kladný ``sweep`` proti směru hodin."""
    center: Pt
    radius: float
    start: float
    sweep: float

    def at(self, angle: float) -> Pt:
        c, r = self.center, self.radius
        return (c[0] + r * math.cos(angle), c[1] + r * math.sin(angle))

    @property
    def p(self) -> Pt:
        return self.at(self.start)

    @property
    def q(self) -> Pt:
        return self.at(self.start + self.sweep)

    @property
    def middle(self) -> float:
        """Úhel v polovině délky."""
        return self.start + self.sweep / 2

    @property
    def mid(self) -> Pt:
        return self.at(self.middle)

    @property
    def length(self) -> float:
        return self.radius * abs(self.sweep)

    def flatten(self, tol: float) -> list[Pt]:
        if self.radius <= 0:
            return [self.center]
        ratio = min(max(tol / self.radius, 1e-9), 1.0)
        step = min(2 * math.acos(1 - ratio), math.pi / 4)
        n = max(1, math.ceil(abs(self.sweep) / step))
        return [self.at(self.start + self.sweep * i / n) for i in range(n + 1)]

    def transformed(self, tf: Transform) -> Arc:
        center = tf.apply(self.center)
        if tf.mirror:
            return Arc(center, self.radius, math.pi - self.start + tf.angle, -self.sweep)
        return Arc(center, self.radius, self.start + tf.angle, self.sweep)

    def reversed(self) -> Arc:
        return Arc(self.center, self.radius, self.start + self.sweep, -self.sweep)

    def contains_angle(self, angle: float) -> bool:
        delta = (angle - self.start) % (2 * math.pi)
        if self.sweep >= 0:
            return delta <= self.sweep + 1e-12
        return delta == 0 or delta - 2 * math.pi >= self.sweep - 1e-12

    def support(self, d: Pt) -> float:
        ends = max(self.p[0] * d[0] + self.p[1] * d[1], self.q[0] * d[0] + self.q[1] * d[1])
        if self.contains_angle(math.atan2(d[1], d[0])):
            return max(ends, self.center[0] * d[0] + self.center[1] * d[1] + self.radius * math.hypot(*d))
        return ends


    def tangent_at(self, angle: float) -> Pt:
        """Směr proti směru hodin."""
        return (-math.sin(angle), math.cos(angle))

    def distance(self, start: float, end: float) -> float:
        """Délka po křivce mezi dvěma úhly, proti směru hodin kladná."""
        return (end - start) * self.radius

    def advance(self, start: float, distance: float) -> float:
        return start + distance / self.radius

    def foot(self, pt: Pt, base: float, near: float | None) -> float:
        """Úhel paty kolmice z bodu, počítaný od ``base``; bez ``near`` té nejbližší."""
        vy, vz = pt[0] - self.center[0], pt[1] - self.center[1]
        if math.hypot(vy, vz) < 1e-12:
            return self.start + self.sweep / 2
        delta = math.remainder(math.atan2(vz, vy) - base, 2 * math.pi)
        if near is not None:
            delta = near - base + math.remainder(delta - (near - base), math.pi)
        return base + delta

    @property
    def bulge(self) -> float:
        """Plocha mezi obloukem a jeho tětivou."""
        return self.radius ** 2 * (self.sweep - math.sin(self.sweep)) / 2


@dataclass(frozen=True)
class Ellipse:
    """Oblouk elipsy, nebo křivka vedená rovnoběžně s ním ve vzdálenosti ``offset`` ven.

    ``start`` a ``sweep`` jsou parametry ``θ`` v bodě ``(a·cos θ, b·sin θ)``, ne skutečné úhly.
    """
    center: Pt
    a: float
    b: float
    rotation: float
    start: float
    sweep: float
    offset: float = 0.0

    @property
    def radius(self) -> float:
        """Velikost křivky pro volbu odchylky při dělení."""
        return max(self.a, self.b) + abs(self.offset)

    @property
    def tightest(self) -> float:
        """Nejmenší poloměr křivosti základní elipsy."""
        return min(self.a, self.b) ** 2 / max(self.a, self.b)

    def _world(self, y, z):
        c, s = math.cos(self.rotation), math.sin(self.rotation)
        return c * y - s * z, s * y + c * z

    def points_at(self, angle):
        """Body pro pole úhlů, jako dvojice polí."""
        c, s = np.cos(angle), np.sin(angle)
        w = np.hypot(self.b * c, self.a * s)
        y, z = self._world(self.a * c + self.offset * self.b * c / w, self.b * s + self.offset * self.a * s / w)
        return y + self.center[0], z + self.center[1]

    def slopes_at(self, angle):
        """Derivace bodu podle úhlu."""
        c, s = np.cos(angle), np.sin(angle)
        w = np.hypot(self.b * c, self.a * s)
        k = 1 + self.offset * self.a * self.b / w ** 3
        return self._world(-self.a * s * k, self.b * c * k)

    def at(self, angle: float) -> Pt:
        y, z = self.points_at(angle)
        return float(y), float(z)

    def tangent_at(self, angle: float) -> Pt:
        y, z = self._world(-self.a * math.sin(angle), self.b * math.cos(angle))
        n = math.hypot(y, z)
        return y / n, z / n

    @property
    def p(self) -> Pt:
        return self.at(self.start)

    @property
    def q(self) -> Pt:
        return self.at(self.start + self.sweep)

    @property
    def middle(self) -> float:
        return self.advance(self.start, self.distance(self.start, self.start + self.sweep) / 2)

    @property
    def mid(self) -> Pt:
        return self.at(self.middle)

    def distance(self, start: float, end: float) -> float:
        def upto(t: float) -> float:
            turns = math.floor((t + math.pi) / (2 * math.pi))
            normal = math.atan2(self.a * math.sin(t), self.b * math.cos(t))
            if normal - (t - 2 * math.pi * turns) > math.pi:       # t = −π padne na druhý konec
                normal -= 2 * math.pi
            return self.b * float(ellipeinc(t, 1 - (self.a / self.b) ** 2)) \
                + self.offset * (normal + 2 * math.pi * turns)
        return upto(end) - upto(start)

    def advance(self, start: float, distance: float) -> float:
        angle = start + distance / self.distance(0, 2 * math.pi) * 2 * math.pi
        for _ in range(60):
            step = (distance - self.distance(start, angle)) / math.hypot(*self.slopes_at(angle))
            angle += max(-0.5, min(0.5, float(step)))
            if abs(step) < 1e-14:
                break
        return angle

    @property
    def length(self) -> float:
        return abs(self.distance(self.start, self.start + self.sweep))

    def flatten(self, tol: float) -> list[Pt]:
        ratio = min(max(tol / self.radius, 1e-9), 1.0)
        n = max(1, math.ceil(abs(self.sweep) / min(2 * math.acos(1 - ratio), math.pi / 4)))
        for _ in range(12):
            y, z = self.points_at(self.start + self.sweep * np.arange(2 * n + 1) / (2 * n))
            error = np.hypot(y[1::2] - (y[:-2:2] + y[2::2]) / 2, z[1::2] - (z[:-2:2] + z[2::2]) / 2)
            if not self.offset or error.max() <= tol * 1.01:
                break
            n *= 2
        return list(zip(y[::2].tolist(), z[::2].tolist(), strict=True))

    def transformed(self, tf: Transform) -> Ellipse:
        center = tf.apply(self.center)
        if tf.mirror:
            return replace(self, center=center, rotation=tf.angle - self.rotation, start=math.pi - self.start,
                           sweep=-self.sweep)
        return replace(self, center=center, rotation=self.rotation + tf.angle)

    def reversed(self) -> Ellipse:
        return replace(self, start=self.start + self.sweep, sweep=-self.sweep)

    def support(self, d: Pt) -> float:
        c, s = math.cos(self.rotation), math.sin(self.rotation)
        y, z = c * d[0] + s * d[1], c * d[1] - s * d[0]
        ends = max(self.p[0] * d[0] + self.p[1] * d[1], self.q[0] * d[0] + self.q[1] * d[1])
        if Arc((0, 0), 1, self.start, self.sweep).contains_angle(math.atan2(self.b * z, self.a * y)):
            return max(ends, self.center[0] * d[0] + self.center[1] * d[1] + math.hypot(self.a * y, self.b * z)
                       + self.offset * math.hypot(*d))
        return ends

    def foot(self, pt: Pt, base: float, near: float | None) -> float:
        c, s = math.cos(self.rotation), math.sin(self.rotation)
        vy, vz = pt[0] - self.center[0], pt[1] - self.center[1]
        y, z = c * vy + s * vz, c * vz - s * vy
        a, b = self.a, self.b

        def slope(t):
            """Průmět spojnice bodu s křivkou do tečny; nulový v patě kolmice."""
            return -(y - a * np.cos(t)) * a * np.sin(t) + (z - b * np.sin(t)) * b * np.cos(t)
        middle = base if near is None else near
        grid = middle + np.linspace(-math.pi, math.pi, 181)
        values = slope(grid)
        found = []
        for i in np.nonzero(values[:-1] * values[1:] <= 0)[0]:
            low, high, sign = grid[i], grid[i + 1], values[i] > 0
            if values[i] == values[i + 1]:
                continue
            for _ in range(60):
                half = (low + high) / 2
                low, high = (half, high) if (slope(half) > 0) == sign else (low, half)
            found.append(float(low + high) / 2)
        if not found:
            return self.start + self.sweep / 2
        if near is not None:
            return min(found, key=lambda t: abs(t - near))
        return min(found, key=lambda t: math.hypot(y - a * math.cos(t), z - b * math.sin(t)))

    def pieces(self, nodes: np.ndarray, weights: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Integrační body a váhy; protáhlejší elipsa se dělí jemněji."""
        slim = max(self.a, self.b) / min(self.a, self.b)
        n = max(1, math.ceil(abs(self.sweep) / (math.pi / 4) * min(slim, 50.0)))
        half = self.sweep / n / 2
        t = self.start + half * (2 * np.arange(n)[:, None] + 1 + nodes)
        return t.ravel(), np.tile(weights * half, n)

    @property
    def bulge(self) -> float:
        t, w = self.pieces(*np.polynomial.legendre.leggauss(12))
        (y, z), (dy, dz), p = self.points_at(t), self.slopes_at(t), self.p
        return float(w @ ((y - p[0]) * dz - (z - p[1]) * dy)) / 2     # tětiva z bodu p nepřispívá


Curved = Arc | Ellipse | Bezier
Segment = Line | Arc | Ellipse | Bezier


@dataclass(frozen=True)
class Frame:
    """Místní osy v bodě hrany: ``along`` podél, ``out`` ven z materiálu."""
    origin: Pt
    along: Pt
    out: Pt

    @property
    def angle(self) -> float:
        return math.atan2(self.along[1], self.along[0])

    def point(self, d2: float) -> Pt:
        return (self.origin[0] + self.out[0] * d2, self.origin[1] + self.out[1] * d2)


class Track:
    """Dráha, podél které jde měřit: jedna hrana, nebo celý sled hran."""
    mirrored: bool
    closed: bool
    length: float

    def _from_a(self, datum: str, d1: float) -> float:
        """Vzdálenost od konce ``a``."""
        return {"a": 0.0, "mid": self.length / 2, "b": self.length}[datum] + (-d1 if self.mirrored else d1)

    def run(self, datum: str, d1: float) -> tuple[int, float]:
        """Kterým směrem ``d1`` vede od místa ``d1`` dál po dráze a kolik jí tam zbývá."""
        side = -1 if self.mirrored else 1
        sign = {"a": side, "mid": 1, "b": -side}[datum]
        s = self._from_a(datum, d1)
        return sign, (self.length - s if sign == side else s)

    def flatten(self, tol: float) -> list[Pt]:
        raise NotImplementedError


@dataclass(frozen=True)
class Edge(Track):
    """Pojmenovaná hrana dílu.

    Konec ``a`` je konec úseku obrysu a ``b`` jeho začátek, takže u nezrcadleného dílu vede
    ``along`` od ``a`` k ``b``. Jména konců patří materiálu a zrcadlením se nemění.
    Úsečka platí pro polohování jako celá přímka, oblouk jako celá kružnice nebo elipsa, spline
    pokračuje za konci rovně.
    """
    seg: Segment
    mirrored: bool = False

    @property
    def closed(self) -> bool:                    # type: ignore[override]
        return isinstance(self.seg, Arc | Ellipse) and abs(self.seg.sweep) > 2 * math.pi - 1e-9

    def flatten(self, tol: float) -> list[Pt]:
        return self.seg.flatten(tol)

    @property
    def a(self) -> Pt:
        return self.seg.q

    @property
    def b(self) -> Pt:
        return self.seg.p

    @property
    def mid(self) -> Pt:
        return self.seg.mid

    @property
    def length(self) -> float:                   # type: ignore[override]
        return self.seg.length

    def transformed(self, tf: Transform) -> Edge:
        return Edge(self.seg.transformed(tf), self.mirrored != tf.mirror)

    def datum(self, name: str) -> Pt:
        return {"a": self.a, "mid": self.mid, "b": self.b}[name]

    def _datum_angle(self, name: str) -> float:
        s = self.seg
        if s.radius <= 0:
            return s.start + s.sweep / 2
        return {"a": s.start + s.sweep, "mid": s.middle, "b": s.start}[name]

    def _axes(self, tangent: Pt) -> tuple[Pt, Pt]:
        out = (tangent[1], -tangent[0])
        if self.mirrored:
            out = (-out[0], -out[1])
        return (out[1], -out[0]), out

    def _arc_axes(self, angle: float) -> tuple[Pt, Pt, float]:
        """Osy v bodě křivky a smysl osy ``along`` vůči růstu jejího parametru."""
        turn = 1.0 if self.seg.sweep >= 0 else -1.0
        ty, tz = self.seg.tangent_at(angle)
        along, out = self._axes((ty * turn, tz * turn))
        return along, out, (turn if self.mirrored else -turn)

    def frame(self, datum: str, d1: float) -> Frame:
        s = self.seg
        if isinstance(s, Line):
            along, out = self._axes(s.tangent)
            o = self.datum(datum)
            return Frame((o[0] + along[0] * d1, o[1] + along[1] * d1), along, out)
        angle = self._datum_angle(datum)
        along, out, turn = self._arc_axes(angle)
        if s.radius <= 0:
            return Frame((s.center[0] + along[0] * d1, s.center[1] + along[1] * d1), along, out)
        angle = s.advance(angle, turn * d1)
        along, out, _ = self._arc_axes(angle)
        return Frame(s.at(angle), along, out)

    def project(self, pt: Pt, datum: str, near: float | None = None) -> tuple[float, float]:
        """Vzdálenosti (podél, ven), které od hrany vedou k bodu ``pt``.

        Ke kružnici vedou kolmice dvě; ``near`` vybere tu, jejíž vzdálenost podél je mu blíž.
        """
        s = self.seg
        if isinstance(s, Curved) and s.radius > 0:
            base = self._datum_angle(datum)
            _, _, turn = self._arc_axes(base)
            angle = s.foot(pt, base, None if near is None else s.advance(base, turn * near))
            _, out, _ = self._arc_axes(angle)
            foot = s.at(angle)
            return turn * s.distance(base, angle), (pt[0] - foot[0]) * out[0] + (pt[1] - foot[1]) * out[1]
        f = self.frame(datum, 0.0)
        vy, vz = pt[0] - f.origin[0], pt[1] - f.origin[1]
        return vy * f.along[0] + vz * f.along[1], vy * f.out[0] + vz * f.out[1]


@dataclass(frozen=True)
class Chain(Track):
    """Navazující hrany jako jedna dráha, seřazené od konce ``a`` k ``b``."""
    edges: tuple[Edge, ...]
    closed: bool = False

    @property
    def mirrored(self) -> bool:                  # type: ignore[override]
        return self.edges[0].mirrored

    @cached_property
    def _starts(self) -> list[float]:
        return list(accumulate((e.length for e in self.edges), initial=0.0))

    @property
    def length(self) -> float:                   # type: ignore[override]
        return self._starts[-1]

    def transformed(self, tf: Transform) -> Chain:
        return Chain(tuple(e.transformed(tf) for e in self.edges), self.closed)

    def flatten(self, tol: float) -> list[Pt]:
        return [p for e in self.edges for p in e.flatten(tol)[::-1]]

    def frame(self, datum: str, d1: float) -> Frame:
        s = self._from_a(datum, d1)
        if self.closed:
            s %= self.length
        i = min(max(bisect_right(self._starts, s) - 1, 0), len(self.edges) - 1)
        rest = s - self._starts[i]
        return self.edges[i].frame("a", -rest if self.mirrored else rest)

    def project(self, pt: Pt, datum: str, near: float | None = None) -> tuple[float, float]:
        """Jako u hrany. Z klínu vně ostrého rohu kolmice nevede, tam platí samotný roh."""
        side, last = (-1 if self.mirrored else 1), len(self.edges) - 1
        base = self._from_a(datum, 0.0)
        inside, beyond = [], []
        for i, e in enumerate(self.edges):
            d1, d2 = e.project(pt, "a")
            s = d1 * side
            found = ((self._starts[i] + s - base) * side, d2)
            if -1e-9 <= s <= e.length + 1e-9:
                inside.append(found)
            elif not self.closed and (i == 0 and s < 0 or i == last and s > e.length):
                beyond.append(found)
        if self.closed and near is not None:
            inside = [(near + math.remainder(d1 - near, self.length), d2) for d1, d2 in inside]
        for options in (inside, beyond):
            if options:
                return min(options, key=lambda f: abs(f[1]) if near is None else abs(f[0] - near))
        i = min(range(len(self.edges)), key=lambda k: math.dist(self.edges[k].a, pt))
        f = self.edges[i].frame("a", 0.0)
        out = (pt[0] - f.origin[0]) * f.out[0] + (pt[1] - f.origin[1]) * f.out[1]
        return (self._starts[i] - base) * side, math.copysign(math.dist(f.origin, pt), out)


@dataclass(frozen=True)
class Path:
    """Sled na sebe navazujících úseků, otevřený nebo uzavřený."""
    segments: tuple[Segment, ...]
    closed: bool = False

    def reversed(self) -> Path:
        return type(self)(tuple(s.reversed() for s in self.segments[::-1]), self.closed)

    def transformed(self, tf: Transform) -> Path:
        return type(self)(tuple(s.transformed(tf) for s in self.segments), self.closed)

    @property
    def length(self) -> float:
        return sum(s.length for s in self.segments)

    def support(self, d: Pt) -> float:
        return max(s.support(d) for s in self.segments)

    def flatten(self, tol: Tol) -> list[Pt]:
        """Body lomené čáry; u uzavřené cesty se první bod na konci neopakuje."""
        out: list[Pt] = []
        for s in self.segments:
            for pt in s.flatten(tol(s.radius) if isinstance(s, Curved) else 0.0):
                if not out or math.dist(out[-1], pt) > MERGE:
                    out.append(pt)
        if self.closed and len(out) > 1 and math.dist(out[0], out[-1]) <= MERGE:
            out.pop()
        return out


@dataclass(frozen=True)
class Contour(Path):
    """Uzavřená smyčka."""
    closed: bool = True

    @property
    def signed_area(self) -> float:
        total = 0.0
        for s in self.segments:
            total += (s.p[0] * s.q[1] - s.q[0] * s.p[1]) / 2
            if isinstance(s, Curved):
                total += s.bulge
        return total


@dataclass(frozen=True)
class Region:
    """Plocha s jedním vnějším obrysem a libovolným počtem děr."""
    outer: Contour
    holes: tuple[Contour, ...] = ()

    def __post_init__(self) -> None:
        if self.outer.signed_area < 0:
            object.__setattr__(self, "outer", self.outer.reversed())
        object.__setattr__(self, "holes", tuple(
            h.reversed() if h.signed_area > 0 else h for h in self.holes))

    def transformed(self, tf: Transform) -> Region:
        return Region(self.outer.transformed(tf), tuple(h.transformed(tf) for h in self.holes))

    @property
    def contours(self) -> tuple[Contour, ...]:
        return (self.outer, *self.holes)

    @property
    def perimeter(self) -> float:
        return sum(c.length for c in self.contours)
