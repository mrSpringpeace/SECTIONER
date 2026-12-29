"""Plocha, momenty a moduly průřezu."""
from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

from ..geometry.curves import Arc, Contour, Region, Transform

_GAUSS_LINE = np.polynomial.legendre.leggauss(3)
_GAUSS_ARC = np.polynomial.legendre.leggauss(12)


@dataclass(frozen=True)
class Moments:
    """Plocha, statické momenty a momenty setrvačnosti k počátku.

    ``Sy = ∫z dA``, ``Sz = ∫y dA``, ``Iyy = ∫z² dA``, ``Izz = ∫y² dA``, ``Iyz = ∫yz dA``.
    """
    A: float = 0.0
    Sy: float = 0.0
    Sz: float = 0.0
    Iyy: float = 0.0
    Izz: float = 0.0
    Iyz: float = 0.0

    def __add__(self, o: Moments) -> Moments:
        return Moments(self.A + o.A, self.Sy + o.Sy, self.Sz + o.Sz,
                       self.Iyy + o.Iyy, self.Izz + o.Izz, self.Iyz + o.Iyz)

    def shifted(self, dy: float, dz: float) -> Moments:
        """Momenty téhož tvaru posunutého o (dy, dz)."""
        A, Sy, Sz = self.A, self.Sy, self.Sz
        return Moments(A, Sy + dz * A, Sz + dy * A,
                       self.Iyy + 2 * dz * Sy + dz * dz * A,
                       self.Izz + 2 * dy * Sz + dy * dy * A,
                       self.Iyz + dy * Sy + dz * Sz + dy * dz * A)

    def transformed(self, tf: Transform) -> Moments:
        m = -1.0 if tf.mirror else 1.0
        c, s = math.cos(tf.angle), math.sin(tf.angle)
        Sz, Iyz = m * self.Sz, m * self.Iyz
        turned = Moments(
            self.A, s * Sz + c * self.Sy, c * Sz - s * self.Sy,
            c * c * self.Iyy + s * s * self.Izz + 2 * s * c * Iyz,
            s * s * self.Iyy + c * c * self.Izz - 2 * s * c * Iyz,
            s * c * (self.Izz - self.Iyy) + (c * c - s * s) * Iyz)
        return turned.shifted(tf.dy, tf.dz)

    @property
    def centroid(self) -> tuple[float, float]:
        return (self.Sz / self.A, self.Sy / self.A)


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
        else:
            nodes, weights = _GAUSS_LINE
            u = (nodes + 1) / 2
            ys.append(s.p[0] - y0 + (s.q[0] - s.p[0]) * u)
            zs.append(s.p[1] - z0 + (s.q[1] - s.p[1]) * u)
            dz.append(weights / 2 * (s.q[1] - s.p[1]))
    y, z, w = np.concatenate(ys), np.concatenate(zs), np.concatenate(dz)
    values = (w @ y, w @ (y * z), w @ (y * y) / 2, w @ (y * z * z), w @ y ** 3 / 3, w @ (y * y * z) / 2)
    return Moments(*map(float, values)).shifted(y0, z0)


def region_moments(region: Region) -> Moments:
    total = Moments()
    for contour in region.contours:
        total = total + _contour_moments(contour)
    return total
