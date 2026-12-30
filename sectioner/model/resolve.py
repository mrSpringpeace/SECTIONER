"""Ze zadání odvodí skutečné tvary a polohy dílů."""
from __future__ import annotations

import math
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from functools import cached_property, lru_cache

import numpy as np
import shapely
from shapely.geometry import Polygon
from shapely.geometry.base import BaseGeometry

from ..calc.area import Moments
from ..geometry.curves import Chain, Edge, Frame, Pt, Region, Segment, Track, Transform
from ..i18n import tr
from .array import Spread, spread
from .assembly import Assembly
from .document import LINE, NET, OUTLINE, Document, GeomRef, ModelError, Part, Placement, piece_id
from .expr import ExprError, evaluate, names_in
from .net import build_net
from .outline import build_line, build_outline
from .shapes import BuiltShape, ShapeError, build_shape

LIMIT = 1e7          # největší rozměr nebo vzdálenost [mm]
MIN_THICKNESS = 1e-4  # nejmenší střední tloušťka dílu [mm]


@dataclass
class ResolvedPart:
    id: str
    shape: BuiltShape
    transform: Transform
    local_points: dict[str, Pt]

    @cached_property
    def region(self) -> Region:
        return self.shape.region.transformed(self.transform)

    def _placed(self, geom: BaseGeometry) -> BaseGeometry:
        tf = self.transform
        matrix = np.array((tf.direction((1.0, 0.0)), tf.direction((0.0, 1.0))))
        return shapely.transform(geom, lambda pts: pts @ matrix + (tf.dy, tf.dz))

    @cached_property
    def polygon(self) -> Polygon:
        return self._placed(self.shape.polygon)  # type: ignore[return-value]

    @cached_property
    def body(self) -> BaseGeometry:
        """Co se integruje: skutečný tvar, u sítě stěn jednotlivé stěny i s překryvy."""
        return self._placed(self.shape.strips) if self.shape.summed else self.polygon

    @cached_property
    def moments(self) -> Moments:
        return self.shape.moments.transformed(self.transform)

    @cached_property
    def edges(self) -> dict[str, Edge]:
        return {name: e.transformed(self.transform) for name, e in self.shape.edges.items()}

    @cached_property
    def paths(self) -> dict[str, Chain]:
        return {name: c.transformed(self.transform) for name, c in self.shape.paths.items()}

    @property
    def tracks(self) -> dict[str, Track]:
        """Hrany a celé strany, tedy vše, na co jde kotvit a podél čeho měřit."""
        return {**self.edges, **self.paths}

    @cached_property
    def walls(self) -> list[tuple[Segment, float]]:
        return [(s.transformed(self.transform), t) for s, t in self.shape.walls]

    @cached_property
    def points(self) -> dict[str, Pt]:
        return {name: self.transform.apply(p) for name, p in self.local_points.items()}


@dataclass
class Resolved:
    values: dict[str, float] = field(default_factory=dict)
    parts: dict[str, ResolvedPart] = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)   # díl, operace nebo „param:jméno“ → důvod
    copies: dict[str, ResolvedPart] = field(default_factory=dict)    # další kusy řad, <díl>#<číslo>
    spreads: dict[str, Spread] = field(default_factory=dict)         # rozmístění kusů po dílech
    assembly: Assembly = None  # type: ignore[assignment]

    @property
    def bodies(self) -> dict[str, ResolvedPart]:
        """Všechny díly i s dalšími kusy řad."""
        out: dict[str, ResolvedPart] = {}
        for pid, part in self.parts.items():
            out[pid] = part
            for n in self.spreads[pid].offsets if pid in self.spreads else ():
                out[piece_id(pid, n)] = self.copies[piece_id(pid, n)]
        return out

    def body(self, ref: GeomRef) -> ResolvedPart | None:
        """Díl nebo kus řady, na který odkaz ukazuje."""
        return self.copies.get(piece_id(ref.part, ref.instance)) if ref.instance else self.parts.get(ref.part)


@lru_cache(maxsize=4096)
def _cached_shape(kind: str, dims: tuple[tuple[str, float], ...]) -> BuiltShape:
    return build_shape(kind, dict(dims))


