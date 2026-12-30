"""Plocha, momenty a moduly průřezu."""
from __future__ import annotations

import math
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

import numpy as np
import shapely
from shapely.geometry.base import BaseGeometry

from ..geometry.curves import Arc, Bezier, Contour, Ellipse, Region, Transform

if TYPE_CHECKING:
    from ..model.resolve import Resolved

_GAUSS_LINE = np.polynomial.legendre.leggauss(3)
_GAUSS_ARC = np.polynomial.legendre.leggauss(12)


@dataclass(frozen=True)
class Moments:
    """Plocha, těžiště a momenty setrvačnosti k osám těžištěm.

    ``Iyy = ∫z² dA``, ``Izz = ∫y² dA``, ``Iyz = ∫yz dA``. Vztah k vlastnímu těžišti drží přesnost
    i u průřezu daleko od počátku.
    """
    A: float = 0.0
    y: float = 0.0
    z: float = 0.0
    Iyy: float = 0.0
    Izz: float = 0.0
    Iyz: float = 0.0

    @classmethod
    def from_origin(cls, A: float, Sy: float, Sz: float, Iyy: float, Izz: float, Iyz: float) -> Moments:
        """Z hodnot k počátku; ``Sy = ∫z dA``, ``Sz = ∫y dA``."""
        if A == 0:
            return cls()
        y, z = Sz / A, Sy / A
        return cls(A, y, z, Iyy - Sy * z, Izz - Sz * y, Iyz - Sy * y)

    def __add__(self, o: Moments) -> Moments:
        if self.A == 0:
            return o
        A = self.A + o.A
        if o.A == 0 or A == 0:
            return self if A else Moments()
        share = o.A / A
        dy, dz = o.y - self.y, o.z - self.z
        w = self.A * share
        return Moments(A, self.y + share * dy, self.z + share * dz, self.Iyy + o.Iyy + w * dz * dz,
                       self.Izz + o.Izz + w * dy * dy, self.Iyz + o.Iyz + w * dy * dz)

    def about(self, y: float, z: float) -> tuple[float, float, float]:
        """Momenty (Iyy, Izz, Iyz) k rovnoběžným osám v bodě (y, z)."""
        dy, dz = self.y - y, self.z - z
        return self.Iyy + self.A * dz * dz, self.Izz + self.A * dy * dy, self.Iyz + self.A * dy * dz

    def shifted(self, dy: float, dz: float) -> Moments:
        """Momenty téhož tvaru posunutého o (dy, dz)."""
        return replace(self, y=self.y + dy, z=self.z + dz)

    def transformed(self, tf: Transform) -> Moments:
        m = -1.0 if tf.mirror else 1.0
        c, s = math.cos(tf.angle), math.sin(tf.angle)
        Iyz = m * self.Iyz
        return Moments(
            self.A, *tf.apply((self.y, self.z)),
            c * c * self.Iyy + s * s * self.Izz + 2 * s * c * Iyz,
            s * s * self.Iyy + c * c * self.Izz - 2 * s * c * Iyz,
            s * c * (self.Izz - self.Iyy) + (c * c - s * s) * Iyz)

    @property
    def centroid(self) -> tuple[float, float]:
        return (self.y, self.z)


def _contour_moments(contour: Contour) -> Moments:
    """Greenova věta ``∫f dA = ∮G dz`` na skutečných křivkách, ne na lomené čáře."""
    y0, z0 = contour.segments[0].p
    ys, zs, dz = [], [], []
    for s in contour.segments:
        if isinstance(s, Arc):
            if s.radius <= 0:
                continue
            n = max(1, math.ceil(abs(s.sweep) / (math.pi / 2)))
            nodes, weights = _GAUSS_ARC
            half = s.sweep / n / 2
            for i in range(n):
                t = s.start + half * (2 * i + 1 + nodes)
                ys.append(s.center[0] - y0 + s.radius * np.cos(t))
                zs.append(s.center[1] - z0 + s.radius * np.sin(t))
                dz.append(weights * half * s.radius * np.cos(t))
        elif isinstance(s, Ellipse | Bezier):
            t, weights = s.pieces(*_GAUSS_ARC)
            y, z = s.points_at(t)
            ys.append(y - y0)
            zs.append(z - z0)
            dz.append(weights * s.slopes_at(t)[1])
        else:
            nodes, weights = _GAUSS_LINE
            u = (nodes + 1) / 2
            ys.append(s.p[0] - y0 + (s.q[0] - s.p[0]) * u)
            zs.append(s.p[1] - z0 + (s.q[1] - s.p[1]) * u)
            dz.append(weights / 2 * (s.q[1] - s.p[1]))
    y, z, w = np.concatenate(ys), np.concatenate(zs), np.concatenate(dz)
    values = (w @ y, w @ (y * z), w @ (y * y) / 2, w @ (y * z * z), w @ y ** 3 / 3, w @ (y * y * z) / 2)
    return Moments.from_origin(*map(float, values)).shifted(y0, z0)


def region_moments(region: Region) -> Moments:
    total = Moments()
    for contour in region.contours:
        total = total + _contour_moments(contour)
    return total


