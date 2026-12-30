"""Krut, střed smyku a smykové plochy tenkostěnného průřezu ze střednic jeho stěn.

Řeší stejnou úlohu jako :mod:`torsion`, jen je deplanace po tloušťce stálá. Zbývá soustava na síti
stěn, ve které se uzavřené komory projeví samy: Bredtův tok vyjde ze spojitosti deplanace.
Otevřená stěna přidá ``t³/3`` na jednotku délky.

Doléhající stěny spojují tuhé spojky mezi střednicemi. Komora mezi dvěma plechy na sobě má tuhost
``t₁t₂(t₁+t₂)`` na jednotku délky, takže s oběma plechy dá přesně ``(t₁+t₂)³/3``.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
import shapely
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from scipy.sparse.linalg import splu
from shapely.geometry import LineString, Polygon

from ..geometry.contacts import find_contacts
from ..geometry.curves import Segment
from ..geometry.tolerances import JOIN

SLENDER = 150.0       # od tohoto poměru délky stěn k tloušťce má střednice přednost
WALL = 5.0            # kratší stěna proti své tloušťce už není tenká
STIFF = 1e4           # tuhost spojky proti nejtužší stěně
AREA = 0.05           # největší rozdíl plochy střednicového modelu a skutečného tvaru

Walls = Sequence[tuple[Segment, float]]


@dataclass(frozen=True)
class Midline:
    """Střednice jednoho dílu. ``joints`` říká, která čela stěn se stýkají (viz ``BuiltShape``)."""
    walls: Walls
    joints: tuple[tuple[int, int], ...] | None
    polygon: Polygon
    summed: bool = False


Parts = dict[str, Midline]


@dataclass(frozen=True)
class ThinBody:
    """Souvislá síť stěn. ``walls`` a ``links`` jsou dvojice uzlů."""
    nodes: np.ndarray
    walls: np.ndarray
    t: np.ndarray
    links: np.ndarray

    @property
    def lengths(self) -> np.ndarray:
        return np.hypot(*(self.nodes[self.walls[:, 1]] - self.nodes[self.walls[:, 0]]).T)

    @property
    def is_slender(self) -> bool:
        return float((self.lengths / self.t).sum()) >= SLENDER

    @property
    def is_flat(self) -> bool:
        """Stěny leží skoro v jedné přímce: ohyb přes jejich tloušťku střednice nepopíše."""
        area = self.lengths * self.t
        a, b = self.nodes[self.walls[:, 0]], self.nodes[self.walls[:, 1]]
        middle, along = (a + b) / 2, b - a
        middle = middle - (area @ middle) / area.sum()
        weight = area[:, None] / area.sum()
        spread = np.linalg.eigvalsh((middle * weight).T @ middle + (along * weight).T @ along / 12)
        return bool(spread[0] < (2 * self.t.max()) ** 2)


@dataclass(frozen=True)
class ThinResult:
    """Střed smyku je od těžiště ``(cy, cz)``."""
    J: float
    Iw: float
    y_sc: float
    z_sc: float
    Asy: float
    Asz: float
    cy: float
    cz: float


class _Strip:
    """Rozvinutá střednice jednoho dílu; místa na ní udává délka od začátku."""

    def __init__(self, walls: Walls):
        points: list[tuple[float, float]] = []
        t: list[float] = []
        for s, thickness in walls:
            row = s.flatten(1e-3 * thickness)
            row = row if not points else row[1:]
            points += row
            t += [thickness] * (len(points) - 1 - len(t))
        self.points = np.array(points)
        steps = np.hypot(*np.diff(self.points, axis=0).T)
        self.s = np.concatenate(([0.0], np.cumsum(steps)))
        self.t = np.array(t)
        self.line = LineString(self.points)
        self.cuts: list[float] = []

    @property
    def is_closed(self) -> bool:
        return float(np.hypot(*(self.points[0] - self.points[-1]))) < 1e-6

    def at(self, s: np.ndarray) -> np.ndarray:
        return np.column_stack([np.interp(s, self.s, self.points[:, i]) for i in (0, 1)])

    def thickness(self, s: np.ndarray) -> np.ndarray:
        return self.t[np.clip(np.searchsorted(self.s, s, side="right") - 1, 0, len(self.t) - 1)]


def _runs(probe: _Strip, host: _Strip) -> list[tuple[float, float, bool]]:
    """Místa, kde stěna dílu ``probe`` doléhá na ``host``: rozsah a zda vede podél ní."""
    def beyond(s: np.ndarray) -> np.ndarray:
        """Vůle mezi povrchy; záporná při překryvu."""
        points = shapely.points(probe.at(s))
        foot = shapely.line_locate_point(host.line, points)
        return shapely.distance(points, host.line) - (probe.thickness(s) + host.thickness(foot)) / 2 - JOIN
    length, thin = probe.s[-1], float(probe.t.min())
    s = np.linspace(0.0, length, max(9, min(4000, int(2 * length / thin) + 1)))
    near = beyond(s) <= 0
    out = []
    for i in np.nonzero(near & ~np.concatenate(([False], near[:-1])))[0]:
        k = i
        while k + 1 < len(s) and near[k + 1]:
            k += 1
        ends = []
        for inner, outer in ((s[i], s[i - 1] if i else None), (s[k], s[k + 1] if k + 1 < len(s) else None)):
            for _ in range(40 if outer is not None else 0):
                half = (inner + outer) / 2
                inner, outer = (half, outer) if beyond(np.array([half]))[0] <= 0 else (inner, half)
            ends.append(float(inner))
        low, high = ends
        if high - low > 2 * float(probe.t.max() + host.t.max()):
            out.append((low, high, True))
        else:
            fine = np.linspace(low, high, 9)
            best = float(fine[np.argmin(shapely.distance(shapely.points(probe.at(fine)), host.line))])
            out.append((best, best, False))
    return out


def _links(a: _Strip, b: _Strip) -> list[tuple[float, float]]:
    """Dvojice míst na střednicích ``a`` a ``b``, která mají společnou deplanaci."""
    swap = a.s[-1] < b.s[-1]
    probe, host = (a, b) if swap else (b, a)
    out = []
    for low, high, along in _runs(probe, host):
        spots = np.linspace(low, high, 5) if along else np.array([low])
        feet = shapely.line_locate_point(host.line, shapely.points(probe.at(spots)))
        out += [(float(p), float(h)) if swap else (float(h), float(p)) for p, h in zip(spots, feet, strict=True)]
    return out


def _between(a: list[_Strip], b: list[_Strip]) -> list[tuple[int, float, int, float]]:
    """Spojky mezi stěnami dvou dílů, které na sebe doléhají."""
    if len(a) == len(b) == 1:
        return [(0, s, 0, r) for s, r in _links(a[0], b[0])]
    thick = max(float(s.t.max()) for s in (*a, *b))
    tree = shapely.STRtree([s.line for s in b])
    left, right = tree.query([s.line for s in a], predicate="dwithin", distance=thick + JOIN)
    return [(int(i), s, int(k), r) for i, k in zip(left, right, strict=True) for s, r in _links(a[i], b[k])]


def _merge(body: ThinBody, joints: list[tuple[int, int]]) -> ThinBody:
    """Spojí uzly, které leží na sobě; odsazená čela téhož uzlu drží tuhá spojka."""
    if not joints:
        return body
    pairs = np.array(joints)
    same = np.hypot(*(body.nodes[pairs[:, 0]] - body.nodes[pairs[:, 1]]).T) < 1e-6
    size, on = len(body.nodes), pairs[same]
    graph = coo_matrix((np.ones(len(on)), on.T), shape=(size, size))
    count, label = connected_components(graph, directed=False)
    nodes = np.empty((count, 2))
    nodes[label] = body.nodes
    links = np.concatenate((body.links, pairs[~same]))
    return ThinBody(nodes, label[body.walls], body.t, label[links].reshape(-1, 2))


def _network(strips: list[_Strip], links: list[tuple[int, float, int, float]],
             joints: list[tuple[int, int]]) -> ThinBody:
    """``joints`` jsou dvojice čel ve stejném uzlu, čelo je 2·i nebo 2·i + 1 pásu ``i``."""
    nodes, walls, t, first = [], [], [], 0
    grids: list[tuple[np.ndarray, int, bool]] = []
    for strip in strips:
        s = np.unique(np.concatenate((strip.s, strip.cuts)))
        s = s[np.concatenate(([True], np.diff(s) > 1e-9))]
        n, closed = len(s), strip.is_closed
        index = first + np.arange(n)
        if closed:
            index[-1] = first
        nodes.append(strip.at(s)[:n - 1 if closed else n])
        walls.append(np.column_stack((index[:-1], index[1:])))
        t.append(strip.thickness((s[:-1] + s[1:]) / 2))
        grids.append((s, first, closed))
        first += n - closed

    def node(k: int, s: float) -> int:
        grid, start, closed = grids[k]
        i = int(np.argmin(np.abs(grid - s)))
        return start + (0 if closed and i == len(grid) - 1 else i)
    pairs = np.array([(node(i, s), node(k, r)) for i, s, k, r in links], dtype=int).reshape(-1, 2)
    ends = [(node(a // 2, strips[a // 2].s[-1] * (a % 2)), node(b // 2, strips[b // 2].s[-1] * (b % 2)))
            for a, b in joints]
    return _merge(ThinBody(np.concatenate(nodes), np.concatenate(walls), np.concatenate(t), pairs), ends)


def thin_body(parts: Parts, shape: Polygon) -> ThinBody | None:
    """Střednicový model dílů, které dohromady tvoří těleso ``shape``; None, když ho nevystihne."""
    strips: dict[str, list[_Strip]] = {}
    joints: list[tuple[int, int]] = []
    first: dict[str, int] = {}
    for name, m in parts.items():
        if not m.walls:
            return None
        rows = [m.walls] if m.joints is None else [(w,) for w in m.walls]
        strips[name], first[name] = [_Strip(row) for row in rows], sum(map(len, strips.values()))
        if sum(s.s[-1] for s in strips[name]) / max(s.t.max() for s in strips[name]) < WALL:
            return None
        joints += [(a + 2 * first[name], b + 2 * first[name]) for a, b in m.joints or ()]
    links = []
    for c in find_contacts({name: m.polygon for name, m in parts.items()}):
        if c.kind not in ("touch", "overlap"):
            continue
        a, b = strips[c.a], strips[c.b]
        for i, s, k, r in _between(a, b):
            a[i].cuts.append(s)
            b[k].cuts.append(r)
            links.append((first[c.a] + i, s, first[c.b] + k, r))
    body = _network([s for row in strips.values() for s in row], links, joints)
    edges = np.concatenate((body.walls, body.links))
    graph = coo_matrix((np.ones(len(edges)), edges.T), shape=(len(body.nodes),) * 2)
    if connected_components(graph, directed=False)[0] > 1:
        return None
    summed = any(m.summed for m in parts.values())           # u součtu stěn se překryvy počítají schválně
    if not summed and abs(float((body.lengths * body.t).sum()) / shape.area - 1) > AREA:
        return None
    return body


def solve_thin(body: ThinBody) -> ThinResult:
    i, k = body.walls.T
    L, t = body.lengths, body.t
    area = L * t
    middle = (body.nodes[i] + body.nodes[k]) / 2
    cy, cz = (area @ middle) / area.sum()
    y, z = (body.nodes - (cy, cz)).T

    def over(a: np.ndarray, b: np.ndarray) -> float:
        """Integrál součinu dvou veličin, které jsou podél stěn lineární."""
        return float(area @ (2 * a[i] * b[i] + a[i] * b[k] + a[k] * b[i] + 2 * a[k] * b[k])) / 6
    Iyy, Izz, Iyz = over(z, z), over(y, y), over(y, z)

    stiffness = t / L
    p, q = body.links.T
    ends = np.concatenate((i, p)), np.concatenate((k, q))
    weight = np.concatenate((stiffness, np.full(len(p), STIFF * stiffness.max())))
    size = len(y)
    rows = np.concatenate((ends[0], ends[1], ends[0], ends[1]))
    cols = np.concatenate((ends[0], ends[1], ends[1], ends[0]))
    K = coo_matrix((np.concatenate((weight, weight, -weight, -weight)), (rows, cols)), shape=(size, size)).tocsc()
    solver = splu(K[1:, 1:])

    def solve(at_start: np.ndarray, at_end: np.ndarray, starts: np.ndarray, stops: np.ndarray) -> np.ndarray:
        load = np.bincount(starts, at_start, size) + np.bincount(stops, at_end, size)
        return np.concatenate(([0.0], solver.solve(load[1:])))

    # prostý krut: ω' = q/t − r, kde r je rameno tečny; ∫r ds je dvojnásobek opsané plochy
    swept = y[ends[0]] * z[ends[1]] - y[ends[1]] * z[ends[0]]
    omega = solve(weight * swept, -weight * swept, *ends)
    twist = omega[k] - omega[i] + swept[:len(i)]
    J = float(stiffness @ twist**2 + (t**3 @ L) / 3)
    one = np.ones(size)
    Qw, Iww, Qy, Qz = over(omega, one), over(omega, omega), over(omega, y), over(omega, z)
    det = Iyy * Izz - Iyz * Iyz
    y_sc, z_sc = (Iyz * Qy - Izz * Qz) / det, (Iyy * Qy - Iyz * Qz) / det

    def shear_area(f: np.ndarray) -> float:
        """Smyk: −(tψ')' = t·f, kde f je podél stěny lineární."""
        a, b = f[i], f[k]
        twice = L * L * (2 * a + b) / 6              # ∫∫f
        psi = solve(stiffness * twice, area * (a + b) / 2 - stiffness * twice, i, k)
        first = (psi[k] - psi[i] + twice) / L        # ψ' na začátku stěny
        energy = 0.0
        for node, share in zip(*np.polynomial.legendre.leggauss(3), strict=True):
            s = L * (1 + node) / 2
            energy += float((area * share / 2) @ (first - a * s - (b - a) * s * s / (2 * L)) ** 2)
        return 4 * det * det / energy
    Iw = max(Iww - Qw * Qw / area.sum() - z_sc * Qy + y_sc * Qz, 0.0)
    return ThinResult(J, float(Iw), float(y_sc), float(z_sc),
                      shear_area(2 * (Iyy * y - Iyz * z)), shear_area(2 * (Izz * z - Iyz * y)),
                      float(cy), float(cz))
