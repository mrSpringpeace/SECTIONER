"""Prostý krut, střed smyku, výsečový moment a smykové plochy, obvykle metodou konečných prvků.

Dlouhé tenké stěny se známou střednicí počítá :mod:`thinwall`; ten zaskočí i tam, kde síť selže.

Řeší se Saint-Venantova úloha na kvadratických trojúhelnících pro ν = 0:
W. D. Pilkey, Analysis and Design of Elastic Beams, Wiley 2002, kap. 5 a 6.
Tenké stěně stačí jeden prvek přes tloušťku, protože deplanace ω ≈ −y·z je kvadratická.
"""
from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from functools import lru_cache
from typing import TYPE_CHECKING

import numpy as np
import shapely
from scipy.sparse import coo_matrix
from scipy.sparse.linalg import splu
from scipy.spatial import Delaunay, QhullError, cKDTree
from shapely.geometry import Polygon

from ..i18n import tr
from .thinwall import Midline, Parts, solve_thin, thin_body

if TYPE_CHECKING:
    from ..model.resolve import Resolved

MAX_POINTS = 150_000


class TorsionError(RuntimeError):
    """Krut nejde spočítat; zpráva je určená uživateli."""


@dataclass(frozen=True)
class BodyTorsion:
    """Výsledek jednoho tělesa; střed smyku je od jeho těžiště."""
    J: float
    Iw: float
    y_sc: float
    z_sc: float
    Asy: float
    Asz: float


@dataclass(frozen=True)
class TorsionResult:
    """Co nejde spočítat, je None a v ``reasons`` je důvod pod stejným jménem."""
    IT_joined: float | None = None
    IT_separate: float | None = None
    Iw: float | None = None
    y_sc: float | None = None
    z_sc: float | None = None
    Asy: float | None = None
    Asz: float | None = None
    midline: bool = False          # hodnoty spojeného celku jsou ze střednic
    reasons: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Solid:
    """Souvislé těleso; ``parts`` jsou střednice a tvary jeho dílů, když je mají všechny."""
    polygon: Polygon
    parts: Parts | None = None


JOINED_FIELDS = ("Iw", "y_sc", "z_sc", "Asy", "Asz")


def failed(reason: str) -> TorsionResult:
    return TorsionResult(reasons={k: reason for k in ("IT_joined", "IT_separate", *JOINED_FIELDS)})


# ── síť ─────────────────────────────────────────────────────────────────────

def _boundary(polygon: Polygon, h: float) -> tuple[np.ndarray, np.ndarray]:
    """Body a úseky hranice, rozdělené tak, aby je Delaunayova triangulace zachovala.

    Úsek v ní je jistě, když v kruhu nad jeho průměrem neleží jiný bod. V tenkých místech
    se tím hranice zjemní podle místní tloušťky sama.
    """
    a, b = [], []
    for ring in (polygon.exterior, *polygon.interiors):
        pts = np.asarray(ring.coords)
        for p, q in zip(pts[:-1], pts[1:], strict=True):
            n = max(1, math.ceil(math.dist(p, q) / h))
            line = p + (q - p) * np.linspace(0, 1, n + 1)[:, None]
            a.append(line[:-1])
            b.append(line[1:])
    a, b = np.concatenate(a), np.concatenate(b)
    shortest = h * 1e-3
    for _ in range(40):
        points = np.unique(np.round(np.concatenate((a, b)), 10), axis=0)
        if len(points) > MAX_POINTS:
            raise TorsionError(tr("Tvar je na výpočet krutu příliš členitý."))
        mid, length = (a + b) / 2, np.hypot(*(b - a).T)
        near = cKDTree(points).query(mid)[0]     # konce úseku jsou přesně na kružnici
        split = (near < length / 2 * (1 - 1e-6)) & (length > shortest)
        if not split.any():
            return points, np.concatenate((a, b))
        a, b = (np.concatenate((a[~split], a[split], mid[split])),
                np.concatenate((b[~split], mid[split], b[split])))
    raise TorsionError(tr("Pro tvar se nepodařilo vytvořit síť."))