# ── charakteristiky celého průřezu ──────────────────────────────────────────

@dataclass(frozen=True)
class SectionProperties:
    """Veličiny k těžišti. Osa 1 má větší moment a svírá s osou y úhel ``alpha`` [°]."""
    A: float
    cy: float
    cz: float
    perimeter: float | None
    Iy: float
    Iz: float
    Iyz: float
    Ip: float
    I1: float
    I2: float
    alpha: float | None      # None = všechny osy jsou hlavní
    iy: float
    iz: float
    i1: float
    i2: float
    z_top: float
    z_bot: float
    y_left: float
    y_right: float
    e1_pos: float            # krajní vlákna od osy 1 (kladná a záporná strana)
    e1_neg: float
    e2_pos: float
    e2_neg: float
    Wy_top: float
    Wy_bot: float
    Wz_left: float
    Wz_right: float
    W1_pos: float
    W1_neg: float
    W2_pos: float
    W2_neg: float
    Sy_max: float
    Sz_max: float
    Wpl_y: float | None
    Wpl_z: float | None


def _rings(geom: BaseGeometry) -> list[np.ndarray]:
    """Smyčky mnohoúhelníku orientované tak, aby díry odečítaly."""
    polygons = [shapely.geometry.polygon.orient(p) for p in getattr(geom, "geoms", [geom])]
    return [np.asarray(ring.coords) for p in polygons for ring in (p.exterior, *p.interiors)]


def polygon_moments(geom: BaseGeometry) -> Moments:
    """Momenty mnohoúhelníku k počátku, přesně pro rovné hrany."""
    total = Moments()
    for ring in _rings(geom):
        y0, z0 = ring[0]
        y, z = ring[:, 0] - y0, ring[:, 1] - z0
        a, b, c, d = y[:-1], z[:-1], y[1:], z[1:]
        w = a * d - c * b
        total = total + Moments.from_origin(
            float(w.sum() / 2), float((w * (b + d)).sum() / 6), float((w * (a + c)).sum() / 6),
            float((w * (b * b + b * d + d * d)).sum() / 12), float((w * (a * a + a * c + c * c)).sum() / 12),
            float((w * (a * d + 2 * a * b + 2 * c * d + c * b)).sum() / 24)).shifted(float(y0), float(z0))
    return total


class _Slicer:
    """Plocha a statický moment části průřezu nad vodorovnou přímkou.

    Podle Greenovy věty ``∫f dA = ∮(∫f dy) dz``. Hrana podél řezu má ``dz = 0``, stačí tedy
    sečíst původní hrany oříznuté přímkou.
    """

    def __init__(self, rings: list[np.ndarray]):
        self.y1 = np.concatenate([r[:-1, 0] for r in rings])
        self.z1 = np.concatenate([r[:-1, 1] for r in rings])
        self.y2 = np.concatenate([r[1:, 0] for r in rings])
        self.z2 = np.concatenate([r[1:, 1] for r in rings])
        self.bottom, self.top = float(self.z1.min()), float(self.z1.max())

    def above(self, level: float) -> tuple[float, float]:
        """Plocha nad úrovní a její statický moment k této úrovni."""
        z1, z2 = self.z1 - level, self.z2 - level
        a, b = np.maximum(z1, 0.0), np.maximum(z2, 0.0)
        dz = z2 - z1
        slope = np.divide(self.y2 - self.y1, dz, out=np.zeros_like(dz), where=dz != 0)
        ya, yb = self.y1 + slope * (a - z1), self.y1 + slope * (b - z1)
        h = b - a
        return float((h * (ya + yb)).sum() / 2), float((h * (ya * (2 * a + b) + yb * (a + 2 * b))).sum() / 6)

    def width(self, level: float) -> float:
        up = (self.z1 <= level) & (self.z2 > level)
        down = (self.z2 <= level) & (self.z1 > level)
        cross = up | down
        y1, z1, y2, z2 = self.y1[cross], self.z1[cross], self.y2[cross], self.z2[cross]
        y = y1 + (y2 - y1) * (level - z1) / (z2 - z1)
        return float(np.where(up[cross], y, -y).sum())

    def plastic_modulus(self) -> float:
        """Osu, která půlí plochu, hledá Newton pojištěný půlením intervalu."""
        total, first = self.above(self.bottom)
        low, high = self.bottom, self.top
        level = self.bottom + first / total
        for _ in range(60):
            excess = self.above(level)[0] - total / 2
            if abs(excess) <= 1e-9 * total:
                break
            low, high = (level, high) if excess > 0 else (low, level)
            width = self.width(level)
            step = level + excess / width if width > 0 else low
            level = step if low < step < high else (low + high) / 2
        return 2 * self.above(level)[1] - (first - total * (level - self.bottom))


def _safe(value: float, distance: float) -> float:
    return value / abs(distance) if abs(distance) > 1e-12 else 0.0


def _without_noise(value: float, scale: float) -> float:
    """Nula tam, kde po odečtení velkých čísel zbylo jen zaokrouhlení."""
    return 0.0 if abs(value) <= 1e-12 * scale else value


