"""Úpravy volného obrysu po uzlech."""
from __future__ import annotations

import math
from collections.abc import Callable, Collection
from copy import deepcopy
from dataclasses import replace

from ..geometry.curves import Arc, Bezier, Ellipse, Pt
from ..geometry.stroke import tangent
from ..i18n import tr
from . import sketch
from .document import ArcSpec, Document, ModelError, Node, Outline
from .edit import rebase, replace_outline
from .expr import evaluate, format_number, is_plain_number
from .outline import evaluate_outline
from .resolve import Resolved, ResolvedPart, build_local
from .shapes import ShapeError
from .sketch import Given, prune, settle, solved


def coordinate(value: float) -> str:
    """Souřadnice zaokrouhlená na nanometry, aby v textu nebyl šum z převodů."""
    return format_number(round(value, 6))


def _via(p: Pt) -> ArcSpec:
    return ArcSpec(via=(coordinate(p[0]), coordinate(p[1])))


def _bez(piece: Bezier) -> ArcSpec:
    _, u, v, _ = piece.control
    return ArcSpec(bez=(coordinate(u[0]), coordinate(u[1]), coordinate(v[0]), coordinate(v[1])))


def handles(outline: Outline) -> dict[str, tuple[str, str]]:
    """Řídicí body splinů: ``<uzel>:<1|2>`` → uzel, u kterého bod leží, a hrana."""
    out = {}
    for loop in outline.loops:
        for i, n in enumerate(loop):
            if n.arc and n.arc.bez:
                out[f"{n.id}:1"], out[f"{n.id}:2"] = (loop[i - 1].id, loop[i - 1].edge), (n.id, loop[i - 1].edge)
    return out


def handle_point(built: ResolvedPart, name: str, edge: str) -> Pt:
    """Poloha řídicího bodu v průřezu."""
    seg = built.shape.curves[edge]
    inner = seg.control[1:3]
    if math.dist(seg.p, built.shape.points[name.partition(":")[0]]) < 1e-9:      # obrys vede proti kreslení
        inner = inner[::-1]
    return built.transform.apply(inner[int(name[-1]) - 1])


def move_handle(doc: Document, resolved: Resolved, part_id: str, name: str, local: Pt) -> None:
    """Přesune řídicí bod splinu. Souřadnici danou výrazem nechá být."""
    loop, i = find_node(doc.parts[part_id].outline, name.partition(":")[0])
    _shift_handle(loop[i], int(name[-1]), local)
    _solve(doc.parts[part_id].outline, resolved)
    _keep_place(doc, resolved, part_id)


def _shift_handle(node: Node, which: int, to: Pt) -> None:
    bez, k = list(node.arc.bez), 2 * which - 2
    for j in (0, 1):
        if is_plain_number(bez[k + j]):
            bez[k + j] = coordinate(to[j])
    node.arc.bez = tuple(bez)


def _fresh(prefix: str, outline: Outline) -> str:
    used = {name for loop in outline.loops for n in loop for name in (n.id, n.edge)}
    return next(f"{prefix}{i}" for i in range(1, len(used) + 2) if f"{prefix}{i}" not in used)


def make_loop(points: list[tuple[Pt, Pt | None]], base: Outline | None = None, closed: bool = True,
              curves: dict[int, Bezier] | None = None) -> Outline:
    """Obrys z bodů ``(uzel, bod oblouku do něj)``; k ``base`` přidá další smyčku.

    ``curves`` jsou spliny podle pořadí uzlu, do kterého vedou.
    """
    outline = deepcopy(base) if base else Outline(closed=closed)
    loop: list[Node] = []
    outline.loops.append(loop)
    for i, ((y, z), via) in enumerate(points):
        arc = _bez(curves[i]) if curves and i in curves else via and _via(via)
        node = Node(_fresh("n", outline), _fresh("e", outline), coordinate(y), coordinate(z), arc)
        loop.append(node)
    return outline


def find_node(outline: Outline, node_id: str) -> tuple[list[Node], int]:
    for loop in outline.loops:
        for i, n in enumerate(loop):
            if n.id == node_id:
                return loop, i
    raise ModelError(tr("Uzel v obrysu není."))


def move_node(doc: Document, resolved: Resolved, part_id: str, node_id: str, local: Pt) -> None:
    """Přesune uzel i s řídicími body u něj. Souřadnici danou výrazem nechá být. Ostatní uzly zůstanou,
    pokud je nevedou kóty a vazby."""
    outline = doc.parts[part_id].outline
    if any(r.kind == "fix" and r.a == node_id for r in outline.rules):
        raise ModelError(tr("Uzel je pevný."))
    if outline.rules:
        _solve(outline, resolved, node_id, local)
        _keep_place(doc, resolved, part_id)
        return
    loop, i = find_node(outline, node_id)
    old, after = resolved.parts[part_id].local_points[node_id], loop[(i + 1) % len(loop)]
    shift = [local[j] - old[j] if is_plain_number(v) else 0.0 for j, v in enumerate((loop[i].y, loop[i].z))]
    for node, which in ((loop[i], 2), (after, 1)):
        if node.arc and node.arc.bez and (outline.closed or node is not loop[0]):
            was = [_value(v, resolved) for v in node.arc.bez[2 * which - 2:2 * which]]
            _shift_handle(node, which, (was[0] + shift[0], was[1] + shift[1]))
    if is_plain_number(loop[i].y):
        loop[i].y = coordinate(local[0])
    if is_plain_number(loop[i].z):
        loop[i].z = coordinate(local[1])
    _keep_place(doc, resolved, part_id)


