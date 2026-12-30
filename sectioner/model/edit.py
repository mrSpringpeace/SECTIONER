"""Úpravy dokumentu, které musí ohlídat vazby mezi díly a parametry."""
from __future__ import annotations

import math
from collections.abc import Collection
from dataclasses import replace

from ..geometry.curves import Bezier, Curved, Edge, Ellipse, Frame, Line, Path, Pt, Segment, Transform
from ..i18n import tr
from .array import explode, turned_direction
from .document import (
    LINE,
    OUTLINE,
    ArcSpec,
    Document,
    GeomRef,
    ModelError,
    Node,
    Outline,
    Placement,
    map_expressions,
    map_part_expressions,
    part_of,
    piece_id,
)
from .expr import ExprError, evaluate, format_number, is_plain_number, is_valid_name, names_in, rename
from .resolve import Resolved, anchor_frame, build_local, locate, part_order, place_pieces, resolve
from .shapes import ShapeError
from .sketch import prune


def _offsets(doc: Document, resolved: Resolved, p: Placement, goal: Pt,
             near: float | None = None) -> tuple[float, float]:
    """Vzdálenosti, se kterými vztažný bod dílu padne do bodu ``goal``; ``near`` viz :meth:`Edge.project`."""
    if p.kind == "edge" and p.target:
        anchor_frame(doc, resolved, p, 0.0)   # ohlásí chybějící cíl
        return resolved.body(p.target).tracks[p.target.name].project(goal, p.datum, near)
    o = anchor_frame(doc, resolved, p, 0.0).origin
    return goal[0] - o[0], goal[1] - o[1]


def _keep(text: str, value: float, values: dict[str, float], period: float = 0.0) -> str:
    """Nechá původní výraz, když pořád dává správnou hodnotu."""
    try:
        diff = evaluate(text, values) - value
    except ExprError:
        return format_number(value)
    if period:
        diff = math.remainder(diff, period)
    return text if abs(diff) < 1e-9 else format_number(value)


def rebase(doc: Document, resolved: Resolved, part_id: str, **changes) -> Placement:
    """Změní vztažný bod nebo cíl a přepočítá vzdálenosti tak, aby se díl nepohnul."""
    old = doc.parts[part_id].placement
    p = replace(old, **changes)
    if p.kind == "origin":
        p.target, p.relative_angle = None, False
    part = resolved.parts[part_id]
    if p.ref not in part.points:
        raise ModelError(tr("Bod „{name}“ na dílu není.", name=p.ref))
    kept = p.kind == "edge" and (p.kind, p.target, p.datum) == (old.kind, old.target, old.datum)
    near = evaluate(old.d1, resolved.values) if kept else None
    d1, d2 = _offsets(doc, resolved, p, part.points[p.ref], near)
    p.d1, p.d2 = _keep(p.d1, d1, resolved.values), _keep(p.d2, d2, resolved.values)
    angle = part.transform.angle
    if p.kind == "edge" and p.relative_angle:
        angle -= anchor_frame(doc, resolved, p, evaluate(p.d1, resolved.values)).angle
    degrees = math.remainder(math.degrees(angle), 360.0)
    p.angle = _keep(p.angle, degrees, resolved.values, 360.0)
    return p


def move_by(doc: Document, resolved: Resolved, part_id: str, dy: float, dz: float) -> Placement:
    """Posune díl v rámci jeho kotvy. Vzdálenost zadaná výrazem se nemění."""
    p = replace(doc.parts[part_id].placement)
    y, z = resolved.parts[part_id].points[p.ref]
    goal, now = (y + dy, z + dz), evaluate(p.d1, resolved.values)
    d1, d2 = _offsets(doc, resolved, p, goal, now if p.kind == "edge" else None)
    if p.kind == "edge" and not is_plain_number(p.d1):
        f = anchor_frame(doc, resolved, p, now)
        d2 = (goal[0] - f.origin[0]) * f.out[0] + (goal[1] - f.origin[1]) * f.out[1]
    if is_plain_number(p.d1):
        p.d1 = _keep(p.d1, d1, resolved.values)
    if is_plain_number(p.d2):
        p.d2 = _keep(p.d2, d2, resolved.values)
    return p


