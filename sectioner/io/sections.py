"""Knihovní průřezy prutů z Nastranu a Abaqusu jako tvary programu.

Osy odpovídají obrázkům v dokumentaci: u Nastranu je ``z`` prvku vpravo a ``y`` nahoru, u Abaqusu osa 1
vpravo a 2 nahoru.
"""
from __future__ import annotations

from collections.abc import Callable, Sequence

from ..geometry.curves import Pt
from ..model.fem import Profile

Dims = Sequence[float]


def _outline(*loops: Sequence[Pt], axis: Pt | str = "centroid") -> Profile:
    return Profile("outline", loops=tuple(tuple(loop) for loop in loops), axis=axis)


def _frame(y0: float, z0: float, y1: float, z1: float) -> list[Pt]:
    return [(y0, z0), (y1, z0), (y1, z1), (y0, z1)]


def _box(b: float, h: float, top: float, bottom: float, right: float, left: float,
         axis: Pt | str = "centroid") -> Profile:
    if top == bottom and right == left:
        return Profile("box", dict(b=b, h=h, t=right, tf=top), axis=axis)
    y, z = b / 2, h / 2
    return _outline(_frame(-y, -z, y, z), _frame(left - y, bottom - z, y - right, z - top), axis=axis)


def _i(h: float, bottom: float, top: float, web: float, t_bottom: float, t_top: float, **kw) -> Profile:
    return Profile("ext_i", dict(h=h, b_top=top, b_bot=bottom, tw=web, tf_top=t_top, tf_bot=t_bottom, r1=0, r2=0),
                   **kw)


def _u(h: float, b: float, tw: float, tf: float, **kw) -> Profile:
    return Profile("ext_u", dict(h=h, b=b, tw=tw, tf=tf, r1=0, r2=0), **kw)


def _t(h: float, b: float, tw: float, tf: float, **kw) -> Profile:
    return Profile("ext_t", dict(h=h, b=b, tw=tw, tf=tf, r1=0, r2=0, r3=0), **kw)


def _cross(d: Dims) -> Profile:
    w, y, z, s = d[0] / 2 + d[1] / 2, d[1] / 2, d[2] / 2, d[3] / 2
    return _outline([(-y, -z), (y, -z), (y, -s), (w, -s), (w, s), (y, s), (y, z), (-y, z), (-y, s), (-w, s),
                     (-w, -s), (-y, -s)])


def _hat(d: Dims) -> Profile:
    h, t, y, m = d[0], d[1], d[2] / 2 - d[1] / 2, d[1] / 2
    lip = d[2] / 2 + d[3]
    return Profile("line", loops=(((-lip, m), (-y, m), (-y, h - m), (y, h - m), (y, m), (lip, m)),),
                   closed=False, thickness=(t,))


def _hat1(d: Dims) -> Profile:
    y, h, w, t, plate = d[0] / 2, d[1], d[2] / 2, d[3], d[4]
    lip = plate + t
    outer = [(-y, 0.0), (y, 0.0), (y, lip), (w, lip), (w, h), (-w, h), (-w, lip), (-y, lip)]
    return _outline(outer, _frame(t - w, plate, w - t, h - t))


def _hexa(d: Dims) -> Profile:
    y, z = d[1] / 2, d[2] / 2
    return _outline([(d[0] - y, -z), (y - d[0], -z), (y, 0.0), (y - d[0], z), (d[0] - y, z), (-y, 0.0)])


