"""Řez konečněprvkovým modelem: ze skořepin sítě stěn, z prutů díly.

Uzel ležící přesně v rovině patří její kladné straně. Rovina položená do uzlů tak protne každou skořepinu
jednou, a to prvky na záporné straně.
"""
from __future__ import annotations

import math
import re
from collections.abc import Collection, Iterable
from dataclasses import dataclass, field, replace
from functools import cached_property

import numpy as np
from shapely.geometry import Polygon

from ..calc.torsion import FAILURES, TorsionError, by_area
from ..geometry.curves import Pt, Transform
from ..i18n import tr
from .document import LINE, NET, OUTLINE, Document, Net, Node, Outline, Part, Placement, Wall
from .expr import ExprError, evaluate, is_valid_name
from .fem import NONE, FemModel, Profile, Property, Shells
from .resolve import build_local
from .shapes import BuiltShape, ShapeError

STEEP = math.sin(math.radians(60))   # prvek skloněný k rovině víc už se neřeže
SAME_T = 1e-9

Key = tuple[int, int]


@dataclass(frozen=True)
class CutPlane:
    """Rovina s jednotkovou normálou; ``across`` je v průřezu vodorovně a ``up`` svisle."""
    normal: np.ndarray
    offset: float
    across: np.ndarray
    up: np.ndarray

    def flat(self, p: np.ndarray) -> Pt:
        return float(p @ self.across), float(p @ self.up)


@dataclass(frozen=True)
class CutWall:
    """Proříznutá skořepina. Kladné ``off`` je po levé straně od ``a`` k ``b``, tedy po normále prvku."""
    a: Key
    b: Key
    t: float
    off: float
    prop: int
    own: bool                                    # tloušťka je z prvku, ne z vlastnosti


@dataclass(frozen=True)
class CutBar:
    prop: int
    profile: Profile
    shape: BuiltShape
    transform: Transform                         # místní osy tvaru → řez


@dataclass(frozen=True)
class Missed:
    """Protnuté prvky, které se nepřevzaly."""
    label: str
    count: int
    reason: str


@dataclass
class Cut:
    model: FemModel
    nodes: dict[Key, Pt] = field(default_factory=dict)
    walls: list[CutWall] = field(default_factory=list)
    bars: list[CutBar] = field(default_factory=list)
    missed: list[Missed] = field(default_factory=list)
    tilt: float = 0.0                            # největší sklon převzatých prvků [°]
    on_nodes: bool = False                       # rovina prochází uzly protnutých prvků

    @cached_property
    def used(self) -> list[int]:
        """Vlastnosti, které řez protnul, v pořadí ze souboru."""
        return sorted({w.prop for w in self.walls} | {b.prop for b in self.bars})

    def length(self, prop: int) -> float:
        return sum(math.dist(self.nodes[w.a], self.nodes[w.b]) for w in self.walls if w.prop == prop)

    def pieces(self, chosen: Collection[int]) -> list[list[CutWall]]:
        """Stěny vybraných vlastností rozdělené na souvislé kusy, největší první."""
        leader: dict[Key, Key] = {}

        def find(k: Key) -> Key:
            while leader.setdefault(k, k) != k:
                leader[k] = k = leader[leader[k]]
            return k
        walls = [w for w in self.walls if w.prop in chosen]
        for w in walls:
            leader[find(w.b)] = find(w.a)
        out: dict[Key, list[CutWall]] = {}
        for w in walls:
            out.setdefault(find(w.a), []).append(w)
        return sorted(out.values(), key=len, reverse=True)


# ── řez skořepinami ─────────────────────────────────────────────────────────

Face = tuple[list[int], list[float], int, dict[int, np.ndarray]]