def coordinate_of(doc: Document, resolved: Resolved, part_id: str, n: int) -> Placement:
    """Poloha samostatného dílu v místě kusu ``n`` řady, ve stejné kotvě."""
    p, body = doc.parts[part_id].placement, resolved.copies[piece_id(part_id, n)]
    if p.kind == "edge":
        found = resolved.spreads[part_id]
        return replace(p, d1=format_number(evaluate(p.d1, resolved.values) + found.sign * found.offsets[n]))
    o = anchor_frame(doc, resolved, p, 0.0).origin
    y, z = body.points[p.ref]
    return replace(p, d1=format_number(y - o[0]), d2=format_number(z - o[1]))


def members(doc: Document, item: str) -> list[str]:
    """Díly pod operací i přes další operace, v pořadí; díl zastupuje sám sebe."""
    seen: dict[str, None] = {}
    queue = [item]
    while queue:
        i = queue.pop(0)
        if i not in seen:
            seen[i] = None
            op = doc.operations.get(i)
            queue[:0] = (op.target, *op.tools) if op else ()
    return [i for i in seen if i in doc.parts]


def _reach(doc: Document, now: Resolved, part_id: str, goal: Transform, points: dict[str, Pt]) -> Placement:
    """Poloha v dosavadní kotvě, při které díl padne do ``goal``. Výraz se kvůli ní nepřepíše."""
    old, values = doc.parts[part_id].placement, now.values
    p = replace(old, mirror=goal.mirror)
    near = evaluate(old.d1, values) if p.kind == "edge" else None
    d1, d2 = _offsets(doc, now, p, goal.apply(points[p.ref]), near)
    angle = goal.angle
    if p.kind == "edge" and p.relative_angle:
        angle -= anchor_frame(doc, now, p, d1).angle
    wanted = {"d1": (d1, 0.0), "d2": (d2, 0.0), "angle": (math.remainder(math.degrees(angle), 360.0), 360.0)}
    for key, (value, period) in wanted.items():
        text = getattr(old, key)
        if is_plain_number(text):
            setattr(p, key, _keep(text, value, values, period))
            continue
        diff = evaluate(text, values) - value
        if abs(math.remainder(diff, period) if period else diff) > 1e-7:
            raise ModelError(tr("Celkem nejde takto pohnout, poloha dílu „{name}“ je daná výrazem.",
                                name=doc.label(part_id)))
    return p


def move_rigid(doc: Document, resolved: Resolved, ids: Collection[str], tf: Transform, lead: str = "") -> None:
    """Pohne díly jako jedním tělesem. Kotvy zůstanou, díl ``lead`` už svou novou polohu má."""
    # polohy po pohybu, i dílů nesených celkem
    now = replace(resolved, parts=dict(resolved.parts), copies=dict(resolved.copies),
                  spreads=dict(resolved.spreads))
    for pid in part_order(doc)[0]:
        built = resolved.parts.get(pid)
        if built is None:
            if pid in ids:
                raise ModelError(tr("Díl „{name}“ použitý v operaci má chybu.", name=doc.label(pid)))
            continue
        if pid in ids:
            goal = built.transform.then(tf)
            part = doc.parts[pid]
            if part.array and part.placement.kind == "edge" and part.placement.target.part not in ids:
                raise ModelError(tr("Celkem nejde pohnout, řada „{name}“ v něm drží na dílu mimo něj.",
                                    name=part.name))
            if part.array:
                part.array = turned_direction(part.array, tf)
            if pid != lead:
                doc.parts[pid].placement = _reach(doc, now, pid, goal, built.local_points)
        elif doc.parts[pid].placement.kind != "origin":
            goal = locate(doc, now, doc.parts[pid], built.local_points)
        else:
            continue
        now.parts[pid] = replace(built, transform=goal)
        place_pieces(doc, now, now.parts[pid])


def dependents(doc: Document, part_id: str) -> list[str]:
    """Díly ukotvené přímo na dílu ``part_id``."""
    return [pid for pid, p in doc.parts.items()
            if p.placement.kind != "origin" and p.placement.target and p.placement.target.part == part_id]


