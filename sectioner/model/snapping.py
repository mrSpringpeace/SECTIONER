"""Přichytávání při tažení: z pohybu myši určí novou polohu a kotvu dílu. Bez Qt."""
from __future__ import annotations

import math
from collections.abc import Collection
from dataclasses import dataclass, replace
from typing import Literal

from ..geometry.curves import Curved, Edge, Line, Pt
from .document import Document, GeomRef, Placement, part_of, ref_to
from .edit import all_dependents, free_parts, move_by, rebase
from .expr import format_number, is_plain_number
from .resolve import Resolved

PARALLEL = math.radians(1.0)     # do tohoto úhlu se hrany při přiložení srovnají


@dataclass(frozen=True)
class Grab:
    """Za co je díl chycený: za jmenovaný bod, nebo (``point`` je None) za plochu."""
    part: str
    start: Pt
    point: str | None = None


@dataclass(frozen=True)
class Snap:
    """Nalezené přichycení; ``guide`` jsou body k vyznačení na plátně."""
    kind: Literal["point", "edge_edge", "edge", "grid"]
    placement: Placement
    guide: tuple[Pt, ...] = ()
    target: GeomRef | None = None


@dataclass(frozen=True)
class SnapOptions:
    reach: float                 # dosah v mm, odpovídá stálému počtu obrazových bodů
    grid: float = 0.0            # 0 = bez mřížky
    tidy: float = 0.0            # zaokrouhlení volně tažených vzdáleností
    targets: bool = True         # nabízet body a hrany jiných dílů


def _round(value: float, step: float) -> float:
    return round(value / step) * step if step > 0 else value


def is_locked(p: Placement) -> bool:
    """Polohu danou výrazem tažení nemění ani nepřekotví."""
    return not all(map(is_plain_number, (p.d1, p.d2, p.angle)))


def _along(e: Edge) -> Pt:
    return e.frame("mid", 0.0).along


def _point_snap(doc: Document, res: Resolved, grab: Grab, goal: Pt, others: list[str],
                reach: float) -> Snap | None:
    best, found, bodies = reach, None, res.bodies
    if math.dist(goal, (0.0, 0.0)) <= best:
        best, found = math.dist(goal, (0.0, 0.0)), (None, (0.0, 0.0))
    for pid in others:
        for name, pt in bodies[pid].points.items():
            d = math.dist(goal, pt)
            if d < best - 1e-9:
                best, found = d, (ref_to(pid, name), pt)
    if found is None:
        return None
    ref, at = found
    changes = {"kind": "point", "target": ref} if ref else {"kind": "origin", "target": None}
    p = rebase(doc, res, grab.part, ref=grab.point, relative_angle=False, **changes)
    return Snap("point", replace(p, d1="0", d2="0"), (at,), ref)


def _edge_snap(doc: Document, res: Resolved, grab: Grab, goal: Pt, others: list[str],
               o: SnapOptions) -> Snap | None:
    best, found, bodies = o.reach, None, res.bodies
    for pid in others:
        for name, e in bodies[pid].edges.items():
            if e.length < 1e-9:
                continue
            d1, d2 = e.project(goal, "mid")
            if abs(d2) < best and abs(d1) <= e.length / 2 + 1e-9:
                best, found = abs(d2), (ref_to(pid, name), e, d1)
    if found is None:
        return None
    ref, e, d1 = found
    d1 = _round(d1, o.tidy)
    if abs(d1) > e.length / 2:
        d1 = math.copysign(e.length / 2, d1)
    p = rebase(doc, res, grab.part, ref=grab.point, kind="edge", target=ref, datum="mid",
               relative_angle=True)
    p = replace(p, d1=format_number(d1), d2="0")
    if isinstance(e.seg, Curved):
        # natočení vůči oblouku se měří v místě dotyku, absolutní směr se tažením nemění
        turn = res.parts[grab.part].transform.angle - e.frame("mid", d1).angle
        p.angle = format_number(math.degrees(math.remainder(turn, 2 * math.pi)))
    return Snap("edge", p, (e.a, e.frame("mid", d1).origin, e.b), ref)


def _contact(mine: Edge, host: Edge, delta: Pt, reach: float) -> tuple[float, float, float] | None:
    """Odstup, posun podél a potřebné dotočení, když rovné hrany leží proti sobě."""
    if not (isinstance(mine.seg, Line) and isinstance(host.seg, Line)) or min(mine.length, host.length) < 1e-9:
        return None
    out, facing = mine.frame("mid", 0.0).out, host.frame("mid", 0.0).out
    turn = math.remainder(math.atan2(-facing[1], -facing[0]) - math.atan2(out[1], out[0]), 2 * math.pi)
    if abs(turn) > PARALLEL:
        return None
    d1, d2 = host.project((mine.mid[0] + delta[0], mine.mid[1] + delta[1]), "mid")
    overlap = (mine.length + host.length) / 2 - abs(d1)
    if abs(d2) > reach or overlap < min(reach, mine.length / 2, host.length / 2):
        return None
    return d2, d1, turn


def _align(mine: Edge, host: Edge, d1: float, turn: float, o: SnapOptions) -> tuple[str, str, float]:
    """Vztažný konec, konec cílové hrany a vzdálenost; konce a středy se samy srovnají."""
    same = 1.0 if _dot(_along(mine), _along(host)) > 0 else -1.0
    half, room = mine.length / 2 * same, host.length / 2
    ends = {"a": d1 - half, "mid": d1, "b": d1 + half}
    datums = {"a": -room, "mid": 0.0, "b": room}
    if host.mirrored:
        datums = {"a": room, "mid": 0.0, "b": -room}
    if mine.mirrored:
        ends = {"a": d1 + half, "mid": d1, "b": d1 - half}
    gap, ref, datum = min((abs(ends[r] - datums[d]) + (0.0 if r == d == "mid" else 1e-6), r, d)
                          for r in ends for d in datums if (r == "mid") == (d == "mid"))
    if gap <= o.reach:
        return ref, datum, 0.0
    return "mid", "mid", _round(d1, o.tidy)


