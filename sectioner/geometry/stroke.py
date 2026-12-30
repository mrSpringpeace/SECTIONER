"""Rovnoběžky s řídicí čárou: okraje a střednice čáry s tloušťkou."""
from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import replace

from .bezier import Bezier
from .curves import Ellipse, Line, Pt, Segment

SHARP = math.radians(120)      # ostřejší zalomení se na vnějším rohu zkosí
SMOOTH = 1e-6                  # menší zalomení se bere jako plynulé napojení

Step = tuple[int | None, Segment]    # pořadí úseku řídicí čáry (None = výplň rohu) a jeho rovnoběžka


class StrokeError(ValueError):
    """Rovnoběžka v dané vzdálenosti nejde sestavit."""


def tangent(s: Segment, at_end: bool) -> Pt:
    """Směr úseku na jeho začátku nebo konci."""
    if isinstance(s, Line):
        return s.tangent
    y, z = s.tangent_at(s.start + s.sweep if at_end else s.start)
    return (y, z) if s.sweep > 0 else (-y, -z)


def _at(s: Segment, u: float) -> Pt:
    """Bod v podílu ``u`` úseku; mimo interval 0 až 1 úsek pokračuje."""
    if isinstance(s, Line):
        return (s.p[0] + u * (s.q[0] - s.p[0]), s.p[1] + u * (s.q[1] - s.p[1]))
    return s.at(s.start + s.sweep * u)


def _speed(s: Segment, u: float) -> Pt:
    if isinstance(s, Line):
        return (s.q[0] - s.p[0], s.q[1] - s.p[1])
    if isinstance(s, Ellipse | Bezier):
        y, z = s.slopes_at(s.start + s.sweep * u)
        return (float(y) * s.sweep, float(z) * s.sweep)
    y, z = s.tangent_at(s.start + s.sweep * u)
    return (y * s.radius * s.sweep, z * s.radius * s.sweep)


def _cut(s: Segment, u0: float, u1: float) -> Segment:
    if u0 == 0 and u1 == 1:
        return s
    if u1 - u0 < 1e-9:
        raise StrokeError
    if isinstance(s, Line):
        return Line(_at(s, u0), _at(s, u1))
    return replace(s, start=s.start + s.sweep * u0, sweep=s.sweep * (u1 - u0))


def shifted(s: Segment, d: float) -> Segment:
    """Rovnoběžka ve vzdálenosti ``d`` vlevo od směru úseku."""
    if d == 0:
        return s
    if isinstance(s, Line):
        ty, tz = s.tangent
        return Line((s.p[0] - tz * d, s.p[1] + ty * d), (s.q[0] - tz * d, s.q[1] + ty * d))
    out = -d if s.sweep > 0 else d
    if isinstance(s, Ellipse):
        if s.offset + out <= -s.tightest:
            raise StrokeError
        return replace(s, offset=s.offset + out)
    if isinstance(s, Bezier):
        if not s.allows(s.offset + out):
            raise StrokeError
        return replace(s, offset=s.offset + out)
    if s.radius + out <= 1e-9:
        raise StrokeError
    return replace(s, radius=s.radius + out)


def _crossing(a: Segment, b: Segment) -> tuple[float, float]:
    """Podíly úseků, ve kterých se u společného rohu protnou."""
    u, v = 1.0, 0.0
    for _ in range(60):
        (py, pz), (qy, qz) = _at(a, u), _at(b, v)
        (ay, az), (by, bz) = _speed(a, u), _speed(b, v)
        det = by * az - ay * bz
        if abs(det) < 1e-15 * (abs(ay) + abs(az)) * (abs(by) + abs(bz)):
            break
        ry, rz = qy - py, qz - pz
        if math.hypot(ry, rz) < 1e-11:
            return u, v
        du, dv = (by * rz - bz * ry) / det, (ay * rz - az * ry) / det
        if not (isinstance(a, Line) and isinstance(b, Line)):
            du, dv = max(-0.2, min(0.2, du)), max(-0.2, min(0.2, dv))
        u, v = u + du, v + dv
    if math.dist(_at(a, u), _at(b, v)) < 1e-9:
        return u, v
    raise StrokeError


def offset_path(path: Sequence[Segment], closed: bool, d: float) -> list[Step]:
    """Rovnoběžka s celou čarou. Vnitřní rohy se zkrátí do průsečíku, vnější do něj protáhnou."""
    moved = [shifted(s, d) for s in path]
    n = len(path)
    limits = [[0.0, 1.0] for _ in path]
    fill: dict[int, list[Segment]] = {}
    for i in range(n if closed else n - 1):
        k = (i + 1) % n
        (ay, az), (by, bz) = tangent(path[i], True), tangent(path[k], False)
        turn = math.atan2(ay * bz - az * by, ay * by + az * bz)
        if d == 0 or abs(turn) < SMOOTH:
            continue
        if math.pi - abs(turn) < 1e-6:
            raise StrokeError                    # čára se vrací sama po sobě
        a, b = moved[i], moved[k]
        if turn * d > 0:
            u, v = _crossing(a, b)
            if not (0 < u < 1 + 1e-9 and -1e-9 < v < 1):
                raise StrokeError
            limits[i][1], limits[k][0] = u, v
            continue
        p, q = _at(a, 1.0), _at(b, 0.0)
        if abs(turn) > SHARP:
            fill[i] = [Line(p, q)]
            continue
        reach = abs(d) * math.tan(abs(turn) / 2)
        tip = (p[0] + ay * reach, p[1] + az * reach)
        corner: list[Segment] = []
        if isinstance(a, Line):
            limits[i][1] = 1 + reach / a.length
        else:
            corner.append(Line(p, tip))
        if isinstance(b, Line):
            limits[k][0] = -reach / b.length
        else:
            corner.append(Line(tip, q))
        fill[i] = corner
    out: list[Step] = []
    for i, s in enumerate(moved):
        out.append((i, _cut(s, *limits[i])))
        out += [(None, f) for f in fill.get(i, [])]
    return out
