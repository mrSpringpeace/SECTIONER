"""Úpravy volného obrysu po uzlech."""
from __future__ import annotations

import math
from copy import deepcopy

from ..geometry.curves import Arc, Ellipse, Pt
from ..i18n import tr
from .document import ArcSpec, Document, ModelError, Node, Outline
from .edit import rebase, replace_outline
from .expr import format_number, is_plain_number
from .resolve import Resolved, build_local
from .shapes import ShapeError


def coordinate(value: float) -> str:
    """Souřadnice zaokrouhlená na nanometry, aby v textu nebyl šum z převodů."""
    return format_number(round(value, 6))


def _via(p: Pt) -> ArcSpec:
    return ArcSpec(via=(coordinate(p[0]), coordinate(p[1])))


def _fresh(prefix: str, outline: Outline) -> str:
    used = {name for loop in outline.loops for n in loop for name in (n.id, n.edge)}
    return next(f"{prefix}{i}" for i in range(1, len(used) + 2) if f"{prefix}{i}" not in used)


def make_loop(points: list[tuple[Pt, Pt | None]], base: Outline | None = None, closed: bool = True) -> Outline:
    """Obrys z bodů ``(uzel, bod oblouku do něj)``; k ``base`` přidá další smyčku."""
    outline = deepcopy(base) if base else Outline(closed=closed)
    loop: list[Node] = []
    outline.loops.append(loop)
    for (y, z), via in points:
        node = Node(_fresh("n", outline), _fresh("e", outline), coordinate(y), coordinate(z), via and _via(via))
        loop.append(node)
    return outline


def find_node(outline: Outline, node_id: str) -> tuple[list[Node], int]:
    for loop in outline.loops:
        for i, n in enumerate(loop):
            if n.id == node_id:
                return loop, i
    raise ModelError(tr("Uzel v obrysu není."))


def move_node(doc: Document, resolved: Resolved, part_id: str, node_id: str, local: Pt) -> None:
    """Přesune uzel. Souřadnici danou výrazem nechá být, ostatní uzly zůstanou na místě."""
    loop, i = find_node(doc.parts[part_id].outline, node_id)
    if is_plain_number(loop[i].y):
        loop[i].y = coordinate(local[0])
    if is_plain_number(loop[i].z):
        loop[i].z = coordinate(local[1])
    part = doc.parts[part_id]
    try:
        ref = build_local(part, resolved.values)[1].get(part.placement.ref)
    except (ShapeError, ModelError):
        return                              # chybu ohlásí vyhodnocení celého průřezu
    if ref is None or math.dist(ref, resolved.parts[part_id].local_points[part.placement.ref]) > 1e-9:
        part.placement = rebase(doc, resolved, part_id, ref="origin")


def split_edge(doc: Document, resolved: Resolved, part_id: str, edge: str, world: Pt) -> str:
    """Vloží uzel do hrany v místě nejblíž bodu ``world`` a vrátí jeho jméno."""
    built = resolved.parts[part_id]
    outline = deepcopy(doc.parts[part_id].outline)
    loop, i = next((loop, i) for loop in outline.loops for i, n in enumerate(loop) if n.edge == edge)
    first, last = loop[i], loop[(i + 1) % len(loop)]
    seg, local = built.shape.curves[edge], built.transform.inverse().apply(world)
    if math.dist(seg.p, built.shape.points[first.id]) > math.dist(seg.q, built.shape.points[first.id]):
        seg = seg.reversed()
    node = Node(_fresh("n", outline), _fresh("e", outline), "0", "0")
    if isinstance(seg, Arc):
        turn = math.atan2(local[1] - seg.center[1], local[0] - seg.center[0]) - seg.start
        turn = math.remainder(turn - seg.sweep / 2, 2 * math.pi) + seg.sweep / 2
        t = min(max(turn / seg.sweep, 0.01), 0.99)
        at = seg.at(seg.start + seg.sweep * t)
        node.arc = _via(seg.at(seg.start + seg.sweep * t / 2))
        last.arc = _via(seg.at(seg.start + seg.sweep * (1 + t) / 2))
    elif isinstance(seg, Ellipse):
        turn = seg.foot(local, seg.start + seg.sweep / 2, None) - seg.start
        t = min(max(turn / seg.sweep, 0.01), 0.99)
        at = seg.at(seg.start + seg.sweep * t)
        node.arc = deepcopy(last.arc)
    else:
        dy, dz = seg.q[0] - seg.p[0], seg.q[1] - seg.p[1]
        t = ((local[0] - seg.p[0]) * dy + (local[1] - seg.p[1]) * dz) / (dy * dy + dz * dz)
        t = min(max(t, 0.01), 0.99)
        at = (seg.p[0] + dy * t, seg.p[1] + dz * t)
    node.y, node.z = coordinate(at[0]), coordinate(at[1])
    loop.insert(i + 1, node)
    replace_outline(doc, resolved, part_id, outline)
    return node.id


def remove_node(doc: Document, resolved: Resolved, part_id: str, node_id: str) -> None:
    """Smaže uzel. Z díry, které by nezbyla plocha, smaže celou díru."""
    outline = deepcopy(doc.parts[part_id].outline)
    loop, i = find_node(outline, node_id)
    following = loop[(i + 1) % len(loop)]
    if loop[i].arc or following.arc:
        following.arc = None                # dva oblouky ani oblouk s úsečkou nejdou sloučit v jeden
    del loop[i]
    if not outline.closed and len(loop) < 2:
        raise ModelError(tr("Čára potřebuje aspoň dva uzly."))
    if outline.closed and len(loop) < (2 if any(n.arc for n in loop) else 3):
        if loop is outline.loops[0]:
            raise ModelError(tr("Obrys potřebuje aspoň tři uzly."))
        outline.loops = [x for x in outline.loops if x is not loop]
    replace_outline(doc, resolved, part_id, outline)


def bend_edge(doc: Document, resolved: Resolved, part_id: str, edge: str) -> None:
    """Přepne hranu mezi úsečkou a obloukem."""
    outline = deepcopy(doc.parts[part_id].outline)
    loop, i = next((loop, i) for loop in outline.loops for i, n in enumerate(loop) if n.edge == edge)
    last = loop[(i + 1) % len(loop)]
    if last.arc:
        last.arc = None
    else:
        points = resolved.parts[part_id].shape.points
        p, q = points[loop[i].id], points[last.id]
        sign = 1 if loop is outline.loops[0] else -1
        if resolved.parts[part_id].shape.curves[edge].p != p:
            sign = -sign
        # vyklenout ven o pětinu délky
        out = (q[1] - p[1]) * 0.2 * sign, -(q[0] - p[0]) * 0.2 * sign
        last.arc = _via(((p[0] + q[0]) / 2 + out[0], (p[1] + q[1]) / 2 + out[1]))
    replace_outline(doc, resolved, part_id, outline)