def _dot(a: Pt, b: Pt) -> float:
    return a[0] * b[0] + a[1] * b[1]


def _edge_to_edge(doc: Document, res: Resolved, grab: Grab, delta: Pt, others: list[str],
                  o: SnapOptions) -> Snap | None:
    best, found, bodies = math.inf, None, res.bodies
    edges = res.parts[grab.part].edges
    points = [p for e in edges.values() for p in (e.a, e.b)]
    if not points:
        return None
    y0, z0 = (min(c) + d for c, d in zip(zip(*points, strict=True), delta, strict=True))
    y1, z1 = (max(c) + d for c, d in zip(zip(*points, strict=True), delta, strict=True))
    near = o.reach + PARALLEL * math.hypot(y1 - y0, z1 - z0)      # dál hrana dosednout nemůže
    y0, z0, y1, z1 = y0 - near, z0 - near, y1 + near, z1 + near
    for pid in others:
        for host_name, host in bodies[pid].edges.items():
            a, b = host.a, host.b
            if max(a[0], b[0]) < y0 or min(a[0], b[0]) > y1 or max(a[1], b[1]) < z0 or min(a[1], b[1]) > z1:
                continue
            for name, mine in edges.items():
                hit = _contact(mine, host, delta, o.reach)
                if hit and abs(hit[0]) < best - 1e-9:
                    best, found = abs(hit[0]), (ref_to(pid, host_name), host, name, mine, hit)
    if found is None:
        return None
    ref, host, name, mine, (_, d1, turn) = found
    end, datum, d1 = _align(mine, host, d1, turn, o)
    p = rebase(doc, res, grab.part, ref=f"{name}.{end}", kind="edge", target=ref, datum=datum,
               relative_angle=True)
    angle = res.parts[grab.part].transform.angle + turn - host.frame("mid", 0.0).angle
    p = replace(p, d1=format_number(d1), d2="0",
                angle=format_number(round(math.degrees(math.remainder(angle, 2 * math.pi)), 9)))
    return Snap("edge_edge", p, (host.a, host.b), ref)


def _slide(doc: Document, res: Resolved, grab: Grab, delta: Pt, o: SnapOptions) -> Placement:
    """Posun v rámci stávající kotvy se zaokrouhlenými vzdálenostmi."""
    old = doc.parts[grab.part].placement
    p = move_by(doc, res, grab.part, *delta)
    step = o.grid if o.grid and old.kind == "origin" else o.tidy
    for key in ("d1", "d2"):
        text = getattr(p, key)
        if text != getattr(old, key) and is_plain_number(text):
            setattr(p, key, format_number(_round(float(text.replace(",", ".")), step)))
    if old.kind == "edge" and is_plain_number(old.d2) and is_plain_number(p.d2):
        # díl se od své hrany odtrhne až při zřetelném pohybu
        if abs(float(p.d2.replace(",", ".")) - float(old.d2.replace(",", "."))) <= o.reach:
            p.d2 = old.d2
    return p


def _slide_array(doc: Document, res: Resolved, grab: Grab, pos: Pt, o: SnapOptions) -> Placement | None:
    """Posun řady po její dráze o tolik, o kolik se podél ní pohnul kurzor; None po zřetelném odtržení."""
    p = replace(doc.parts[grab.part].placement)
    track = res.body(p.target).tracks[p.target.name]
    was = track.project(grab.start, p.datum)
    now = track.project(pos, p.datum, was[0])
    if abs(now[1] - was[1]) > o.reach:
        return None
    if is_plain_number(p.d1):
        p.d1 = format_number(_round(float(p.d1.replace(",", ".")) + now[0] - was[0], o.tidy))
    return p


def drag(doc: Document, res: Resolved, grab: Grab, pos: Pt, o: SnapOptions,
         moving: Collection[str] = ()) -> tuple[Placement, Snap | None]:
    """Nová poloha taženého dílu. ``moving`` jsou díly, které se pohybují s ním."""
    delta = (pos[0] - grab.start[0], pos[1] - grab.start[1])
    old = doc.parts[grab.part].placement
    free = free_parts(doc)
    if doc.parts[grab.part].array and old.kind == "edge" and not moving:
        slid = _slide_array(doc, res, grab, pos, o)
        if slid:
            return slid, None
    if not is_locked(old) and o.targets and grab.part not in free:
        # na tom, co se táhne spolu nebo na dílu závisí, kotvit nejde; volný díl se neúčastní
        taboo = free.union(moving, *(all_dependents(doc, i) for i in {grab.part, *moving}))
        others = [i for i in res.bodies if part_of(i) not in taboo]
        if grab.point:
            at = res.parts[grab.part].points[grab.point]
            goal = (at[0] + delta[0], at[1] + delta[1])
            found = (_point_snap(doc, res, grab, goal, others, o.reach)
                     or _edge_snap(doc, res, grab, goal, others, o))
        else:
            found = _edge_to_edge(doc, res, grab, delta, others, o)
        if found:
            return found.placement, found
    if o.grid and old.kind == "origin" and not is_locked(old):
        name = grab.point or old.ref
        at = res.parts[grab.part].points[name]
        goal = (_round(at[0] + delta[0], o.grid), _round(at[1] + delta[1], o.grid))
        p = move_by(doc, res, grab.part, *(g - a if d else 0.0 for g, a, d in zip(goal, at, delta, strict=True)))
        return p, Snap("grid", p, (goal,))
    return _slide(doc, res, grab, delta, o), None