def _order(items: Iterable[str], needs: Callable[[str], Iterable[str]]) -> tuple[list[str], list[list[str]]]:
    """Pořadí, ve kterém je každá položka až po svých předcích, a nalezené kruhy."""
    order: list[str] = []
    loops: list[list[str]] = []
    state: dict[str, int] = {}

    for root in items:
        stack = [(root, iter(needs(root)))] if state.get(root) is None else []
        if stack:
            state[root] = 1
        while stack:
            item, children = stack[-1]
            child = next(children, None)
            if child is None:
                state[item] = 2
                order.append(item)
                stack.pop()
            elif state.get(child) == 1:
                path = [i for i, _ in stack]
                loops.append(path[path.index(child):])
            elif state.get(child) is None:
                state[child] = 1
                stack.append((child, iter(needs(child))))
    return order, loops


def _resolve_parameters(doc: Document, out: Resolved) -> None:
    params = doc.parameters
    order, loops = _order(params, lambda n: sorted(names_in(params[n]) & set(params)))
    for loop in loops:
        for name in loop:
            out.errors[f"param:{name}"] = tr("Parametry se počítají do kruhu: {names}.", names=", ".join(loop))
    for name in order:
        if f"param:{name}" in out.errors:
            continue
        try:
            out.values[name] = evaluate(params[name], out.values)
        except ExprError as e:
            out.errors[f"param:{name}"] = tr("Parametr „{name}“: {why}", name=name, why=e)


def _number(text: str, values: dict[str, float], what: str) -> float:
    try:
        value = evaluate(text, values)
    except ExprError as e:
        raise ModelError(f"{what}: {e}") from None
    if abs(value) > LIMIT:
        raise ModelError(tr("{what}: hodnota je příliš velká.", what=what))
    return value


def build_local(part: Part, values: dict[str, float]) -> tuple[BuiltShape, dict[str, Pt]]:
    """Tvar dílu a jeho body v místních osách."""
    dims = tuple((k, _number(t, values, k)) for k, t in sorted(part.dims.items()) if t.strip())
    if part.kind == OUTLINE:
        shape = build_outline(part.outline, lambda text: _number(text, values, tr("uzel")))
    elif part.kind == LINE:
        shape = build_line(part.outline, part.side, dict(dims).get("t"),
                           lambda text: _number(text, values, tr("uzel")))
    elif part.kind == NET:
        shape = build_net(part.net, lambda text: _number(text, values, tr("stěna")))
    else:
        shape = _cached_shape(part.kind, dims)
    if not shape.moments.A > MIN_THICKNESS / 2 * shape.region.perimeter:
        raise ModelError(tr("Tvar nemá skoro žádnou plochu."))
    points = dict(shape.points)
    for c in part.points:
        if c.base not in points:
            raise ModelError(tr("Bod „{name}“ na dílu není.", name=c.base))
        if c.name in points:
            raise ModelError(tr("Bod „{name}“ už na dílu je.", name=c.name))
        y, z = points[c.base]
        points[c.name] = (y + _number(c.dy, values, c.name), z + _number(c.dz, values, c.name))
    return shape, points


def anchor_frame(doc: Document, out: Resolved, p: Placement, d1: float) -> Frame:
    """Bod a osy, od kterých se měří ``d2`` (u hrany), nebo počátek posunutý o ``d1``."""
    if p.kind == "origin" or p.target is None:
        return Frame((d1, 0.0), (1.0, 0.0), (0.0, 1.0))
    target = out.body(p.target)
    if target is None:
        if p.target.part in out.parts:
            raise ModelError(tr("Kus {n} řady „{name}“, na kterém kotví, v řadě není.", n=p.target.instance,
                                name=doc.label(p.target.part)))
        if p.target.part in doc.parts:
            raise ModelError(tr("Díl „{name}“, na kterém kotví, má chybu.", name=doc.label(p.target.part)))
        raise ModelError(tr("Díl, na kterém kotví, neexistuje."))
    known = target.points if p.kind == "point" else target.tracks
    if p.target.name not in known:
        raise ModelError(tr("Na dílu „{part}“ není „{name}“.", part=doc.label(target.id), name=p.target.name))
    if p.kind == "point":
        y, z = target.points[p.target.name]
        return Frame((y + d1, z), (1.0, 0.0), (0.0, 1.0))
    return target.tracks[p.target.name].frame(p.datum, d1)


