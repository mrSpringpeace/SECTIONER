"""Hladké křivky jako navazující kubické úseky."""
from __future__ import annotations

import math
from collections.abc import Callable, Sequence

import numpy as np
from scipy.interpolate import CubicSpline

from .bezier import Bezier, Pt

Motion = Callable[[float], tuple[Pt, Pt]]    # parametr → bod a derivace
SAMPLES = (0.08, 0.2, 0.35, 0.5, 0.65, 0.8, 0.92)


def _hermite(p: Pt, v: Pt, q: Pt, w: Pt, h: float) -> Bezier:
    return Bezier((p, (p[0] + v[0] * h / 3, p[1] + v[1] * h / 3), (q[0] - w[0] * h / 3, q[1] - w[1] * h / 3), q))


def _through_middle(p: Pt, v: Pt, q: Pt, w: Pt, m: Pt) -> Bezier | None:
    """Kubika se stejnými tečnami, která navíc prochází bodem ``m``; oblouk tak vystihne mnohem přesněji."""
    a, b = np.array(v) / math.hypot(*v), np.array(w) / math.hypot(*w)
    det = a[1] * b[0] - a[0] * b[1]
    if abs(det) < 1e-3:
        return None
    ry, rz = (8 * np.array(m) - 4 * np.array(p) - 4 * np.array(q)) / 3
    one, two = (rz * b[0] - ry * b[1]) / det, (a[0] * rz - a[1] * ry) / det
    if min(one, two) <= 0:
        return None
    return Bezier((p, (float(p[0] + one * a[0]), float(p[1] + one * a[1])),
                   (float(q[0] - two * b[0]), float(q[1] - two * b[1])), q))


def _error(f: Motion, piece: Bezier, a: float, b: float, checks: Sequence[float]) -> float:
    """Příčná odchylka; posun podél křivky na tvar nemá vliv."""
    worst = 0.0
    for u in (*SAMPLES, *((t - a) / (b - a) for t in checks if a < t < b)):
        (y, z), _ = f(a + (b - a) * u)
        py, pz = piece.at(u)
        ty, tz = piece.tangent_at(u)
        worst = max(worst, abs((y - py) * tz - (z - pz) * ty))
    return worst


def fit(f: Motion, breaks: Sequence[float], tol: float, checks: Sequence[float] = (),
        depth: int = 12) -> list[Bezier]:
    """Nahradí křivku kubikami s odchylkou do ``tol``. ``breaks`` jsou parametry, kde není hladká;
    kubický spline dělený ve svých uzlech vyjde přesně. V ``checks`` se odchylka měří navíc."""
    out: list[Bezier] = []

    def split(a: float, b: float, left: int) -> None:
        # derivace těsně uvnitř úseku: v uzlu samotném může mít křivka zlom
        inner = (b - a) * 1e-9
        (p, _), (_, v) = f(a), f(a + inner)
        (q, _), (_, w) = f(b), f(b - inner)
        piece = _hermite(p, v, q, w, b - a)
        error = _error(f, piece, a, b, checks)
        if error > tol and math.hypot(*v) and math.hypot(*w):
            other = _through_middle(p, v, q, w, f((a + b) / 2)[0])
            if other and _error(f, other, a, b, checks) < error:
                piece, error = other, _error(f, other, a, b, checks)
        if left and error > tol:
            split(a, (a + b) / 2, left - 1)
            split((a + b) / 2, b, left - 1)
        else:
            out.append(piece)
    for a, b in zip(breaks, breaks[1:], strict=False):
        split(a, b, depth)
    return out


def through(points: Sequence[Pt]) -> list[Bezier]:
    """Plynulá křivka přes body se spojitou křivostí; dva body spojí rovně."""
    pts = np.array(points, float)
    knots = np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(pts, axis=0).T))])
    closed = len(pts) > 3 and math.dist(points[0], points[-1]) < 1e-9
    curve = CubicSpline(knots, pts, bc_type="periodic" if closed else "natural")
    slopes = curve(knots, 1)
    return [_hermite(tuple(map(float, pts[i])), slopes[i], tuple(map(float, pts[i + 1])), slopes[i + 1],
                     knots[i + 1] - knots[i]) for i in range(len(pts) - 1)]
