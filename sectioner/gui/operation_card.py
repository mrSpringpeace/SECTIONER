"""Poloha výsledku operace. Celek vlastní polohu nemá, změna v poli pohne všemi jeho díly."""
from __future__ import annotations

import math
from collections.abc import Callable

from PySide6.QtWidgets import QCheckBox, QGridLayout, QLabel

from ..geometry.curves import Pt, Transform
from ..i18n import tr
from ..model.document import Document
from ..model.edit import members, move_rigid, set_free
from ..model.expr import evaluate, format_number
from .card import Card
from .fields import ExprField
from .labels import point_label
from .session import Session
from .tools import centre

OPERATIONS = {"union": "Sjednocení", "difference": "Odečtení", "intersection": "Průnik"}
CENTROID = "centroid"


def _shown(value: float) -> str:
    return format_number(round(value, 6))


class OperationCard(Card):
    def __init__(self, session: Session, colors: Callable[[], dict]):
        super().__init__(colors)
        self.session = session
        self.op_id: str | None = None
        self._refs: dict[str, str] = {}            # vztažný bod zvolený u operace, jen pro zobrazení
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(8, 4, 8, 8)
        self._grid.setColumnStretch(1, 1)
        self.kind = self._title("")
        self._title(tr("Poloha"))
        self.ref = self._combo(self._set_ref)
        self._add(tr("vztažný bod"), self.ref, self._pick_button(
            True, tr("Ukázat vztažný bod na plátně"), lambda ref, _edge: self._set_ref(f"{ref.part}/{ref.name}")))
        self.y = ExprField(lambda text: self._move_to(0, text))
        self.z = ExprField(lambda text: self._move_to(1, text))
        self.angle = ExprField(self._turn_to)
        self.angle.edit.setToolTip(tr("Natočení prvního dílu. Otočí se celý výsledek kolem vztažného bodu."))
        self._add("y", self.y)
        self._add("z", self.z)
        self._add(tr("natočení °"), self.angle)
        self.free = QCheckBox(tr("volný pohyb"))
        self.free.setToolTip(free_tip())
        self.free.clicked.connect(self._set_free)
        self._add_wide(self.free)
        hint = QLabel(tr("Výraz se přepočte na číslo. Rozměry dílů změníte po dvojkliku na díl nebo "
                         "po výběru v seznamu."), objectName="hint")
        hint.setWordWrap(True)
        self._add_wide(hint)
        self._grid.setRowStretch(self._row, 1)
        session.changed.connect(self.refresh)
        session.selection_changed.connect(self.refresh)
        self.refresh()

    @property
    def item(self) -> str | None:
        return self.op_id

    @property
    def _fields(self) -> tuple[ExprField, ...]:
        return self.y, self.z, self.angle

    def refresh(self) -> None:
        chosen, doc = self.session.selection, self.session.document
        op = doc.operations.get(chosen[0]) if len(chosen) == 1 else None
        if (op.id if op else None) != self.op_id:
            for field in self._fields:             # rozepsaný text patřil jiné operaci
                field.edit.revert()
            self.op_id = op.id if op else None
        self.setVisible(op is not None)
        if op is None:
            return
        self.kind.setText(tr(OPERATIONS[op.kind]))
        self.free.setChecked(op.free)
        points = self._points()
        options = [(tr("těžiště"), CENTROID)] if CENTROID in points else []
        for pid in members(doc, op.id):
            if pid in self.session.resolved.parts:
                options += [(f"{doc.label(pid)}: {point_label(name)}", f"{pid}/{name}")
                            for name in self.session.resolved.parts[pid].points]
        key = self._key(points)
        self._options(self.ref, options, key)
        first = self._first()
        for w in (self.ref, *self._fields):
            w.setEnabled(CENTROID in points)
        y, z = points.get(key, (0.0, 0.0))
        self.y.show_text(_shown(y), {})
        self.z.show_text(_shown(z), {})
        self.angle.show_text(_shown(math.remainder(math.degrees(first), 360.0)), {})

    # ── hodnoty ─────────────────────────────────────────────────────────────

    def _points(self) -> dict[str, Pt]:
        """Těžiště výsledku a body dílů pod klíčem ``díl/bod``."""
        res = self.session.resolved
        middle = centre(res, self.op_id)
        out = {CENTROID: middle} if middle else {}
        for pid in members(self.session.document, self.op_id):
            if pid in res.parts:
                out |= {f"{pid}/{name}": p for name, p in res.parts[pid].points.items()}
        return out

    def _key(self, points: dict[str, Pt]) -> str:
        key = self._refs.get(self.op_id, CENTROID)
        return key if key in points else CENTROID

    def _first(self) -> float:
        """Natočení prvního dílu, který jde spočítat."""
        parts, ids = self.session.resolved.parts, members(self.session.document, self.op_id)
        return next((parts[i].transform.angle for i in ids if i in parts), 0.0)

    # ── úpravy ──────────────────────────────────────────────────────────────

    def _set_ref(self, key: str) -> None:
        self._refs[self.op_id] = key
        self.refresh()

    def _move(self, label: str, make: Callable[[Pt, dict[str, float]], Transform]) -> str | None:
        op = self.op_id

        def fn(d: Document) -> None:
            res, points = self.session.resolved, self._points()
            move_rigid(d, res, members(d, op), make(points[self._key(points)], res.values))
        return self.session.change(label, fn)

    def _move_to(self, axis: int, text: str) -> str | None:
        def make(at: Pt, values: dict[str, float]) -> Transform:
            step = evaluate(text or "0", values) - at[axis]
            return Transform(0.0, *((0.0, step) if axis else (step, 0.0)))
        return self._move(tr("Posunutí"), make)

    def _turn_to(self, text: str) -> str | None:
        def make(at: Pt, values: dict[str, float]) -> Transform:
            return Transform(math.radians(evaluate(text or "0", values)) - self._first()).about(at)
        return self._move(tr("Otočení"), make)

    def _set_free(self, on: bool) -> None:
        op = self.op_id
        self.session.change(tr("Volný pohyb"), lambda d: set_free(d, self.session.resolved, op, on))
        self.refresh()


def free_tip() -> str:
    return tr("Zruší kotvy k ostatním dílům i jejich kotvy sem. Při tažení se k ničemu nepřichytí.")
