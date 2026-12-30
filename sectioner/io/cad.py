"""Křivky ze souborů STEP a IGES. Knihovna OpenCASCADE se načítá až při prvním čtení."""
from __future__ import annotations

import math
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path as FilePath

import numpy as np

from ..geometry.curves import Arc, Ellipse, Line, Pt, Segment
from ..geometry.link import SAME
from ..geometry.spline import fit
from ..i18n import tr

SUFFIXES = {".stp": "step", ".step": "step", ".igs": "iges", ".iges": "iges"}
FLAT = 0.01        # jak daleko od roviny smí křivka ležet
CLOSE = 1e-3       # odchylka, se kterou se nahrazují obecné křivky
MOST_PLANES = 40
_SPOTS = np.linspace(0, 1, 9)


class CadError(ValueError):
    """Soubor nejde přečíst; zpráva je určená uživateli."""


@dataclass(frozen=True)
class Plane:
    """Rovina řezu se svými osami: ``across`` je v průřezu vodorovně a ``up`` svisle."""
    normal: tuple[float, float, float]
    offset: float
    across: tuple[float, float, float]
    up: tuple[float, float, float]
    count: int = 0

    def flat(self, p) -> Pt:
        return float(np.dot(p, self.across)), float(np.dot(p, self.up))


@dataclass
class _Curve:
    """Hrana v prostoru, délky v mm."""
    kind: str
    adaptor: object
    first: float
    last: float
    points: np.ndarray
    breaks: tuple[float, ...] = ()
    knots: tuple[float, ...] = ()

    def motion(self, t: float) -> tuple[np.ndarray, np.ndarray]:
        from OCP.gp import gp_Pnt, gp_Vec
        p, v = gp_Pnt(), gp_Vec()
        self.adaptor.D1(t, p, v)
        return np.array([p.X(), p.Y(), p.Z()]), np.array([v.X(), v.Y(), v.Z()])


@dataclass
class CadFile:
    """Obsah souboru. ``planes`` jsou nalezené roviny, nejplnější první."""
    name: str
    curves: list[_Curve]
    groups: list[tuple[str, list[int]]]              # stěny a dráty: druh a pořadí jejich křivek
    planes: list[Plane] = field(default_factory=list)

    def __post_init__(self) -> None:
        self._points = np.array([c.points for c in self.curves])

    def inside(self, plane: Plane) -> np.ndarray:
        """Které křivky leží v rovině."""
        return (np.abs(self._points @ np.array(plane.normal) - plane.offset) <= FLAT).all(axis=1)

    def sections(self, plane: Plane) -> tuple[list[list[Segment]], list[list[Segment]], list[Segment]]:
        """Úseky v rovině: zvlášť za každou stěnu, za každý drát a zbylé samostatné křivky."""
        lies = self.inside(plane)
        flat = {i: flatten(self.curves[i], plane) for i in np.nonzero(lies)[0]}
        used: set[int] = set()
        groups: dict[str, list[list[Segment]]] = {"face": [], "wire": []}
        for kind in groups:                          # drát stěny se podruhé nepočítá
            for found, members in self.groups:
                if found == kind and all(lies[i] for i in members) and not used >= set(members):
                    groups[kind].append([s for i in members for s in flat[i]])
                    used |= set(members)
        return groups["face"], groups["wire"], [s for i, row in flat.items() if i not in used for s in row]


# ── převod křivky do roviny ─────────────────────────────────────────────────

def _straight(points: np.ndarray) -> bool:
    way = points[-1] - points[0]
    n = np.hypot(*way)
    if n < SAME:
        return False
    along, off = (points - points[0]) @ way / n, (points - points[0]) @ np.array([-way[1], way[0]]) / n
    return bool(np.abs(off).max() < CLOSE / 2 and (np.diff(along) > 0).all())