def _faces(block: Shells, hit: np.ndarray, points: np.ndarray, first: int) -> Iterable[Face]:
    """Plošky protnutých prvků; prvky s uzly na hranách se dělí na menší. ``first`` čísluje jejich středy."""
    corners = block.t.shape[1]
    for e in np.nonzero(hit)[0]:
        ids, t = [int(i) for i in block.nodes[e]], [float(x) for x in block.t[e]]
        mids = ids[corners:]
        if not mids or NONE in mids:
            yield ids[:corners], t, int(e), {}
            continue
        half = [(t[i] + t[(i + 1) % corners]) / 2 for i in range(corners)]
        if corners == 3:
            for i in range(3):
                yield [ids[i], mids[i], mids[i - 1]], [t[i], half[i], half[i - 1]], int(e), {}
            yield mids, half, int(e), {}
            continue
        # střed z tvarových funkcí osmiuzlového prvku; záporné číslo je jen jeho
        center = points[mids].sum(axis=0) / 2 - points[ids[:4]].sum(axis=0) / 4
        name = -2 - first - int(e)
        for i in range(4):
            thick = [t[i], half[i], sum(t) / 4, half[i - 1]]
            yield [ids[i], mids[i], name, mids[i - 1]], thick, int(e), {name: center}


class _Cutter:
    def __init__(self, model: FemModel, plane: CutPlane):
        self.model, self.plane, self.cut = model, plane, Cut(model)
        distance = model.points @ plane.normal - plane.offset
        self.size = float(np.abs(distance).max()) if len(distance) else 1.0
        self.d = np.where(np.abs(distance) < 1e-9 * max(self.size, 1.0), 0.0, distance)
        self.below = self.d < 0
        self.lost: dict[tuple[str, str], set[tuple[int, int]]] = {}
        self.same: dict[Key, Key] = {}

    def _miss(self, prop: Property | str, reason: str, element: tuple[int, int]) -> None:
        label = prop if isinstance(prop, str) else prop.title
        self.lost.setdefault((label, reason), set()).add(element)

    def _crossed(self, nodes: np.ndarray) -> np.ndarray:
        """Které prvky mají uzly na obou stranách."""
        known = nodes != NONE
        low = (self.below[nodes] & known).any(axis=1)
        return low & (~self.below[nodes] & known).any(axis=1)

    def _alias(self, k: Key) -> Key:
        while k in self.same:
            k = self.same[k]
        return k

    def shells(self) -> None:
        points, plane, first = self.model.points, self.plane, 0
        for number, block in enumerate(self.model.shells):
            hit = self._crossed(block.nodes)
            for ids, t, e, extra in _faces(block, hit, points, first):
                spots = [extra[i] if i in extra else points[i] for i in ids]
                d = [float(p @ plane.normal) - plane.offset if i in extra else float(self.d[i])
                     for i, p in zip(ids, spots, strict=True)]
                found: list[tuple[Key, float]] = []
                for i in range(len(ids)):
                    k = (i + 1) % len(ids)
                    if (d[i] < 0) == (d[k] < 0):
                        continue
                    if d[i] == 0 or d[k] == 0:
                        at = i if d[i] == 0 else k
                        key, p, thick = (ids[at], ids[at]), spots[at], t[at]
                        self.cut.on_nodes = True
                    else:
                        lo, hi = (i, k) if ids[i] < ids[k] else (k, i)        # táž hrana dá vždy přesně týž bod
                        s = d[lo] / (d[lo] - d[hi])
                        key, p = (ids[lo], ids[hi]), spots[lo] + s * (spots[hi] - spots[lo])
                        thick = t[lo] + s * (t[hi] - t[lo])
                    self.cut.nodes.setdefault(key, plane.flat(p))
                    found.append((key, thick))
                if len(found) < 2:
                    continue
                n = np.cross(spots[2] - spots[0], spots[3] - spots[1]) if len(ids) == 4 \
                    else np.cross(spots[1] - spots[0], spots[2] - spots[0])
                size = float(np.linalg.norm(n))
                if size > 0:
                    for (a, ta), (b, tb) in zip(found[::2], found[1::2], strict=False):
                        self._wall(a, b, ta, tb, n / size, block, e, number)
            first += len(block.nodes)

    def _wall(self, a: Key, b: Key, ta: float, tb: float, n: np.ndarray, block: Shells, e: int,
              number: int) -> None:
        prop = self.model.properties[block.prop[e]]
        if prop.refused:
            self._miss(prop, prop.refused, (number, e))
            return
        slope = abs(float(n @ self.plane.normal))
        if slope > STEEP:
            self._miss(prop, tr("prvky jsou s rovinou skoro rovnoběžné"), (number, e))
            return
        own = not (math.isnan(ta) and math.isnan(tb))
        usual = prop.t if prop.t is not None else math.nan
        t = sum(usual if math.isnan(x) else x for x in (ta, tb)) / 2
        if not t > 0:
            self._miss(prop, tr("prvky nemají tloušťku"), (number, e))
            return
        (y0, z0), (y1, z1) = self.cut.nodes[a], self.cut.nodes[b]
        if a == b or math.hypot(y1 - y0, z1 - z0) < 1e-9 * max(self.size, 1.0):
            if self._alias(a) != self._alias(b):
                self.same[self._alias(b)] = self._alias(a)
            return
        if -(z1 - z0) * (n @ self.plane.across) + (y1 - y0) * (n @ self.plane.up) < 0:
            a, b = b, a                          # normála prvku je vždy vlevo
        self.cut.tilt = max(self.cut.tilt, math.degrees(math.asin(min(slope, 1.0))))
        off = float(block.shift[e]) + prop.shift + prop.ratio * t
        own = own and (math.isnan(usual) or abs(t - usual) > SAME_T * t)
        self.cut.walls.append(CutWall(a, b, t, off, int(block.prop[e]), own))

    # ── pruty ───────────────────────────────────────────────────────────────

    def bars(self) -> None:
        points, plane = self.model.points, self.plane
        shapes: dict[Profile, tuple[BuiltShape, Pt] | str] = {}
        for number, block in enumerate(self.model.bars):
            for e in np.nonzero(self._crossed(block.ends))[0]:
                prop, who = self.model.properties[block.prop[e]], (-1 - number, int(e))
                a, b = block.ends[e]
                p, q = points[a] + block.offsets[e][0], points[b] + block.offsets[e][1]
                x = q - p
                length = float(np.linalg.norm(x))
                if prop.refused or prop.profile is None:
                    self._miss(prop, prop.refused, who)
                    continue
                along = abs(float(x @ plane.normal)) / length if length else 0.0
                if along < math.sqrt(1 - STEEP**2):
                    self._miss(prop, tr("prvky jsou s rovinou skoro rovnoběžné"), who)
                    continue
                self.cut.on_nodes |= bool(self.d[a] == 0 or self.d[b] == 0)
                s = float((plane.offset - p @ plane.normal) / (x @ plane.normal))
                s = min(max(s, 0.0), 1.0)        # odsazené konce smějí rovinu těsně minout
                try:
                    profile = prop.profile(s)
                    key = replace(profile, dims=tuple(profile.dims.items()))           # type: ignore[arg-type]
                    if key not in shapes:
                        shapes[key] = built_profile(profile)
                except (ShapeError, ValueError) as error:
                    self._miss(prop, str(error), who)
                    continue
                shape, axis = shapes[key]
                h = self._first_axis(x / length, block.up[e], block.across, profile)
                if h is None:
                    self._miss(prop, tr("směr průřezu není určený"), who)
                    continue
                tf = self._placed(profile, axis, p + s * x, h, np.cross(x / length, h) if block.across
                                  else np.cross(h, x / length))
                self.cut.tilt = max(self.cut.tilt, math.degrees(math.acos(min(along, 1.0))))
                self.cut.bars.append(CutBar(int(block.prop[e]), profile, shape, tf))

    @staticmethod
    def _first_axis(x: np.ndarray, up: np.ndarray, across: bool, profile: Profile) -> np.ndarray | None:
        """Vodorovná osa průřezu. ``up`` leží u Nastranu v rovině osy ``y``, u Abaqusu je to přibližná osa 1."""
        side = up - (up @ x) * x if across else np.cross(x, up)
        size = float(np.linalg.norm(side))
        if size < 1e-6 * max(float(np.linalg.norm(up)), 1e-30) or size == 0:
            if profile.kind not in ("circle", "tube"):
                return None
            side = np.cross(x, np.eye(3)[int(np.argmin(np.abs(x)))])
            size = float(np.linalg.norm(side))
        return side / size

    def _placed(self, profile: Profile, axis: Pt, at: np.ndarray, h: np.ndarray, v: np.ndarray) -> Transform:
        """Poloha průřezu. ``h`` a ``v`` jsou jeho vodorovná a svislá osa v prostoru."""
        (hy, hz), (vy, vz) = self.plane.flat(h), self.plane.flat(v)
        mirror = hy * vz - hz * vy < 0
        if math.hypot(hy, hz) >= math.hypot(vy, vz):
            angle = math.atan2(-hz, -hy) if mirror else math.atan2(hz, hy)
        else:
            angle = math.atan2(-vy, vz)
        y, z = self.plane.flat(at)
        own = Transform(profile.turn * math.pi / 2).then(Transform(0.0, -axis[0], -axis[1]))
        return own.then(Transform(angle, y, z, mirror))

    # ── ostatní ─────────────────────────────────────────────────────────────

    def others(self) -> None:
        for block in self.model.others:
            n = int(self._crossed(block.nodes).sum())
            if n:
                self.cut.missed.append(Missed(block.label, n, tr("tento druh prvku řez nepřebírá")))

    def finish(self) -> Cut:
        if self.same:
            self.cut.walls = [replace(w, a=self._alias(w.a), b=self._alias(w.b)) for w in self.cut.walls]
        self.cut.missed += [Missed(label, len(rows), why) for (label, why), rows in self.lost.items()]
        return self.cut


