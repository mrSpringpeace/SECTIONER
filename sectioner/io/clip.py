"""Kopírování dílů přes schránku, i mezi otevřenými okny. Text ve schránce je malý ``.sect``."""
from __future__ import annotations

import re
from collections.abc import Collection
from copy import deepcopy

from ..i18n import tr
from ..model.array import explode
from ..model.document import Document, ModelError, map_part_expressions
from ..model.edit import rebase
from ..model.expr import names_in, rename
from ..model.resolve import Resolved, resolve
from .sect import SectError, dumps, loads


def _used_parameters(doc: Document, parts: Collection[str]) -> dict[str, str]:
    """Parametry, na kterých díly závisí, i přes jiné parametry."""
    queue: list[str] = []

    def look(text: str) -> str:
        queue.extend(names_in(text))
        return text
    for pid in parts:
        map_part_expressions(deepcopy(doc.parts[pid]), look)
    used: set[str] = set()
    while queue:
        name = queue.pop()
        if name in doc.parameters and name not in used:
            used.add(name)
            queue.extend(names_in(doc.parameters[name]))
    return {k: v for k, v in doc.parameters.items() if k in used}


def copy_parts(doc: Document, resolved: Resolved, ids: Collection[str]) -> str:
    chosen = [pid for pid in doc.parts if pid in set(ids) and pid in resolved.parts]
    alone = [pid for pid in chosen if doc.parts[pid].array and doc.parts[pid].placement.kind == "edge"
             and doc.parts[pid].placement.target.part not in chosen]
    if alone:                                    # bez své hrany řada nedrží pohromadě, kopírují se kusy
        doc = deepcopy(doc)
        for pid in alone:
            chosen += explode(doc, resolved, pid)[1:]
        resolved = resolve(doc)
    out = Document(parameters=_used_parameters(doc, chosen))
    for pid in chosen:
        part = deepcopy(doc.parts[pid])
        p = part.placement
        if p.kind != "origin" and p.target and p.target.part not in chosen:
            part.placement = rebase(doc, resolved, pid, kind="origin")
        out.parts[pid] = part
    available = set(chosen)
    remaining = dict(doc.operations)
    while ready := [k for k, op in remaining.items() if {op.target, *op.tools} <= available]:
        for k in ready:
            out.operations[k] = deepcopy(remaining.pop(k))
            available.add(k)
    return dumps(out, Resolved(errors={"clipboard": ""}))


def _merge_parameters(doc: Document, new: Document) -> None:
    """Doplní chybějící parametry. Stejné jméno s jinou hodnotou dostane jméno nové."""
    names: dict[str, str] = {}

    def swap(text: str) -> str:
        for old in names_in(text):
            if names.get(old, old) != old:
                text = rename(text, old, names[old])
        return text

    def merge(name: str) -> None:
        text, taken, i = swap(new.parameters[name]), name, 2
        while doc.parameters.get(taken, text) != text or taken != name and taken in new.parameters:
            taken, i = f"{name}_{i}", i + 1
        names[name] = taken
        doc.parameters.setdefault(taken, text)
    waiting = {name: names_in(text) & set(new.parameters) for name, text in new.parameters.items()}
    while waiting:                               # stejný výraz jde sloučit, jen když se sloučily i jeho vstupy
        ready = [name for name, needs in waiting.items() if needs.isdisjoint(waiting)] or list(waiting)
        for name in ready:
            del waiting[name]
            merge(name)
    for part in new.parts.values():
        map_part_expressions(part, swap)


def _copy_name(doc: Document, name: str) -> str:
    used = {x.name for x in (*doc.parts.values(), *doc.operations.values())}
    if name not in used:
        return name
    return doc.new_name(re.sub(r" \d+$", "", name))


def paste_parts(doc: Document, text: str) -> list[str]:
    """Vloží díly ze schránky a vrátí jejich nová označení."""
    try:
        new = loads(text)
    except SectError:
        new = Document()
    if not new.parts:
        raise ModelError(tr("Ve schránce nejsou díly SECTIONERu."))
    _merge_parameters(doc, new)
    ids: dict[str, str] = {}
    for pid, part in new.parts.items():
        part.id = ids[pid] = doc.new_id()
        part.name = _copy_name(doc, part.name)
        doc.parts[part.id] = part
    for pid in new.parts:
        p = doc.parts[ids[pid]].placement
        if p.target and p.target.part in ids:
            p.target = type(p.target)(ids[p.target.part], p.target.name, p.target.instance)
        elif p.kind != "origin":
            raise ModelError(tr("Ve schránce nejsou díly SECTIONERu."))
    for oid, op in new.operations.items():
        op.id = ids[oid] = doc.new_id("op")
        op.name = _copy_name(doc, op.name)
        doc.operations[op.id] = op
    for oid in new.operations:
        op = doc.operations[ids[oid]]
        if not {op.target, *op.tools} <= set(ids):
            raise ModelError(tr("Ve schránce nejsou díly SECTIONERu."))
        op.target, op.tools = ids[op.target], [ids[t] for t in op.tools]
    return [ids[pid] for pid in new.parts]