def _mesh(polygon: Polygon, h: float) -> tuple[np.ndarray, np.ndarray]:
    """Uzly a šestiuzlové trojúhelníky (vrcholy a středy stran)."""
    points, _ = _boundary(polygon, h)
    inner = polygon.buffer(-0.55 * h)
    if not inner.is_empty:
        y0, z0, y1, z1 = inner.bounds
        rows = np.arange(z0, z1 + h, h * math.sqrt(3) / 2)
        cols = np.arange(y0, y1 + h, h)
        if len(rows) * len(cols) > 20 * MAX_POINTS:
            raise TorsionError(tr("Tvar je na výpočet krutu příliš členitý."))
        y, z = np.meshgrid(cols, rows)
        y[1::2] += h / 2
        keep = shapely.contains_xy(inner, y.ravel(), z.ravel())
        points = np.concatenate((points, np.column_stack((y.ravel()[keep], z.ravel()[keep]))))
    tri = Delaunay(points).simplices
    p = points[tri]
    area = ((p[:, 1, 0] - p[:, 0, 0]) * (p[:, 2, 1] - p[:, 0, 1])
            - (p[:, 2, 0] - p[:, 0, 0]) * (p[:, 1, 1] - p[:, 0, 1])) / 2
    tri[area < 0] = tri[area < 0][:, ::-1]
    centre = p.mean(axis=1)
    longest = ((p - np.roll(p, 1, axis=1)) ** 2).sum(axis=2).max(axis=1)
    # body na přímé hranici nejsou přesně v řadě; placaté trojúhelníky mezi nimi kazí soustavu
    tri = tri[shapely.contains_xy(polygon, centre[:, 0], centre[:, 1]) & (abs(area) > 1e-6 * longest)]
    used, tri = np.unique(tri, return_inverse=True)
    points, tri = points[used], tri.reshape(-1, 3)
    sides = np.sort(np.concatenate((tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]])), axis=1)
    unique, index, count = np.unique(sides, axis=0, return_inverse=True, return_counts=True)
    free = points[unique[count == 1]].mean(axis=1)
    if (count > 2).any() or shapely.distance(polygon.boundary, shapely.points(free)).max() > 1e-6 * h:
        raise TorsionError(tr("Pro tvar se nepodařilo vytvořit síť."))   # trhlina uvnitř tvaru
    middle = index.reshape(3, -1).T + len(points)
    return np.concatenate((points, points[unique].mean(axis=1))), np.column_stack((tri, middle))


# ── konečné prvky ───────────────────────────────────────────────────────────

def _quadrature() -> tuple[np.ndarray, np.ndarray]:
    """Šestibodové pravidlo přesné do 4. stupně, váhy na jednotkovou plochu."""
    a, b, wa, wb = 0.445948490915965, 0.091576213509771, 0.223381589678011, 0.109951743655322
    pts = [(a, a, 1 - 2 * a), (a, 1 - 2 * a, a), (1 - 2 * a, a, a),
           (b, b, 1 - 2 * b), (b, 1 - 2 * b, b), (1 - 2 * b, b, b)]
    return np.array(pts), np.array([wa] * 3 + [wb] * 3)


_L, _W = _quadrature()
_N = np.column_stack((_L * (2 * _L - 1), 4 * _L * np.roll(_L, -1, axis=1)))
_DN = np.zeros((6, 6, 3))   # bod, uzel, derivace podle L1..L3
for _i in range(3):
    _j = (_i + 1) % 3
    _DN[:, _i, _i] = 4 * _L[:, _i] - 1
    _DN[:, 3 + _i, _i] = 4 * _L[:, _j]
    _DN[:, 3 + _i, _j] = 4 * _L[:, _i]