def all_dependents(doc: Document, part_id: str) -> set[str]:
    """Díly, které na dílu ``part_id`` závisí přímo i přes jiné díly, včetně něj samého."""
    found, queue = {part_id}, [part_id]
    while queue:
        for pid in dependents(doc, queue.pop()):
            if pid not in found:
                found.add(pid)
                queue.append(pid)
    return found


def carrier(doc: Document, ids: Collection[str]) -> str | None:
    """Díl celku, který svými kotvami nese všechny ostatní; None, když takový není."""
    return next((i for i in ids if set(ids) <= all_dependents(doc, i)), None)


def _release(doc: Document, resolved: Resolved, part_id: str) -> None:
    """Zruší kotvu dílu a nechá ho na místě. Řada bez své hrany se rozpadne na samostatné díly."""
    if doc.parts[part_id].array and doc.parts[part_id].placement.kind == "edge" and part_id in resolved.parts:
        parts, copies = dict(resolved.parts), resolved.copies
        numbers = list(resolved.spreads[part_id].offsets)
        first, *others = explode(doc, resolved, part_id)
        for new, n in zip(others, numbers, strict=True):
            parts[new] = replace(copies[piece_id(part_id, n)], id=new)
        resolved = replace(resolved, parts=parts)
        for new in others:
            doc.parts[new].placement = rebase(doc, resolved, new, kind="origin")
    if part_id in resolved.parts:
        doc.parts[part_id].placement = rebase(doc, resolved, part_id, kind="origin")
    else:
        doc.parts[part_id].placement = replace(doc.parts[part_id].placement, kind="origin", target=None,
                                               relative_angle=False)


def set_free(doc: Document, resolved: Resolved, item: str, on: bool) -> None:
    """Volný pohyb dílu nebo operace. Zapnutí zruší kotvy ven i kotvy cizích dílů na něm."""
    (doc.parts.get(item) or doc.operations[item]).free = on
    if not on:
        return
    inside = set(members(doc, item))
    for pid, part in list(doc.parts.items()):
        p = part.placement
        if p.kind != "origin" and p.target and (pid in inside) != (p.target.part in inside):
            _release(doc, resolved, pid)


def free_parts(doc: Document) -> set[str]:
    """Díly s volným pohybem, i ty pod volnou operací."""
    items = [x.id for x in (*doc.parts.values(), *doc.operations.values()) if x.free]
    return {pid for i in items for pid in members(doc, i)}


def set_placement(doc: Document, part_id: str, placement: Placement) -> None:
    """Nová poloha, i s novou kotvou. Ukotvení mimo volný objekt jeho volný pohyb ukončí."""
    old = doc.parts[part_id].placement
    doc.parts[part_id].placement = placement
    _, loops = part_order(doc)
    if loops:
        doc.parts[part_id].placement = old
        names = ", ".join(doc.label(i) for i in loops[0])
        raise ModelError(tr("Díly jsou ukotvené do kruhu: {names}.", names=names))
    if placement.kind != "origin" and placement.target:
        for item in (*doc.parts.values(), *doc.operations.values()):
            if item.free:
                inside = members(doc, item.id)
                item.free = part_id not in inside or placement.target.part in inside


def delete_part(doc: Document, resolved: Resolved, part_id: str) -> None:
    """Smaže díl. Co na něm kotvilo, zůstane na místě a měří se dál od počátku."""
    for pid in dependents(doc, part_id):
        _release(doc, resolved, pid)
    del doc.parts[part_id]
    _forget(doc, part_id)


def delete_operation(doc: Document, op_id: str) -> None:
    """Rozpadne operaci zpět na její díly."""
    del doc.operations[op_id]
    _forget(doc, op_id)


def _same_edges(old: Outline, new: Outline) -> set[str]:
    """Jména hran, které v obou obrysech spojují tytéž uzly."""
    def ends(outline: Outline) -> set[tuple[str, str, str]]:
        return {(n.edge, n.id, m.id) for loop in outline.loops
                for n, m in zip(loop, loop[1:] + (loop[:1] if outline.closed else []), strict=False)}
    return {edge for edge, _, _ in ends(old) & ends(new)}


