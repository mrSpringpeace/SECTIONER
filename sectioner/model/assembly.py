"""Výsledná tělesa průřezu: provedené operace, dotyky, překryvy a spojení."""
from __future__ import annotations

from functools import cached_property
from typing import TYPE_CHECKING

import shapely
from shapely.geometry import Point, Polygon
from shapely.geometry.base import BaseGeometry

from ..geometry.boolean import apply_operation, as_area, fine, pieces, to_polygon, weld
from ..geometry.contacts import Contact, find_contacts, groups
from ..geometry.curves import Tol
from ..geometry.tolerances import JOIN
from .document import part_of, piece_id

if TYPE_CHECKING:
    from .document import Document
    from .resolve import Resolved


class Assembly:
    """Drží jen odkazy na vyhodnocené díly; vše ostatní se dopočítá, až když je potřeba."""

    def __init__(self, doc: Document, resolved: Resolved):
        self.parts = resolved.bodies                 # díly i další kusy řad
        self.operations = {k: op for k, op in doc.operations.items() if k not in resolved.errors}
        self.accepted = {frozenset(pair) for pair in doc.accepted}
        pieces: dict[str, list[str]] = {}
        for i in self.parts:
            pieces.setdefault(part_of(i), []).append(i)
        self.pieces = pieces
        self.owner = {i: op.id for op in self.operations.values() for x in (op.target, *op.tools)
                      for i in pieces.get(x, [x])}
        self.top = [i for i in (*self.parts, *self.operations) if i not in self.owner]
        self.anchors = {i: p.placement for pid, p in doc.parts.items() for i in pieces.get(pid, ())
                        if p.placement.kind == "edge" and p.placement.target}
        self._fine: dict[str, BaseGeometry] = {}

    def outer(self, item: str) -> str:
        """Nejvyšší platná operace, do které díl patří, nebo díl sám."""
        while item in self.owner:
            item = self.owner[item]
        return item

    def geometry(self, item: str, tol: Tol = fine) -> BaseGeometry:
        """Tvar dílu nebo výsledku operace."""
        if tol is fine and item in self._fine:
            return self._fine[item]
        if item in self.parts:
            part = self.parts[item]
            result: BaseGeometry = part.polygon if tol is fine else to_polygon(part.region, tol)
        else:
            op = self.operations[item]
            first, *rest = [self.geometry(i, tol) for i in self.pieces.get(op.target, [op.target])]
            target = as_area(shapely.union_all([first, *rest])) if rest else first
            result = apply_operation(op.kind, target, [self.geometry(i, tol) for t in op.tools
                                                       for i in self.pieces.get(t, [t])])
        if tol is fine:
            self._fine[item] = result
        return result

    @cached_property
    def items(self) -> dict[str, BaseGeometry]:
        return {i: self.geometry(i) for i in self.top}

    @cached_property
    def contacts(self) -> list[Contact]:
        return find_contacts(self.items)

    @property
    def warnings(self) -> list[Contact]:
        """Mezery, překryvy a dotyky v bodě, které uživatel nepotvrdil jako záměr."""
        return [c for c in self.contacts if c.kind != "touch"
                and frozenset((part_of(c.a), part_of(c.b))) not in self.accepted]

    def summed(self, item: str) -> bool:
        """Síť stěn, jejíž plochy se jen sčítají; překryv s jiným dílem se tedy započítá dvakrát."""
        return item in self.parts and self.parts[item].shape.summed

    @cached_property
    def clusters(self) -> list[list[str]]:
        """Tělesa, která se překrývají, patří k sobě, aby se plocha nezapočetla dvakrát."""
        return groups(self.top, [(c.a, c.b) for c in self.contacts if c.kind == "overlap"
                                 and not (self.summed(c.a) or self.summed(c.b))])

    @cached_property
    def _touching(self) -> list[list[str]]:
        return groups(self.top, [(c.a, c.b) for c in self.contacts if c.kind in ("touch", "overlap")])

    def leaves(self, item: str) -> list[str | None]:
        """Díly, jejichž sjednocením položka vznikla; None za operaci, která materiál odebírá."""
        if item in self.parts:
            return [item]
        op = self.operations[item]
        if op.kind != "union":
            return [None]
        return [i for x in (op.target, *op.tools) for y in self.pieces.get(x, [x]) for i in self.leaves(y)]

    def _separate_groups(self, tol: Tol) -> list[tuple[list[str], list[Polygon]]]:
        out = []
        for names in self.clusters:
            geoms = [self.geometry(n, tol) for n in names]
            out.append((names, pieces(geoms[0] if len(geoms) == 1 else as_area(shapely.union_all(geoms)))))
        return out

    def _joined_groups(self, tol: Tol) -> list[tuple[list[str], list[Polygon]]]:
        out = []
        for names in self._touching:
            geoms = [self.geometry(n, tol) for n in names]
            out.append((names, pieces(geoms[0]) if len(geoms) == 1 else weld(geoms)))
        return out

    def separate_with(self, tol: Tol) -> list[Polygon]:
        return [p for _, bodies in self._separate_groups(tol) for p in bodies]

    def joined_with(self, tol: Tol) -> list[Polygon]:
        return [p for _, bodies in self._joined_groups(tol) for p in bodies]

    @cached_property
    def separate_groups(self) -> list[tuple[list[str], list[Polygon]]]:
        """Tělesa, když dotýkající se díly drží každý zvlášť, a položky, ze kterých jsou."""
        return self._separate_groups(fine)

    @cached_property
    def joined_groups(self) -> list[tuple[list[str], list[Polygon]]]:
        """Tělesa, když se dotýkající se díly spojí v jeden kus, a položky, ze kterých jsou."""
        return self._joined_groups(fine)

    @property
    def separate(self) -> list[Polygon]:
        return [p for _, bodies in self.separate_groups for p in bodies]

    @property
    def joined(self) -> list[Polygon]:
        return [p for _, bodies in self.joined_groups for p in bodies]

    @cached_property
    def unsupported(self) -> list[str]:
        """Díly ukotvené na hranu v místě, kde operace materiál odebrala."""
        out = []
        for pid, placement in self.anchors.items():
            item = piece_id(placement.target.part, placement.target.instance)
            if item not in self.owner or pid not in self.parts:
                continue
            edge = self.parts[item].tracks[placement.target.name]
            d1, _ = edge.project(self.parts[pid].points[placement.ref], placement.datum)
            foot = Point(edge.frame(placement.datum, d1).origin)
            if self.geometry(self.outer(item)).distance(foot) > JOIN:
                out.append(pid)
        return out