def _solve_mesh(nodes: np.ndarray, elements: np.ndarray) -> BodyTorsion:
    p = nodes[elements[:, :3]]
    y, z = p[:, :, 0], p[:, :, 1]
    double = (y[:, 1] - y[:, 0]) * (z[:, 2] - z[:, 0]) - (y[:, 2] - y[:, 0]) * (z[:, 1] - z[:, 0])
    dL = np.stack((np.roll(z, -1, 1) - np.roll(z, -2, 1), np.roll(y, -2, 1) - np.roll(y, -1, 1)), axis=2)
    dL /= double[:, None, None]                                  # prvek, L, (y, z)
    w = _W[None, :] * (double / 2)[:, None]                      # prvek, bod
    gy, gz = y @ _L.T, z @ _L.T
    A = w.sum()
    cy, cz = (w * gy).sum() / A, (w * gz).sum() / A
    gy, gz = gy - cy, gz - cz
    Iyy, Izz, Iyz = (w * gz * gz).sum(), (w * gy * gy).sum(), (w * gy * gz).sum()
    grad = np.einsum("qnl,eld->eqnd", _DN, dL)
    size = len(nodes)

    def load(values: np.ndarray) -> np.ndarray:
        return np.bincount(elements.ravel(), values.ravel(), size)

    Ke = np.einsum("eq,eqnd,eqmd->enm", w, grad, grad)
    rows, cols = np.repeat(elements, 6, axis=1).ravel(), np.tile(elements, (1, 6)).ravel()
    K = coo_matrix((Ke.ravel(), (rows, cols)), shape=(size, size)).tocsc()
    F = np.column_stack((
        load(np.einsum("eq,eqn->en", w * gz, grad[..., 0]) - np.einsum("eq,eqn->en", w * gy, grad[..., 1])),
        load(np.einsum("eq,qn->en", w * 2 * (Iyy * gy - Iyz * gz), _N)),
        load(np.einsum("eq,qn->en", w * 2 * (Izz * gz - Iyz * gy), _N))))
    U = np.zeros_like(F)
    U[1:] = splu(K[1:, 1:]).solve(F[1:])                         # první uzel je pevný
    # měřítkem je velikost sčítanců: u kruhu se zatížení vyruší na nulu
    residual = np.abs(K @ U - F).max(axis=0)
    scale = (abs(K) @ np.abs(U)).max(axis=0) + np.abs(F).max(axis=0)
    if not np.isfinite(U).all() or (residual > 1e-9 * scale + 1e-30).any():
        raise TorsionError(tr("Soustava rovnic pro krut nemá spolehlivé řešení."))
    omega = U[:, 0]
    g = omega[elements] @ _N.T                                   # deplanace v integračních bodech
    Qw, Iww = (w * g).sum(), (w * g * g).sum()
    Qy, Qz = (w * g * gy).sum(), (w * g * gz).sum()
    det = Iyy * Izz - Iyz * Iyz
    y_sc, z_sc = (Iyz * Qy - Izz * Qz) / det, (Iyy * Qy - Iyz * Qz) / det
    return BodyTorsion(
        J=float(Iyy + Izz - omega @ F[:, 0]),
        Iw=float(max(Iww - Qw * Qw / A - z_sc * Qy + y_sc * Qz, 0.0)),
        y_sc=float(y_sc), z_sc=float(z_sc),
        Asy=float(4 * det * det / (U[:, 1] @ F[:, 1])), Asz=float(4 * det * det / (U[:, 2] @ F[:, 2])))


def _prepared(polygon: Polygon) -> tuple[Polygon, float]:
    """Tvar s hrubšími oblouky a jeho střední tloušťka ``2A/P``."""
    wall = 2 * polygon.area / polygon.length
    tol = 0.02 * wall
    for _ in range(5):
        simple = polygon.simplify(tol)
        if simple.is_valid and abs(simple.area / polygon.area - 1) < 0.005:
            return simple, wall
        tol /= 2
    return polygon, wall


def _change(a: BodyTorsion, b: BodyTorsion, shape: Polygon) -> float:
    """Poměrná změna výsledku mezi dvěma sítěmi; střed smyku se měří proti velikosti tvaru."""
    y0, z0, y1, z1 = shape.bounds
    shift = math.hypot(a.y_sc - b.y_sc, a.z_sc - b.z_sc) / math.hypot(y1 - y0, z1 - z0)
    return max(abs(a.J / b.J - 1), abs(a.Asy / b.Asy - 1), abs(a.Asz / b.Asz - 1), 3 * shift)


@lru_cache(maxsize=512)
def analyse_body(wkb: bytes) -> BodyTorsion:
    """Vyřeší jedno souvislé těleso na dvou až čtyřech stále jemnějších sítích."""
    polygon = shapely.from_wkb(wkb)
    if not polygon.is_valid:
        raise TorsionError(tr("Obrys protíná sám sebe."))
    shape, wall = _prepared(polygon)
    previous = None
    h = wall
    for _ in range(4):
        nodes, elements = _mesh(shape, h)
        p = nodes[elements[:, :3]]
        u, v = p[:, 1] - p[:, 0], p[:, 2] - p[:, 0]
        if abs((u[:, 0] * v[:, 1] - u[:, 1] * v[:, 0]).sum() / 2 / shape.area - 1) > 1e-6:
            raise TorsionError(tr("Pro tvar se nepodařilo vytvořit síť."))
        found = _solve_mesh(nodes, elements)
        if not all(map(math.isfinite, vars(found).values())) or found.J <= 0:
            raise TorsionError(tr("Soustava rovnic pro krut nemá spolehlivé řešení."))
        if previous and _change(found, previous, shape) < 0.003:
            return found
        last, previous, h = previous, found, h * 0.6
    if _change(found, last, shape) < 0.02:
        return found
    raise TorsionError(tr("Výpočet krutu se neustálil."))