def drawn_edge(name: str) -> str:
    """Nakreslený úsek, ke kterému hrana patří; okraje čáry s tloušťkou mají příponu strany."""
    return name[:-2] if name.endswith(("_l", "_r")) else name


def _edge_under(edges: dict[str, Edge], frame: Frame) -> str | None:
    """Hrana, která leží na téže přímce nebo kružnici a je nejblíž patě kotvy."""
    best, found = math.inf, None
    for name, e in edges.items():
        d1, d2 = e.project(frame.origin, "mid")
        along = e.frame("mid", d1).along
        if abs(d2) > 1e-6 or math.dist(along, frame.along) > 1e-6:
            continue
        beyond = max(0.0, abs(d1) - e.length / 2)
        if beyond < best:
            best, found = beyond, name
    return found


def replace_outline(doc: Document, resolved: Resolved, part_id: str, outline: Outline) -> None:
    """Vymění volný obrys. Díly na hranách, které se rozdělily nebo zanikly, zůstanou na místě."""
    old = doc.parts[part_id]
    built = resolved.parts.get(part_id)
    prune(outline)
    part = replace(old, outline=outline, points=[replace(c) for c in old.points])
    same = _same_edges(old.outline or Outline(), outline)
    try:
        shape, points = build_local(replace(part, points=[]), resolved.values)
    except ShapeError as e:
        raise ModelError(str(e)) from None
    own = {c.name for c in old.points}
    fixed = {*shape.paths, "start", "end"} if old.kind == LINE else set()    # čela a strany patří celé čáře

    def lasts(edge: str) -> bool:
        return (drawn_edge(edge) in same or edge in fixed) and edge in {**shape.edges, **shape.paths}

    def survives(point: str) -> bool:
        edge, dot, _ = point.rpartition(".")
        return point in own or point in points and (not dot or lasts(edge))
    if built:
        for c in part.points:
            if not survives(c.base):
                y, z = built.local_points[c.name]
                c.base, c.dy, c.dz = "origin", format_number(y), format_number(z)
        if not survives(old.placement.ref):
            part.placement = rebase(doc, resolved, part_id, ref="origin")
    doc.parts[part_id] = part
    after = resolve(doc)
    if part_id in after.errors:
        doc.parts[part_id] = old
        raise ModelError(after.errors[part_id])
    if not built:
        return
    # nové hrany tohoto dílu, ale ostatní díly ještě na původních místech
    mixed = replace(after, parts={**resolved.parts, part_id: after.parts[part_id]}, spreads=resolved.spreads,
                    copies={**resolved.copies, **{i: b for i, b in after.copies.items() if part_of(i) == part_id}})
    for pid in dependents(doc, part_id):
        p = doc.parts[pid].placement
        name = p.target.name
        if pid not in resolved.parts or (lasts(name) if p.kind == "edge" else survives(name)):
            continue
        heir = None
        if p.kind == "edge" and not doc.parts[pid].array:
            d1 = evaluate(p.d1, resolved.values)
            heir = _edge_under(mixed.parts[part_id].edges, built.tracks[name].frame(p.datum, d1))
        if heir:
            doc.parts[pid].placement = rebase(doc, mixed, pid, target=GeomRef(part_id, heir, p.target.instance))
        else:
            _release(doc, replace(mixed, parts=dict(resolved.parts)), pid)


