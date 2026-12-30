"""Úsečky, oblouky, obrysy a jejich polohování.

Bod je dvojice (y, z) v mm. Obrys drží materiál po levé straně: vnější smyčka jde proti
směru hodin, díry po směru. Směr ven je tedy vždy vpravo od směru obrysu.
"""
from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass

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
    def mid(self) -> Pt:
        return self.at(self.start + self.sweep / 2)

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


Segment = Line | Arc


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


@dataclass(frozen=True)
class Edge:
    """Pojmenovaná hrana dílu.

    Konec ``a`` je konec úseku obrysu a ``b`` jeho začátek, takže u nezrcadleného dílu vede
    ``along`` od ``a`` k ``b``. Jména konců patří materiálu a zrcadlením se nemění.
    Úsečka platí pro polohování jako celá přímka, oblouk jako celá kružnice.
    """
    seg: Segment
    mirrored: bool = False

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
    def length(self) -> float:
        return self.seg.length

    def transformed(self, tf: Transform) -> Edge:
        return Edge(self.seg.transformed(tf), self.mirrored != tf.mirror)

    def datum(self, name: str) -> Pt:
        return {"a": self.a, "mid": self.mid, "b": self.b}[name]

    def _datum_angle(self, name: str) -> float:
        s = self.seg
        if s.radius <= 0:
            return s.start + s.sweep / 2
        return {"a": s.start + s.sweep, "mid": s.start + s.sweep / 2, "b": s.start}[name]

    def _axes(self, tangent: Pt) -> tuple[Pt, Pt]:
        out = (tangent[1], -tangent[0])
        if self.mirrored:
            out = (-out[0], -out[1])
        return (out[1], -out[0]), out

    def _arc_axes(self, angle: float) -> tuple[Pt, Pt, float]:
        """Osy v bodě kružnice a smysl osy ``along`` vůči směru proti hodinám."""
        turn = 1.0 if self.seg.sweep >= 0 else -1.0
        along, out = self._axes((-math.sin(angle) * turn, math.cos(angle) * turn))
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
        angle += turn * d1 / s.radius
        along, out, _ = self._arc_axes(angle)
        return Frame(s.at(angle), along, out)

    def project(self, pt: Pt, datum: str, near: float | None = None) -> tuple[float, float]:
        """Vzdálenosti (podél, ven), které od hrany vedou k bodu ``pt``.

        Ke kružnici vedou kolmice dvě; ``near`` vybere tu, jejíž vzdálenost podél je mu blíž.
        """
        s = self.seg
        if isinstance(s, Arc) and s.radius > 0:
            vy, vz = pt[0] - s.center[0], pt[1] - s.center[1]
            base = self._datum_angle(datum)
            if math.hypot(vy, vz) < 1e-12:
                angle = s.start + s.sweep / 2
                delta = angle - base
            else:
                angle = math.atan2(vz, vy)
                delta = math.remainder(angle - base, 2 * math.pi)
                if near is not None:
                    _, _, turn = self._arc_axes(base)
                    hint = turn * near / s.radius
                    delta = hint + math.remainder(delta - hint, math.pi)
            _, out, turn = self._arc_axes(base + delta)
            foot = s.at(base + delta)
            return turn * delta * s.radius, (pt[0] - foot[0]) * out[0] + (pt[1] - foot[1]) * out[1]
        f = self.frame(datum, 0.0)
        vy, vz = pt[0] - f.origin[0], pt[1] - f.origin[1]
        return vy * f.along[0] + vz * f.along[1], vy * f.out[0] + vz * f.out[1]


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
            for pt in s.flatten(tol(s.radius) if isinstance(s, Arc) else 0.0):
                if not out or math.dist(out[-1], pt) > 1e-9:
                    out.append(pt)
        if self.closed and len(out) > 1 and math.dist(out[0], out[-1]) <= 1e-9:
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
            if isinstance(s, Arc):
                total += s.radius ** 2 * (s.sweep - math.sin(s.sweep)) / 2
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