def _value(text: str, resolved: Resolved) -> float:
    return evaluate(text, resolved.values)


def evaluator(values: dict[str, float]) -> Callable[[Outline], Given]:
    """Vyčíslení obrysu pro práci s vazbami."""
    return lambda outline: evaluate_outline(outline, lambda text: evaluate(text, values))


def _solve(outline: Outline, resolved: Resolved, held: str | None = None, target: Pt = (0.0, 0.0)) -> None:
    """Vyrovná obrys podle kót a vazeb. Uzel ``held`` přitom posune co nejblíž k ``target``."""
    if outline.rules:
        try:
            settle(outline, solved(evaluator(resolved.values)(outline), held, target))
        except ShapeError as e:
            raise ModelError(str(e)) from None


def settle_outlines(doc: Document, resolved: Resolved) -> None:
    """Zapíše polohy, které uzlům určily kóty, aby na ně navázala další úprava."""
    for pid in resolved.parts:
        outline = doc.parts[pid].outline
        if outline and outline.rules:
            settle(outline, solved(evaluator(resolved.values)(outline)))


def add_rule(doc: Document, resolved: Resolved, part_id: str, kind: str, refs: list[str],
             value: str | None = None) -> str:
    """Přidá obrysu kótu nebo vazbu a vrátí její jméno."""
    try:
        rule = sketch.add_rule(doc.parts[part_id].outline, evaluator(resolved.values), kind, refs, value)
    except ShapeError as e:
        raise ModelError(str(e)) from None
    _solve(doc.parts[part_id].outline, resolved)
    _keep_place(doc, resolved, part_id)
    return rule.id


def set_rule_value(doc: Document, resolved: Resolved, part_id: str, rule_id: str, value: str) -> None:
    outline = doc.parts[part_id].outline
    next(r for r in outline.rules if r.id == rule_id).value = value
    _solve(outline, resolved)
    if part_id not in resolved.parts:            # kóty se právě opravují
        return
    _keep_place(doc, resolved, part_id)


def delete_rules(doc: Document, part_id: str, ids: Collection[str]) -> None:
    outline = doc.parts[part_id].outline
    outline.rules = [r for r in outline.rules if r.id not in ids]


def find_rules(doc: Document, resolved: Resolved, part_id: str) -> int:
    """Doplní vazby, které kresba už splňuje, a vrátí jejich počet."""
    outline = doc.parts[part_id].outline
    count = sketch.find_rules(outline, evaluator(resolved.values))
    _solve(outline, resolved)
    _keep_place(doc, resolved, part_id)
    return count


def _keep_place(doc: Document, resolved: Resolved, part_id: str) -> None:
    """Když se změnou obrysu pohnul vztažný bod dílu, polohuje se díl dál za svůj počátek."""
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
    elif isinstance(seg, Bezier):
        t = min(max((seg.foot(local, seg.start, None) - seg.start) / seg.sweep, 0.01), 0.99)
        at = seg.at(seg.start + seg.sweep * t)
        node.arc = _bez(replace(seg, sweep=seg.sweep * t))
        last.arc = _bez(replace(seg, start=seg.start + seg.sweep * t, sweep=seg.sweep * (1 - t)))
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
    prune(outline, [loop[i].edge, loop[i - 1].edge])            # sousední hrana teď vede jinam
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


def curve_edge(doc: Document, resolved: Resolved, part_id: str, edge: str) -> None:
    """Přepne hranu na spline se stejnými tečnami na koncích, spline na úsečku."""
    outline, seg = deepcopy(doc.parts[part_id].outline), resolved.parts[part_id].shape.curves[edge]
    loop, i = next((lp, i) for lp in outline.loops for i, n in enumerate(lp) if n.edge == edge)
    after = loop[(i + 1) % len(loop)]
    if after.arc and after.arc.bez:
        after.arc = None
        replace_outline(doc, resolved, part_id, outline)
        return
    if math.dist(seg.p, resolved.parts[part_id].local_points[loop[i].id]) > 1e-9:    # obrys vede proti kreslení
        seg = seg.reversed()
    reach = seg.length / 3
    (ay, az), (by, bz) = tangent(seg, False), tangent(seg, True)
    after.arc = _bez(Bezier((seg.p, (seg.p[0] + ay * reach, seg.p[1] + az * reach),
                             (seg.q[0] - by * reach, seg.q[1] - bz * reach), seg.q)))
    replace_outline(doc, resolved, part_id, outline)