def as_nodes(path: Path, first: int = 1) -> list[Node]:
    """Uzly obrysu nebo otevřené čáry; úseky zkrácené na nulu se vynechají a oblouky nad půl kruhu rozdělí.

    Rovnoběžku s elipsou nebo splinem nahradí krátké kruhové oblouky.
    """
    pieces: list[Segment] = []
    for s in path.segments:
        if s.length < 1e-9:
            continue
        most = math.pi
        if isinstance(s, Ellipse | Bezier) and s.offset:
            most = math.pi / 16 if isinstance(s, Ellipse) else 1 / 32
        n = max(1, math.ceil(abs(s.sweep) / most - 1e-9)) if isinstance(s, Curved) else 1
        pieces += [replace(s, start=s.start + s.sweep * i / n, sweep=s.sweep / n) for i in range(n)] \
            if n > 1 else [s]
    out = []
    for i, s in enumerate(pieces):
        before = pieces[i - 1] if i or path.closed else None
        arc = None
        if isinstance(before, Ellipse) and not before.offset:
            arc = ArcSpec(ell=(format_number(math.copysign(before.a, before.sweep)), format_number(before.b),
                               format_number(math.degrees(before.rotation))))
        elif isinstance(before, Bezier) and not before.offset:
            _, u, v, _ = before.control
            arc = ArcSpec(bez=tuple(format_number(x) for x in (*u, *v)))
        elif isinstance(before, Curved):
            arc = ArcSpec(via=(format_number(before.mid[0]), format_number(before.mid[1])))
        out.append(Node(f"n{first + i}", f"e{first + i}", format_number(s.p[0]), format_number(s.p[1]), arc))
    if out and not path.closed:                  # otevřená čára má o uzel víc než úseků
        tail = as_nodes(Path((pieces[-1], Line(pieces[-1].q, pieces[-1].p)), True), first + len(out) - 1)[1]
        out.append(tail)
    return out


def part_to_outline(doc: Document, resolved: Resolved, part_id: str) -> None:
    """Převede tvar daný rozměry na volný obrys, který jde upravovat po bodech. Nic se nepohne."""
    built = resolved.parts[part_id]
    loops: list[list[Node]] = []
    drawn, net = doc.parts[part_id].outline, doc.parts[part_id].net
    used = [n.id for loop in drawn.loops for n in loop] if drawn else []      # uzly čáry leží jinde než obrys
    used += net.nodes if net else ()
    first = 1 + max((int(i[1:]) for i in used if i[1:].isdigit()), default=0)
    for contour in built.shape.region.contours:
        loops.append(as_nodes(contour, first + sum(map(len, loops))))
    doc.parts[part_id].kind = OUTLINE
    doc.parts[part_id].dims, doc.parts[part_id].net = {}, None
    replace_outline(doc, resolved, part_id, Outline(loops))
    if doc.parts[part_id].placement.ref == "centroid":    # těžiště by se s každým uzlem posunulo
        doc.parts[part_id].placement = rebase(doc, resolve(doc), part_id, ref="origin")


def _forget(doc: Document, item: str) -> None:
    """Odstraní zmínky o smazané položce z operací a potvrzených dvojic."""
    doc.accepted = [pair for pair in doc.accepted if item not in pair]
    for op in list(doc.operations.values()):
        op.tools = [t for t in op.tools if t != item]
        if op.id in doc.operations and (op.target == item or not op.tools):
            delete_operation(doc, op.id)


def rename_parameter(doc: Document, old: str, new: str) -> None:
    if new == old:
        return
    if not is_valid_name(new):
        raise ModelError(tr("„{name}“ nejde použít jako jméno parametru.", name=new))
    if new in doc.parameters:
        raise ModelError(tr("Parametr „{name}“ už existuje.", name=new))
    doc.parameters = {new if k == old else k: v for k, v in doc.parameters.items()}
    map_expressions(doc, lambda text: rename(text, old, new))


def parameter_uses(doc: Document, name: str) -> list[str]:
    """Jména parametrů a dílů, ve kterých je parametr použitý."""
    uses = [k for k, text in doc.parameters.items() if name in names_in(text)]
    for part in doc.parts.values():
        found: list[str] = []

        def look(text: str, found: list[str] = found) -> str:
            found.extend(names_in(text) & {name})
            return text
        map_part_expressions(part, look)
        if found:
            uses.append(part.name)
    return uses


def delete_parameter(doc: Document, name: str) -> None:
    uses = parameter_uses(doc, name)
    if uses:
        raise ModelError(tr("Parametr „{name}“ se používá: {uses}.", name=name, uses=", ".join(uses)))
    del doc.parameters[name]