def cut(model: FemModel, plane: CutPlane) -> Cut:
    work = _Cutter(model, plane)
    work.shells()
    work.bars()
    work.others()
    return work.finish()


# ── průřezy prutů ───────────────────────────────────────────────────────────

def _text(value: float) -> str:
    value = round(value, 6)
    return f"{value:.6f}".rstrip("0").rstrip(".") if value else "0"


def _profile_part(profile: Profile) -> Part:
    """Díl s tvarem průřezu, zatím bez jména a polohy."""
    part = Part("", "", profile.kind, {k: _text(v) for k, v in profile.dims.items()})
    rows = [[(_text(y), _text(z)) for y, z in loop] for loop in profile.loops]
    if profile.kind in (OUTLINE, LINE):
        count = 0
        loops = []
        for row in rows:
            loops.append([Node(f"n{count + i}", f"e{count + i}", y, z) for i, (y, z) in enumerate(row, 1)])
            count += len(row)
        part.outline = Outline(loops, profile.closed)
        if profile.kind == LINE:
            part.dims["t"] = _text(profile.thickness[0])
    elif profile.kind == NET:
        names: dict[tuple[str, str], str] = {}
        ends = [names.setdefault(p, f"n{len(names) + 1}") for p in rows[0]]
        part.net = Net({name: p for p, name in names.items()},
                       [Wall(f"w{i}", a, b, _text(t)) for i, (a, b, t) in
                        enumerate(zip(ends, ends[1:], profile.thickness, strict=False), 1) if t > 0])
    return part


