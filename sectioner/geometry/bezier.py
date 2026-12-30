"""Kubická Bézierova křivka: úsek splinu se stejným rozhraním jako oblouk elipsy."""
from __future__ import annotations

import math
from dataclasses import dataclass, replace
from functools import cached_property

import numpy as np

Pt = tuple[float, float]
_NODES, _WEIGHTS = np.polynomial.legendre.leggauss(12)


@dataclass(frozen=True)
class Bezier:
    """Část křivky dané čtyřmi řídicími body, nebo rovnoběžka ve vzdálenosti ``offset`` vpravo od ní.

    Úsek vede od parametru ``start`` o ``sweep`` dál, i pozpátku. Za konci (parametr mimo 0 až 1)
    pokračuje křivka rovně ve směru tečny.
    """
    points: tuple[Pt, Pt, Pt, Pt]
    start: float = 0.0
    sweep: float = 1.0
    offset: float = 0.0

    @cached_property
    def _coefficients(self) -> np.ndarray:
        a, b, c, d = np.array(self.points, float)
        return np.array([a, 3 * (b - a), 3 * (c - 2 * b + a), d - 3 * c + 3 * b - a])

    @cached_property
    def _size(self) -> float:
        pts = np.array(self.points, float)
        return float(np.hypot(*(pts.max(axis=0) - pts.min(axis=0)))) or 1e-12

    @property
    def radius(self) -> float:
        """Velikost křivky pro volbu odchylky při dělení."""
        return self._size / 2 + abs(self.offset)

    @cached_property
    def _ends(self) -> np.ndarray:
        """Rychlost na začátku a na konci. Když řídicí bod splývá s koncem, určí směr ten další."""
        pts, out = np.array(self.points, float), []
        for row, sign in ((pts, 1.0), (pts[::-1], -1.0)):
            v = next((w for w in row[1:] - row[0] if np.hypot(*w) > 1e-9 * self._size), np.array((1.0, 0.0)))
            n = np.hypot(*v)
            out.append(sign * v / n * max(3 * np.hypot(*(row[1] - row[0])), 1e-3 * self._size))
        return np.array(out)

    def _motion(self, t):
        """Bod, rychlost a zrychlení základní křivky pro pole parametrů."""
        t = np.asarray(t, float)
        k, u = self._coefficients, np.clip(t, 0.0, 1.0)[..., None]
        p = k[0] + u * (k[1] + u * (k[2] + u * k[3]))
        v = k[1] + u * (2 * k[2] + 3 * u * k[3])
        w = 2 * k[2] + 6 * u * k[3]
        beyond = (t < 0) | (t > 1)
        end = np.where((t < 0.5)[..., None], self._ends[0], self._ends[1])
        v = np.where((beyond | (np.hypot(v[..., 0], v[..., 1]) < 1e-9 * self._size))[..., None], end, v)
        p = p + (t[..., None] - u) * end
        return p, v, np.where(beyond[..., None], 0.0, w)

    def _stretch(self, v, w):
        """Kolikrát je rovnoběžka v daném místě delší než základní křivka."""
        speed = np.hypot(v[..., 0], v[..., 1])
        return 1 + self.offset * (v[..., 0] * w[..., 1] - v[..., 1] * w[..., 0]) / speed ** 3

    def points_at(self, t):
        p, v, _ = self._motion(t)
        n = np.hypot(v[..., 0], v[..., 1])
        return p[..., 0] + self.offset * v[..., 1] / n, p[..., 1] - self.offset * v[..., 0] / n

    def slopes_at(self, t):
        _, v, w = self._motion(t)
        k = self._stretch(v, w)
        return v[..., 0] * k, v[..., 1] * k

    def at(self, t: float) -> Pt:
        y, z = self.points_at(t)
        return float(y), float(z)

    def tangent_at(self, t: float) -> Pt:
        """Směr rostoucího parametru."""
        _, v, _ = self._motion(t)
        n = math.hypot(*v)
        return float(v[0]) / n, float(v[1]) / n

    @property
    def p(self) -> Pt:
        return self.at(self.start)

    @property
    def q(self) -> Pt:
        return self.at(self.start + self.sweep)

    @property
    def control(self) -> tuple[Pt, Pt, Pt, Pt]:
        """Řídicí body samotného úseku, bez ohledu na ``offset``."""
        u, v = self.start, self.start + self.sweep

        def blossom(*ts: float) -> Pt:
            pts = np.array(self.points, float)
            for t in ts:
                pts = pts[:-1] + t * (pts[1:] - pts[:-1])
            return float(pts[0][0]), float(pts[0][1])
        return blossom(u, u, u), blossom(u, u, v), blossom(u, v, v), blossom(v, v, v)

    def allows(self, offset: float) -> bool:
        """Zda rovnoběžka v této vzdálenosti nemá hrot ani smyčku."""
        _, v, w = self._motion(self.start + self.sweep * np.linspace(0, 1, 257))
        return bool(np.all(replace(self, offset=offset)._stretch(v, w) > 1e-9))

    def _speed(self, t):
        _, v, w = self._motion(t)
        return np.hypot(v[..., 0], v[..., 1]) * self._stretch(v, w)

    def distance(self, start: float, end: float) -> float:
        """Délka po křivce mezi dvěma parametry, ve směru růstu kladná."""
        a, b = min(max(start, 0.0), 1.0), min(max(end, 0.0), 1.0)
        n = 8
        half = (b - a) / n / 2
        t = a + half * (2 * np.arange(n)[:, None] + 1 + _NODES)
        before, after = (float(np.hypot(*v)) for v in self._ends)
        straight = (min(end, 0.0) - min(start, 0.0)) * before + (max(end, 1.0) - max(start, 1.0)) * after
        return float((self._speed(t) @ _WEIGHTS).sum()) * half + straight

    def advance(self, start: float, distance: float) -> float:
        t = start
        for _ in range(80):
            step = (distance - self.distance(start, t)) / float(self._speed(t))
            step = max(-0.25, min(0.25, step)) if -0.5 < t < 1.5 else step
            t += step
            if abs(step) < 1e-14 * max(1.0, abs(t)):
                break
        return t

    @cached_property
    def length(self) -> float:
        return abs(self.distance(self.start, self.start + self.sweep))

    @cached_property
    def middle(self) -> float:
        """Parametr v polovině délky."""
        return self.advance(self.start, self.distance(self.start, self.start + self.sweep) / 2)

    @property
    def mid(self) -> Pt:
        return self.at(self.middle)

    def flatten(self, tol: float) -> list[Pt]:
        k = self._coefficients
        bend = max(math.hypot(*(2 * k[2])), math.hypot(*(2 * k[2] + 6 * k[3])))
        n = min(max(1, math.ceil(abs(self.sweep) * math.sqrt(bend / 8 / max(tol, 1e-12)))), 4096)
        for _ in range(10):
            y, z = self.points_at(self.start + self.sweep * np.arange(2 * n + 1) / (2 * n))
            error = np.hypot(y[1::2] - (y[:-2:2] + y[2::2]) / 2, z[1::2] - (z[:-2:2] + z[2::2]) / 2)
            if not self.offset or error.max() <= tol * 1.01:
                break
            n *= 2
        return list(zip(y[::2].tolist(), z[::2].tolist(), strict=True))

    def transformed(self, tf) -> Bezier:
        moved = tuple(tf.apply(p) for p in self.points)
        if tf.mirror:                            # obrácený směr udrží rovnoběžku na téže straně
            return replace(self, points=moved[::-1], start=1 - self.start, sweep=-self.sweep)
        return replace(self, points=moved)

    def reversed(self) -> Bezier:
        return replace(self, start=self.start + self.sweep, sweep=-self.sweep)

    def _within(self, roots) -> list[float]:
        low, high = sorted((self.start, self.start + self.sweep))
        return [float(r.real) for r in roots if abs(r.imag) < 1e-9 and low <= r.real <= high]

    def support(self, d: Pt) -> float:
        k = self._coefficients @ np.array(d)
        peaks = self._within(np.roots([3 * k[3], 2 * k[2], k[1]]))
        y, z = self.points_at(np.array([self.start, self.start + self.sweep, *peaks]))
        return float((y * d[0] + z * d[1]).max())

    def foot(self, pt: Pt, base: float, near: float | None) -> float:
        """Parametr paty kolmice z bodu, i na rovném pokračování; bez ``near`` té nejbližší."""
        k = self._coefficients.copy()
        k[0] -= pt
        slope = np.array([k[1], 2 * k[2], 3 * k[3]])
        product = sum(np.convolve(k[::-1, i], slope[::-1, i]) for i in (0, 1))
        found = [float(r.real) for r in np.roots(product) if abs(r.imag) < 1e-7 and 0 <= r.real <= 1]
        for t0, end, v in ((0.0, self.points[0], self._ends[0]), (1.0, self.points[3], self._ends[1])):
            t = float(((pt[0] - end[0]) * v[0] + (pt[1] - end[1]) * v[1]) / (v @ v))
            if t * (2 * t0 - 1) >= 0:            # jen na rovném pokračování za koncem
                found.append(t0 + t)
        if near is not None and found:
            return min(found, key=lambda t: abs(t - near))
        # z klínu u konce, kde se křivka láme do rovného pokračování, kolmice vést nemusí
        found += [0.0, 1.0]
        y, z = (np.asarray(c) for c in replace(self, offset=0.0).points_at(np.array(found)))
        return found[int(np.argmin(np.hypot(y - pt[0], z - pt[1])))]

    def pieces(self, nodes: np.ndarray, weights: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Integrační body a váhy. Bez ``offset`` jsou integrandy mnohočleny a stačí jeden díl."""
        n = 8 if self.offset else 1
        half = self.sweep / n / 2
        t = self.start + half * (2 * np.arange(n)[:, None] + 1 + nodes)
        return t.ravel(), np.tile(weights * half, n)

    @property
    def bulge(self) -> float:
        """Plocha mezi křivkou a její tětivou."""
        t, w = self.pieces(_NODES, _WEIGHTS)
        (y, z), (dy, dz), p = self.points_at(t), self.slopes_at(t), self.p
        return float(w @ ((y - p[0]) * dz - (z - p[1]) * dy)) / 2