def section_properties(resolved: Resolved, full: bool = True) -> SectionProperties | None:
    """Veličiny průřezu, nebo None, když je prázdný nebo má zadání chybu.

    Bez ``full`` se vynechá obvod a plastické moduly, aby tažení zůstalo plynulé.
    """
    asm = resolved.assembly
    if resolved.errors or not asm.top:
        return None
    # Samostatné díly se integrují z křivek, operace a překryvy z mnohoúhelníku.
    total, solids = Moments(), []
    for names in asm.clusters:
        geoms = [asm.items[n] for n in names]
        solid = geoms[0] if len(geoms) == 1 else shapely.union_all(geoms)
        exact = len(names) == 1 and names[0] in asm.parts
        solid = asm.parts[names[0]].body if exact else solid
        total = total + (asm.parts[names[0]].moments if exact else polygon_moments(solid))
        solids.append(solid)
    c, (cy, cz) = total, total.centroid

    def reach(d: tuple[float, float]) -> float:
        """Vzdálenost krajního vlákna od těžiště ve směru ``d``."""
        far = -math.inf
        for name in asm.top:
            if name in asm.parts and not asm.summed(name):
                far = max(far, asm.parts[name].region.outer.support(d))
            else:
                pts = shapely.get_coordinates(asm.parts[name].body if name in asm.parts else asm.items[name])
                far = max(far, float((pts @ np.array(d)).max()))
        return far - cy * d[0] - cz * d[1]

    mean, radius = (c.Iyy + c.Izz) / 2, math.hypot((c.Iyy - c.Izz) / 2, c.Iyz)
    I1, I2 = mean + radius, max(mean - radius, 0.0)
    if radius <= 1e-9 * mean:
        alpha, angle = None, 0.0
    else:
        angle = 0.5 * math.atan2(-2 * c.Iyz, c.Iyy - c.Izz)
        alpha = math.degrees(angle)
        if alpha <= -90 + 1e-9:
            alpha += 180
            angle += math.pi
    n1, n2 = (-math.sin(angle), math.cos(angle)), (math.cos(angle), math.sin(angle))
    z_top, z_bot, y_right, y_left = reach((0, 1)), -reach((0, -1)), reach((1, 0)), -reach((-1, 0))
    e1p, e1n = reach(n1), -reach((-n1[0], -n1[1]))
    e2p, e2n = reach(n2), -reach((-n2[0], -n2[1]))

    rings = [r - (cy, cz) for s in solids for r in _rings(s)]
    flat = _Slicer(rings)
    upright = _Slicer([np.column_stack((-r[:, 1], r[:, 0])) for r in rings])
    length = None
    if full and any(x.kind == "touch" for x in asm.contacts):
        length = sum(p.length for p in asm.joined)
    elif full:
        length = sum(asm.parts[n[0]].region.perimeter if len(n) == 1 and n[0] in asm.parts else s.length
                     for n, s in zip(asm.clusters, solids, strict=True))
    A, size = c.A, max(z_top - z_bot, y_right - y_left)
    return SectionProperties(
        A=A, cy=_without_noise(cy, size), cz=_without_noise(cz, size), perimeter=length,
        Iy=c.Iyy, Iz=c.Izz, Iyz=_without_noise(c.Iyz, c.Iyy + c.Izz), Ip=c.Iyy + c.Izz, I1=I1, I2=I2, alpha=alpha,
        iy=math.sqrt(c.Iyy / A), iz=math.sqrt(c.Izz / A), i1=math.sqrt(I1 / A), i2=math.sqrt(I2 / A),
        z_top=z_top, z_bot=z_bot, y_left=y_left, y_right=y_right,
        e1_pos=e1p, e1_neg=e1n, e2_pos=e2p, e2_neg=e2n,
        Wy_top=_safe(c.Iyy, z_top), Wy_bot=_safe(c.Iyy, z_bot),
        Wz_left=_safe(c.Izz, y_left), Wz_right=_safe(c.Izz, y_right),
        W1_pos=_safe(I1, e1p), W1_neg=_safe(I1, e1n), W2_pos=_safe(I2, e2p), W2_neg=_safe(I2, e2n),
        Sy_max=flat.above(0.0)[1], Sz_max=upright.above(0.0)[1],
        Wpl_y=flat.plastic_modulus() if full else None,
        Wpl_z=upright.plastic_modulus() if full else None)


def moments_about(p: SectionProperties, y: float, z: float, angle: float = 0.0) -> tuple[float, float, float]:
    """Momenty (Iy, Iz, Iyz) k osám v bodě (y, z) natočeným o ``angle`` [°]."""
    Iyy, Izz, Iyz = Moments(p.A, p.cy, p.cz, p.Iy, p.Iz, p.Iyz).about(y, z)
    m = Moments(p.A, 0.0, 0.0, Iyy, Izz, Iyz).transformed(Transform(-math.radians(angle)))
    return m.Iyy, m.Izz, _without_noise(m.Iyz, m.Iyy + m.Izz)