def built_profile(profile: Profile) -> tuple[BuiltShape, Pt]:
    """Tvar průřezu a místo osy prutu, obojí v osách průřezu po natočení ``turn``."""
    shape, _ = build_local(_profile_part(profile), {})
    if isinstance(profile.axis, tuple):
        return shape, profile.axis
    turn = Transform(profile.turn * math.pi / 2)
    y, z = shape.moments.centroid
    if profile.axis == "shear":
        dy, dz = _shear_center(shape.polygon)
        y, z = y + dy, z + dz
    return shape, turn.apply((y, z))


def _shear_center(polygon: Polygon) -> Pt:
    """Střed smyku od těžiště."""
    try:
        body, _ = by_area(polygon)
    except (*FAILURES, TorsionError):
        raise ShapeError(tr("Střed smyku průřezu se nepodařilo spočítat.")) from None
    y0, z0, y1, z1 = polygon.bounds
    noise = 1e-4 * max(y1 - y0, z1 - z0)         # u souměrného průřezu má zůstat přesná nula
    return tuple(v if abs(v) > noise else 0.0 for v in (body.y_sc, body.z_sc))       # type: ignore[return-value]


# ── vložení do průřezu ──────────────────────────────────────────────────────

def _parameter(doc: Document, prop: Property, value: str) -> str:
    """Parametr s tloušťkou vlastnosti; stejný už založený se použije znovu."""
    stem = re.sub(r"\W+", "_", prop.key).strip("_") or "x"
    base = f"t{stem}" if stem[:1].isdigit() else f"t_{stem}"
    if not is_valid_name(base):
        base = "t_x"
    name, n = base, 1
    while name in doc.parameters:
        try:
            if evaluate(doc.parameters[name], {}) == evaluate(value, {}):
                return name
        except ExprError:
            pass
        n += 1
        name = f"{base}_{n}"
    doc.parameters[name] = value
    return name