# počet rozměrů a převod
NASTRAN: dict[str, tuple[int, Callable[[Dims], Profile]]] = {
    "ROD": (1, lambda d: Profile("circle", dict(d=2 * d[0]))),
    "TUBE": (2, lambda d: Profile("tube", dict(d=2 * d[0], t=d[0] - d[1])) if d[1] > 0
             else Profile("circle", dict(d=2 * d[0]))),
    "TUBE2": (2, lambda d: Profile("tube", dict(d=2 * d[0], t=d[1]))),
    "BAR": (2, lambda d: Profile("rect", dict(b=d[0], h=d[1]))),
    "I": (6, lambda d: _i(d[0], d[1], d[2], d[3], d[4], d[5])),
    "I1": (4, lambda d: _i(d[3], d[0] + d[1], d[0] + d[1], d[1], (d[3] - d[2]) / 2, (d[3] - d[2]) / 2)),
    "CHAN": (4, lambda d: _u(d[1], d[0], d[2], d[3])),
    "CHAN1": (4, lambda d: _u(d[3], d[0] + d[1], d[1], (d[3] - d[2]) / 2)),
    "CHAN2": (4, lambda d: _u(d[3], d[2], d[1], d[0], turn=1)),
    "T": (4, lambda d: _t(d[1], d[0], d[3], d[2], turn=2)),
    "T1": (4, lambda d: _t(d[1] + d[2], d[0], d[3], d[2], turn=1)),
    "T2": (4, lambda d: _t(d[1], d[0], d[3], d[2])),
    "BOX": (4, lambda d: _box(d[0], d[1], d[2], d[2], d[3], d[3])),
    "BOX1": (6, lambda d: _box(*d)),
    "CROSS": (4, _cross),
    "H": (4, lambda d: _i(d[0] + d[1], d[2], d[2], d[3], d[1] / 2, d[1] / 2, turn=1)),
    "Z": (4, lambda d: Profile("ext_z", dict(h=d[3], b_top=d[0] + d[1], b_bot=d[0] + d[1], tw=d[1],
                                             tf=(d[3] - d[2]) / 2, r1=0, r2=0))),
    "L": (4, lambda d: Profile("angle", dict(h=d[1], b=d[0], t=d[3], tf=d[2]))),
    "HAT": (4, _hat),
    "HAT1": (5, _hat1),
    "HEXA": (3, _hexa),
}


def _abaqus_i(d: Dims) -> Profile:
    low, h, b1, b2, t1, t2, t3 = d
    if min(b1, t1) <= 0 or min(b2, t2) <= 0:     # chybějící pásnice znamená průřez T
        lone, tf, turn = (b2, t2, 2) if min(b1, t1) <= 0 else (b1, t1, 0)
        return _t(h, lone, t3, tf, turn=turn, axis=(0.0, low - h if turn else low))
    return _i(h, b1, b2, t3, t1, t2, axis=(0.0, low))


def _abaqus_channel(d: Dims) -> Profile:
    low, h, b1, b2, t1, t2, t3, left = (*d, 0.0)[:8]
    if b1 == b2 and t1 == t2:
        return _u(h, b1, t3, t1, axis=(left, low))
    return _outline([(0.0, 0.0), (b1, 0.0), (b1, t1), (t3, t1), (t3, h - t2), (b2, h - t2), (b2, h), (0.0, h)],
                    axis=(left, low))


def _trapezoid(d: Dims) -> Profile:
    a, b, c, low = d
    return _outline([(-a / 2, 0.0), (a / 2, 0.0), (c / 2, b), (-c / 2, b)], axis=(0.0, low))


ABAQUS: dict[str, tuple[int, Callable[[Dims], Profile]]] = {
    "RECT": (2, lambda d: Profile("rect", dict(b=d[0], h=d[1]))),
    "BOX": (6, lambda d: _box(d[0], d[1], d[3], d[5], d[2], d[4], axis=(0.0, 0.0))),
    "CIRC": (1, lambda d: Profile("circle", dict(d=2 * d[0]))),
    "PIPE": (2, lambda d: Profile("tube", dict(d=2 * d[0], t=d[1]))),
    "THICK PIPE": (2, lambda d: Profile("tube", dict(d=2 * d[0], t=d[1]))),
    "I": (7, _abaqus_i),
    "L": (4, lambda d: Profile("angle", dict(h=d[1], b=d[0], t=d[3], tf=d[2]), axis=(d[3] / 2, d[2] / 2))),
    "CHANNEL": (7, _abaqus_channel),
    "TRAPEZOID": (4, _trapezoid),
}


def abaqus_arbitrary(rows: Sequence[Dims]) -> Profile:
    """Tenkostěnný průřez z úseček: první řádek je počet, dva body a tloušťka, další bod a tloušťka."""
    points = [(rows[0][1], rows[0][2]), (rows[0][3], rows[0][4])] + [(r[0], r[1]) for r in rows[1:]]
    thickness = (rows[0][5], *(r[2] for r in rows[1:]))
    return Profile("net", loops=(tuple(points),), thickness=thickness, axis=(0.0, 0.0))
