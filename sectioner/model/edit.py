"""Úpravy dokumentu, které musí ohlídat vazby mezi díly a parametry."""
from __future__ import annotations

import math
from dataclasses import replace

from ..geometry.curves import Pt
from ..i18n import tr
from .document import Document, ModelError, Placement, map_expressions, map_part_expressions
from .expr import ExprError, evaluate, format_number, is_plain_number, is_valid_name, names_in, rename
from .resolve import Resolved, anchor_frame, part_order


def _offsets(doc: Document, resolved: Resolved, p: Placement, goal: Pt) -> tuple[float, float]:
    """Vzdálenosti, se kterými vztažný bod dílu padne do bodu ``goal``."""
    if p.kind == "edge" and p.target:
        anchor_frame(doc, resolved, p, 0.0)   # ohlásí chybějící cíl
        return resolved.parts[p.target.part].edges[p.target.name].project(goal, p.datum)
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
    p = replace(doc.parts[part_id].placement, **changes)
    if p.kind == "origin":
        p.target, p.relative_angle = None, False
    part = resolved.parts[part_id]
    if p.ref not in part.points:
        raise ModelError(tr("Bod „{name}“ na dílu není.", name=p.ref))
    d1, d2 = _offsets(doc, resolved, p, part.points[p.ref])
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
    d1, d2 = _offsets(doc, resolved, p, (y + dy, z + dz))
    if is_plain_number(p.d1):
        p.d1 = _keep(p.d1, d1, resolved.values)
    if is_plain_number(p.d2):
        p.d2 = _keep(p.d2, d2, resolved.values)
    return p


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


def set_placement(doc: Document, part_id: str, placement: Placement) -> None:
    old = doc.parts[part_id].placement
    doc.parts[part_id].placement = placement
    _, loops = part_order(doc)
    if loops:
        doc.parts[part_id].placement = old
        names = ", ".join(doc.label(i) for i in loops[0])
        raise ModelError(tr("Díly jsou ukotvené do kruhu: {names}.", names=names))


def delete_part(doc: Document, resolved: Resolved, part_id: str) -> None:
    """Smaže díl. Co na něm kotvilo, zůstane na místě a měří se dál od počátku."""
    for pid in dependents(doc, part_id):
        if pid in resolved.parts:
            doc.parts[pid].placement = rebase(doc, resolved, pid, kind="origin")
        else:
            doc.parts[pid].placement = replace(doc.parts[pid].placement, kind="origin", target=None)
    del doc.parts[part_id]
    _forget(doc, part_id)


def delete_operation(doc: Document, op_id: str) -> None:
    """Rozpadne operaci zpět na její díly."""
    del doc.operations[op_id]
    _forget(doc, op_id)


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