def _net_part(doc: Document, found: Cut, walls: list[CutWall], tf: Transform) -> Part:
    properties = found.model.properties
    names: dict[Key, str] = {}
    net = Net()
    lengths: dict[int, float] = {}

    def node(k: Key) -> str:
        if k not in names:
            names[k] = f"n{len(names) + 1}"
            y, z = found.nodes[k]
            y, z = tf.apply((y, z))
            net.nodes[names[k]] = _text(y), _text(z)
        return names[k]
    for i, w in enumerate(walls, 1):
        prop = properties[w.prop]
        t = _text(w.t) if w.own else _parameter(doc, prop, _text(w.t))
        off = w.off * (-1 if tf.mirror else 1)
        text = _text(off)
        if not w.own and abs(abs(w.off) - w.t / 2) < 1e-6 * w.t:
            text = f"{'-' if off < 0 else ''}{t}/2"
        net.walls.append(Wall(f"w{i}", node(w.a), node(w.b), t, text))
        lengths[w.prop] = lengths.get(w.prop, 0.0) + math.dist(found.nodes[w.a], found.nodes[w.b])
    main = properties[max(lengths, key=lambda k: lengths[k])]
    name = doc.new_name(main.name or main.label)
    return Part(doc.new_id(), name, NET, placement=Placement(ref="origin"), net=net)


def to_parts(doc: Document, found: Cut, chosen: Collection[int], tf: Transform | None = None) -> list[str]:
    """Vloží vybrané vlastnosti jako díly, otočené a posunuté o ``tf``. Model musí být v mm."""
    tf = tf or Transform()
    added = []
    for walls in found.pieces(chosen):
        part = _net_part(doc, found, walls, tf)
        doc.parts[part.id] = part
        added.append(part.id)
    for bar in found.bars:
        if bar.prop not in chosen:
            continue
        prop, place = found.model.properties[bar.prop], bar.transform.then(tf)
        y, z = place.apply(bar.shape.moments.centroid)
        part = _profile_part(bar.profile)
        part.id, part.name = doc.new_id(), doc.new_name(prop.name or prop.label)
        angle = math.remainder(math.degrees(place.angle), 360.0)
        part.placement = Placement(d1=_text(y), d2=_text(z), angle=_text(angle), mirror=place.mirror)
        doc.parts[part.id] = part
        added.append(part.id)
    return added