def locate(doc: Document, out: Resolved, part: Part, points: dict[str, Pt], along: float = 0.0) -> Transform:
    """Umístění dílu podle jeho kotvy, na hraně případně o ``along`` dál."""
    p = part.placement
    if p.ref not in points:
        raise ModelError(tr("Bod „{name}“ na dílu není.", name=p.ref))
    frame = anchor_frame(doc, out, p, _number(p.d1, out.values, tr("poloha")) + along)
    goal = frame.point(_number(p.d2, out.values, tr("poloha")))
    angle = math.radians(_number(p.angle, out.values, tr("úhel")))
    if p.kind == "edge" and p.relative_angle:
        angle += frame.angle
    turned = Transform(angle, mirror=p.mirror).direction(points[p.ref])
    return Transform(angle, goal[0] - turned[0], goal[1] - turned[1], p.mirror)


def place_pieces(doc: Document, out: Resolved, first: ResolvedPart) -> None:
    """Doplní další kusy řady podle polohy prvního."""
    part = doc.parts[first.id]
    for n in out.spreads.pop(first.id, Spread({})).offsets:
        out.copies.pop(piece_id(first.id, n), None)
    if part.array is None:
        return
    p, run, track = part.placement, None, None
    if p.kind == "edge" and p.target:
        anchor_frame(doc, out, p, 0.0)           # ohlásí chybějící cíl
        track = out.body(p.target).tracks[p.target.name]
        run = track.run(p.datum, _number(p.d1, out.values, tr("poloha")))

    def number(text: str, what: str) -> float:
        return _number(text, out.values, what)
    found = spread(part.array, number, run, bool(track and track.closed), track.length if track else 0.0)
    turn = 0.0 if track else math.radians(number(part.array.direction, tr("směr řady")))
    for n, offset in found.offsets.items():
        if track:
            tf = locate(doc, out, part, first.local_points, found.sign * offset)
        else:
            tf = first.transform.then(Transform(0.0, offset * math.cos(turn), offset * math.sin(turn)))
        out.copies[piece_id(first.id, n)] = replace(first, id=piece_id(first.id, n), transform=tf)
    out.spreads[first.id] = found


def part_order(doc: Document) -> tuple[list[str], list[list[str]]]:
    def needs(pid: str) -> list[str]:
        p = doc.parts[pid].placement
        return [p.target.part] if p.kind != "origin" and p.target and p.target.part in doc.parts else []
    return _order(doc.parts, needs)


def _check_operations(doc: Document, out: Resolved) -> None:
    ops = doc.operations

    def needs(oid: str) -> list[str]:
        return [i for i in (ops[oid].target, *ops[oid].tools) if i in ops]
    order, loops = _order(ops, needs)
    for loop in loops:
        for oid in loop:
            out.errors[oid] = tr("Operace na sebe odkazují do kruhu.")
    owner: dict[str, str] = {}
    for oid in order:
        op = ops[oid]
        for item in (op.target, *op.tools):
            if item in out.errors or (item not in out.parts and item not in ops):
                out.errors.setdefault(oid, tr("Díl „{name}“ použitý v operaci má chybu.", name=doc.label(item)))
            elif item in owner:
                out.errors.setdefault(oid, tr("Díl „{name}“ je použitý ve více operacích.", name=doc.label(item)))
            owner[item] = oid
        if not op.tools:
            out.errors.setdefault(oid, tr("Operace nemá s čím pracovat."))
    out.assembly = Assembly(doc, out)
    for oid in order:
        if oid not in out.errors and out.assembly.geometry(oid).is_empty:
            out.errors[oid] = tr("Po operaci nezbyl žádný materiál.")


def resolve(doc: Document) -> Resolved:
    out = Resolved()
    _resolve_parameters(doc, out)
    order, loops = part_order(doc)
    for loop in loops:
        names = ", ".join(doc.label(i) for i in loop)
        for pid in loop:
            out.errors[pid] = tr("Díly jsou ukotvené do kruhu: {names}.", names=names)
    built: dict[str, ResolvedPart] = {}
    for pid in order:
        if pid in out.errors:
            continue
        part = doc.parts[pid]
        try:
            shape, points = build_local(part, out.values)
            out.parts[pid] = ResolvedPart(pid, shape, locate(doc, out, part, points), points)
            place_pieces(doc, out, out.parts[pid])
            built[pid] = out.parts[pid]
        except (ModelError, ShapeError) as e:
            out.errors[pid] = str(e)
        except ArithmeticError:
            out.errors[pid] = tr("Tvar nejde s těmito rozměry spočítat.")
        if pid in out.errors:
            out.parts.pop(pid, None)             # na dílu s vadnou řadou se nekotví
    out.parts = {pid: built[pid] for pid in doc.parts if pid in built}
    _check_operations(doc, out)
    return out