def _round(points: np.ndarray) -> Arc | None:
    """Oblouk body, když na jednom leží. Poslední bod smí splývat s prvním."""
    y, z = (points - points[0]).T
    solution, *_ = np.linalg.lstsq(np.column_stack([y, z, np.ones(len(y))]), y * y + z * z, rcond=None)
    center = solution[:2] / 2
    r = math.sqrt(max(solution[2] + center @ center, 0.0))
    if not 0 < r < 1e6 or np.abs(np.hypot(y - center[0], z - center[1]) - r).max() > CLOSE / 2:
        return None
    angles = np.unwrap(np.arctan2(z - center[1], y - center[0]))
    steps = np.diff(angles)
    if not ((steps > 0).all() or (steps < 0).all()):
        return None
    spot = center + points[0]
    return Arc((float(spot[0]), float(spot[1])), r, float(angles[0]), float(angles[-1] - angles[0]))


def _samples(a: float, b: float, knots: Sequence[float]) -> np.ndarray:
    return np.unique(np.concatenate([np.linspace(a, b, 33), knots,
                                     (np.array([a, *knots]) + np.array([*knots, b])) / 2]))


def _simple(points: np.ndarray) -> list[Segment] | None:
    """Úsečka nebo oblouk, když body na nějakém leží."""
    if _straight(points):
        return [Line(tuple(map(float, points[0])), tuple(map(float, points[-1])))]
    found = _round(points)
    return [found] if found else None


def _smooth(move: Callable[[float], tuple[Pt, Pt]], a: float, b: float, knots: list[float]) -> list[Segment]:
    """Hladký úsek obecné křivky jako úsečka, oblouk, nebo co nejméně kubik."""
    dense = _samples(a, b, knots)
    if found := _simple(np.array([move(float(t))[0] for t in dense])):
        return found
    exact = fit(move, [a, *knots, b], CLOSE, checks=dense)
    free = fit(move, [a, b], CLOSE, checks=dense) if knots else exact
    return list(free if len(free) < len(exact) else exact)


def flatten(c: _Curve, plane: Plane) -> list[Segment]:
    """Křivka v osách roviny: úsečka, kružnice a elipsa přesně, ostatní kubikami s odchylkou do ``CLOSE``."""
    across, up = np.array(plane.across), np.array(plane.up)

    def move(t: float) -> tuple[Pt, Pt]:
        p, v = c.motion(t)
        return (float(p @ across), float(p @ up)), (float(v @ across), float(v @ up))
    if c.kind == "line":
        return [Line(move(c.first)[0], move(c.last)[0])]
    if c.kind in ("circle", "ellipse"):
        g = c.adaptor.Circle() if c.kind == "circle" else c.adaptor.Ellipse()
        o, d, n = g.Location(), g.XAxis().Direction(), g.Axis().Direction()
        way = 1.0 if np.dot([n.X(), n.Y(), n.Z()], np.cross(across, up)) > 0 else -1.0
        # souřadný systém smí být i levotočivý, smysl oběhu proto rozhodne skutečná křivka
        center, (vy, vz) = plane.flat((o.X(), o.Y(), o.Z())), move(c.first)[1]
        p = move(c.first)[0]
        way = math.copysign(1.0, (p[0] - center[0]) * vz - (p[1] - center[1]) * vy) or way
        turn = math.atan2(d.X() * up[0] + d.Y() * up[1] + d.Z() * up[2],
                          d.X() * across[0] + d.Y() * across[1] + d.Z() * across[2])
        start, sweep = way * c.first, way * (c.last - c.first)
        if c.kind == "circle":
            return [Arc(center, g.Radius(), start + turn, sweep)]
        return [Ellipse(center, g.MajorRadius(), g.MinorRadius(), turn, start, sweep)]
    if c.breaks:                                 # celá kružnice zapsaná jako spline mívá čtyři části
        every = _samples(c.first, c.last, sorted((*c.breaks, *c.knots)))
        if found := _simple(np.array([move(float(t))[0] for t in every])):
            return found
    marks = [c.first, *c.breaks, c.last]
    return [s for a, b in zip(marks, marks[1:], strict=False)
            for s in _smooth(move, a, b, [k for k in c.knots if a < k < b])]


# ── roviny ──────────────────────────────────────────────────────────────────