def _analyse(solid: Solid) -> tuple[BodyTorsion, tuple[float, float], bool]:
    """Výsledek, těžiště, a zda je ze střednic."""
    thin = thin_body(solid.parts, solid.polygon) if solid.parts else None
    thin = None if thin and thin.is_flat else thin

    def from_midline() -> tuple[BodyTorsion, tuple[float, float], bool]:
        r = solve_thin(thin)
        if not all(map(math.isfinite, vars(r).values())) or r.J <= 0:
            raise TorsionError(tr("Soustava rovnic pro krut nemá spolehlivé řešení."))
        return BodyTorsion(r.J, r.Iw, r.y_sc, r.z_sc, r.Asy, r.Asz), (r.cy, r.cz), True
    if thin and (thin.is_slender or any(m.summed for m in solid.parts.values())):
        return from_midline()
    try:
        return *by_area(solid.polygon), False
    except (*FAILURES, TorsionError):
        if thin is None:
            raise
        return from_midline()


def by_area(polygon: Polygon) -> tuple[BodyTorsion, tuple[float, float]]:
    """Výsledek se ukládá podle tvaru posunutého do těžiště, posun dílu ho tedy nezruší."""
    c = polygon.centroid
    local = shapely.set_precision(shapely.transform(polygon, lambda pts: pts - (c.x, c.y)), 1e-7)
    if not isinstance(local, Polygon) or local.is_empty:
        raise TorsionError(tr("Obrys protíná sám sebe."))
    return analyse_body(shapely.to_wkb(local)), (c.x, c.y)


FAILURES = (RuntimeError, ValueError, ArithmeticError, QhullError, MemoryError, shapely.errors.GEOSException)


def compute_torsion(joined: Sequence[Polygon | Solid], separate: Sequence[Polygon | Solid]) -> TorsionResult:
    if not joined or not separate:
        return failed(tr("Průřez je prázdný nebo má chybu v zadání."))
    out, reasons = TorsionResult(), {}

    def attempt(bodies: Sequence[Polygon | Solid]) -> list | str:
        try:
            return [_analyse(b if isinstance(b, Solid) else Solid(b)) for b in bodies]
        except TorsionError as e:
            return str(e)
        except FAILURES as e:
            return tr("Výpočet krutu selhal: {why}", why=e)

    whole, loose = attempt(joined), attempt(separate)
    if isinstance(loose, str):
        reasons["IT_separate"] = loose
    else:
        out = replace(out, IT_separate=sum(b.J for b, *_ in loose))
    if isinstance(whole, str):
        reasons |= {k: whole for k in ("IT_joined", *JOINED_FIELDS)}
    else:
        out = replace(out, IT_joined=sum(b.J for b, *_ in whole),
                      midline=any(thin for *_, thin in whole))
        if len(whole) == 1:
            b, (cy, cz), _ = whole[0]
            out = replace(out, Iw=b.Iw, y_sc=cy + b.y_sc, z_sc=cz + b.z_sc, Asy=b.Asy, Asz=b.Asz)
        else:
            reasons |= {k: tr("Díly nejsou spojené v jeden celek.") for k in JOINED_FIELDS}
    return replace(out, reasons=reasons)


def torsion_solids(resolved: Resolved) -> tuple[list[Solid], list[Solid]]:
    """Spojená a volná tělesa pro výpočet krutu; při chybě v zadání žádná."""
    asm = resolved.assembly

    def solids(groups: list[tuple[list[str], list[Polygon]]]) -> list[Solid]:
        out = []
        for names, bodies in groups:
            leaves = [i for n in names for i in asm.leaves(n)]
            known = len(bodies) == 1 and all(i and asm.parts[i].shape.walls for i in leaves)
            # díl v operaci už se počítá jako skutečný tvar
            parts = {i: Midline(asm.parts[i].walls, asm.parts[i].shape.joints, asm.parts[i].polygon,
                                i in names and asm.summed(i))
                     for i in leaves} if known else None
            out += [Solid(p, parts) for p in bodies]
        return out
    if resolved.errors:
        return [], []
    return solids(asm.joined_groups), solids(asm.separate_groups)