def _axes(normal: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Osy v rovině: kolmo k X je vodorovně Y a svisle Z, kolmo k Y vodorovně X, kolmo k Z svisle Y."""
    main = int(np.argmax(np.abs(normal) + np.array([2e-9, 1e-9, 0])))
    normal = normal * (1 if normal[main] > 0 else -1)
    up = np.eye(3)[1 if main == 2 else 2]
    up = up - (up @ normal) * normal
    up /= np.linalg.norm(up)
    across = np.cross(up, normal)
    side = np.eye(3)[1 if main == 0 else 0]
    return normal, across if across @ side > 0 else -across, up


def make_plane(normal, offset: float, count: int = 0) -> Plane:
    n = np.asarray(normal, float)
    size = np.linalg.norm(n)
    turned, across, up = _axes(n / size)
    offset = offset / size * (1 if turned @ n > 0 else -1)

    def clean(v: np.ndarray) -> tuple[float, float, float]:
        near = np.round(v)
        return tuple(map(float, near if np.abs(v - near).max() < 1e-9 else v))      # type: ignore[return-value]
    return Plane(clean(turned), float(offset), clean(across), clean(up), count)


def _fitted(points: np.ndarray) -> tuple[np.ndarray, float] | None:
    """Rovina body, když je jednoznačná a body v ní leží."""
    middle = points.mean(axis=0)
    _, size, axes = np.linalg.svd(points - middle, full_matrices=False)
    if size[1] < 1e-6 * max(size[0], 1.0) or size[1] < SAME:
        return None                              # body leží v přímce
    normal = axes[2]
    return (normal, float(normal @ middle)) if np.abs((points - middle) @ normal).max() <= FLAT else None


def _candidates(curves: list[_Curve], faces: list[list[int]]) -> Iterator[tuple[np.ndarray, float]]:
    points = np.array([c.points for c in curves])
    whole = _fitted(points.reshape(-1, 3))
    if whole:
        yield whole
        return
    for members in faces:
        if found := _fitted(points[members].reshape(-1, 3)):
            yield found
    for i in range(3):                           # křivky v rovinách kolmých k osám
        flat = np.ptp(points[:, :, i], axis=1) <= FLAT
        for level in np.unique(np.round(points[flat][:, 0, i], 2)):
            yield np.eye(3)[i], float(level)
    straight = []
    for c in curves:
        if found := _fitted(c.points):
            yield found
        elif c.kind == "line":
            straight.append(c.points)
    ends: dict[tuple, list[np.ndarray]] = {}
    for row in straight:                         # dvojice navazujících úseček
        for p in (row[0], row[-1]):
            ends.setdefault(tuple(np.round(p / 0.01).astype(int)), []).append(row)
    for rows in ends.values():
        for row in rows[1:4]:
            if found := _fitted(np.concatenate([rows[0], row])):
                yield found


def _planes(curves: list[_Curve], faces: list[list[int]]) -> list[Plane]:
    points = np.array([c.points for c in curves])
    found: list[Plane] = []
    seen: set[tuple] = set()
    for normal, offset in _candidates(curves, faces):
        plane = make_plane(normal, offset)
        key = (*np.round(np.array(plane.normal) * 1e4).astype(int), round(plane.offset * 20))
        if key in seen:
            continue
        seen.add(key)
        count = int((np.abs(points @ np.array(plane.normal) - plane.offset) <= FLAT).all(axis=1).sum())
        twin = any(np.abs(np.array(p.normal) - plane.normal).max() < 2e-4 and abs(p.offset - plane.offset) < 0.02
                   for p in found)
        if count and not twin:
            found.append(make_plane(plane.normal, plane.offset, count))
        if len(found) >= 400:
            break
    # při stejném počtu křivek mají přednost roviny kolmé k X, pak k Y
    found.sort(key=lambda p: (-p.count, [-abs(n) for n in p.normal], p.offset))
    return found[:MOST_PLANES]


# ── soubor ──────────────────────────────────────────────────────────────────

def _load(path: FilePath):
    try:
        from OCP.IFSelect import IFSelect_RetDone
        from OCP.IGESControl import IGESControl_Reader
        from OCP.Message import Message, Message_Printer
        from OCP.STEPControl import STEPControl_Reader
    except ImportError:
        raise CadError(tr("Pro čtení souborů z CADu chybí knihovna cadquery-ocp-novtk. Nainstalujte ji příkazem "
                          "„pip install -r requirements.txt“.")) from None
    Message.DefaultMessenger_s().RemovePrinters(Message_Printer.get_type_descriptor_s())
    reader = STEPControl_Reader() if SUFFIXES[path.suffix.lower()] == "step" else IGESControl_Reader()
    try:
        if reader.ReadFile(str(path)) != IFSelect_RetDone:
            raise CadError(tr("Soubor {name} nejde přečíst, je poškozený nebo má jiný formát.", name=path.name))
        reader.TransferRoots()
        return reader.OneShape()
    except CadError:
        raise
    except Exception:                            # OpenCASCADE hlásí chyby souboru různými výjimkami
        raise CadError(tr("Soubor {name} nejde přečíst, je poškozený nebo má jiný formát.",
                          name=path.name)) from None


def _curve(edge) -> _Curve | None:
    from OCP.BRepAdaptor import BRepAdaptor_Curve
    from OCP.GeomAbs import GeomAbs_BSplineCurve, GeomAbs_Circle, GeomAbs_Ellipse, GeomAbs_Line
    a = BRepAdaptor_Curve(edge)
    first, last = a.FirstParameter(), a.LastParameter()
    if not (abs(first) < 1e12 and abs(last) < 1e12 and last > first):
        return None                              # nekonečná přímka
    kind = {GeomAbs_Line: "line", GeomAbs_Circle: "circle", GeomAbs_Ellipse: "ellipse",
            GeomAbs_BSplineCurve: "spline"}.get(a.GetType(), "other")
    breaks, knots = [], []
    if kind == "spline":
        b = a.BSpline()
        for i in range(1, b.NbKnots() + 1):
            if first < b.Knot(i) < last:
                (breaks if b.Multiplicity(i) >= b.Degree() else knots).append(b.Knot(i))
    c = _Curve(kind, a, first, last, np.zeros((0, 3)), tuple(breaks), tuple(knots))
    c.points = np.array([c.motion(float(t))[0] for t in first + (last - first) * _SPOTS])
    return c


def read_cad(path: str | FilePath) -> CadFile:
    """Přečte křivky a hrany souboru a najde roviny, ve kterých leží."""
    path = FilePath(path)
    if path.suffix.lower() not in SUFFIXES:
        raise CadError(tr("Soubor {name} není STEP ani IGES.", name=path.name))
    try:
        with open(path, "rb"):
            pass
    except OSError:
        raise CadError(tr("Soubor {name} nejde otevřít.", name=path.name)) from None
    shape = _load(path)
    from OCP.BRep import BRep_Tool
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_WIRE
    from OCP.TopExp import TopExp_Explorer
    from OCP.TopoDS import TopoDS

    def parts(root, kind) -> Iterator:
        walk = TopExp_Explorer(root, kind)
        while walk.More():
            yield walk.Current()
            walk.Next()
    curves: list[_Curve] = []
    index: dict[int, list[tuple[object, int | None]]] = {}

    def number(edge) -> int | None:
        same = index.setdefault(hash(edge), [])
        for known, i in same:
            if known.IsSame(edge):
                return i
        e = TopoDS.Edge(edge)
        c = None if BRep_Tool.Degenerated_s(e) else _curve(e)
        same.append((edge, len(curves) if c else None))
        if c:
            curves.append(c)
        return same[-1][1]
    groups: list[tuple[str, list[int]]] = []
    if not shape.IsNull():
        for word, kind in (("face", TopAbs_FACE), ("wire", TopAbs_WIRE)):
            for item in parts(shape, kind):
                members = list(dict.fromkeys(i for e in parts(item, TopAbs_EDGE)
                                             if (i := number(e)) is not None))
                if members:
                    groups.append((word, members))
        for e in parts(shape, TopAbs_EDGE):
            number(e)
    if not curves:
        raise CadError(tr("V souboru {name} nejsou žádné křivky ani hrany.", name=path.name))
    planes = _planes(curves, [m for word, m in groups if word == "face"])
    if not planes:
        raise CadError(tr("Křivky v souboru {name} neleží v žádné rovině.", name=path.name))
    return CadFile(path.name, curves, groups, planes)
