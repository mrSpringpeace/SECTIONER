"""Kóty a vazby obrysu v panelu dílu."""
from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QGridLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ..i18n import tr
from ..model.document import Document, ModelError, Rule
from ..model.nodes import add_rule, delete_rules, evaluator, find_rules, set_rule_value
from ..model.shapes import ShapeError
from ..model.sketch import DIMENSIONS, KINDS, Sketch, describe, dimension_kind, freedom
from .fields import CommitField, ExprField
from .session import Session

_BUTTONS = ("dimension", "dy", "dz", "horizontal", "vertical", "parallel", "perpendicular", "tangent", "equal",
            "concentric", "on", "fix")


class SketchBox(QWidget):
    """Tlačítka vazeb podle výběru na plátně, hodnoty kót a seznam vazeb."""

    def __init__(self, session: Session, part_id: str):
        super().__init__()
        self.session, self.part_id = session, part_id
        self._shown: list[tuple[str, str, str, str]] | None = None
        self.fields: dict[str, ExprField] = {}
        column = QVBoxLayout(self)
        column.setContentsMargins(0, 0, 0, 0)
        self.state = QLabel(objectName="hint", wordWrap=True)
        column.addWidget(self.state)
        grid = QGridLayout()
        grid.setSpacing(3)
        self.buttons: dict[str, QPushButton] = {}
        for i, kind in enumerate(_BUTTONS):
            button = QPushButton(self._button_text(kind), objectName="relation")
            button.clicked.connect(lambda _=False, kind=kind: self.add(kind))
            self.buttons[kind] = button
            grid.addWidget(button, i // 3, i % 3)
        self.buttons["dimension"].setToolTip(tr("Kóta podle výběru: délka, vzdálenost, úhel nebo rádius  (D)"))
        column.addLayout(grid)
        self.find = QPushButton(tr("Najít vazby v kresbě"))
        self.find.setToolTip(tr("Doplní vodorovné, svislé, rovnoběžné, kolmé, tečné a soustředné hrany a stejné "
                                "rádiusy, které kresba už má."))
        self.find.clicked.connect(self.find_all)
        column.addWidget(self.find)
        self._values = QWidget()
        self._rows = QGridLayout(self._values)
        self._rows.setContentsMargins(0, 0, 0, 0)
        self._rows.setColumnStretch(1, 1)
        column.addWidget(self._values)
        self.relations = QListWidget()
        self.relations.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.relations.setMaximumHeight(110)
        self.relations.currentItemChanged.connect(self._relation_chosen)
        column.addWidget(self.relations)
        self.remove = QPushButton(tr("Smazat vazbu"))
        self.remove.clicked.connect(self._remove_chosen)
        column.addWidget(self.remove)
        session.picked_changed.connect(self._show_pick)
        self.fill()

    @staticmethod
    def _button_text(kind: str) -> str:
        return {"dimension": tr("kóta"), "dy": tr("kóta ↔"), "dz": tr("kóta ↕")}.get(kind) or tr(KINDS[kind])

    @property
    def _outline(self):
        part = self.session.document.parts.get(self.part_id)
        return part.outline if part else None

    # ── zobrazení ───────────────────────────────────────────────────────────

    def fill(self) -> None:
        outline = self._outline
        if outline is None:
            return
        rows = [(r.id, r.kind, r.a, r.b) for r in outline.rules]
        if rows != self._shown:
            self._shown = rows
            self._rebuild(outline.rules)
        for r in outline.rules:
            if r.id in self.fields:
                self.fields[r.id].show_text(r.value, self.session.resolved.values)
        self._show_pick()

    def _rebuild(self, rules: list[Rule]) -> None:
        while self._rows.count():
            widget = self._rows.takeAt(0).widget()
            for field in widget.findChildren(CommitField):
                field.retire()
            widget.hide()
            widget.deleteLater()
        self.fields = {}
        for i, r in enumerate(r for r in rules if r.kind in DIMENSIONS):
            field = ExprField(lambda text, rule=r.id: self._set(rule, text))
            delete = QToolButton(text="×")
            delete.setToolTip(tr("Smazat kótu"))
            delete.clicked.connect(lambda _=False, rule=r.id: self.delete(rule))
            label = QLabel(describe(r), wordWrap=True)
            self.fields[r.id] = field
            for column, widget in enumerate((label, field, delete)):
                self._rows.addWidget(widget, i, column)
        self.relations.blockSignals(True)
        self.relations.clear()
        for r in rules:
            if r.kind not in DIMENSIONS:
                item = QListWidgetItem(describe(r))
                item.setData(Qt.ItemDataRole.UserRole, r.id)
                self.relations.addItem(item)
        self.relations.blockSignals(False)

    def _show_pick(self) -> None:
        """Povolí jen vazby, které na vybrané uzly a hrany jdou dát, a řekne, jak moc je obrys volný."""
        outline, picked, active = self._outline, self.session.picked, self.session.sketching == self.part_id
        built = self.part_id in self.session.resolved.parts
        for w in (self.find, *self.buttons.values()):
            w.setEnabled(False)
        some = self.relations.count() > 0
        self.relations.setVisible(some)
        self.remove.setVisible(some)
        self._mark_rule()
        if outline is None or not built:
            self.state.setText("")
            return
        self.find.setEnabled(True)
        g = evaluator(self.session.resolved.values)(outline)
        text = ""
        if outline.rules and not self.session.is_previewing:
            left = freedom(g)
            text = tr("Obrys je plně určený.") if left <= 0 else tr("Zbývá stupňů volnosti: {n}", n=left)
        if not active:
            text += ("\n" if text else "") + tr("Kóty a vazby se přidávají při úpravě uzlů, otevře ji dvojklik "
                                                "na díl.")
        elif not picked:
            text += ("\n" if text else "") + tr("Vyberte uzly a hrany, další s Ctrl.")
        self.state.setText(text)
        if not active or not picked:
            return
        sketch = Sketch(g)
        for kind, button in self.buttons.items():
            button.setEnabled(self._fits(sketch, kind, picked))

    @staticmethod
    def _fits(sketch: Sketch, kind: str, picked: list[str]) -> bool:
        if kind == "dimension":
            try:
                kind, a, b = dimension_kind(sketch, picked)
            except ModelError:
                return False
            return sketch.fault(kind, a, b) is None
        if kind in ("dy", "dz") and len(picked) == 1:
            return sketch.is_line(picked[0])
        if len(picked) > 2:
            return False
        pairs = [picked, picked[::-1]] if kind == "on" else [picked]
        return any(sketch.fault(kind, *(*refs, "")[:2]) is None for refs in pairs)

    def _mark_rule(self) -> None:
        """Vazba vybraná na plátně se zvýrazní i v seznamu."""
        self.relations.blockSignals(True)
        row = next((i for i in range(self.relations.count())
                    if self.relations.item(i).data(Qt.ItemDataRole.UserRole) == self.session.rule), -1)
        self.relations.setCurrentRow(row)
        self.relations.blockSignals(False)
        self.remove.setEnabled(row >= 0)

    def _relation_chosen(self, item: QListWidgetItem | None, _old=None) -> None:
        if item:
            self.session.pick([], item.data(Qt.ItemDataRole.UserRole))

    # ── úpravy ──────────────────────────────────────────────────────────────

    def add(self, kind: str) -> str | None:
        """Přidá vazbu na vybrané prvky; do nové kóty se hned píše hodnota."""
        pid, res, picked = self.part_id, self.session.resolved, list(self.session.picked)
        made: list[str] = []
        error = self.session.change(tr("Kóta nebo vazba"),
                                    lambda d: made.append(add_rule(d, res, pid, kind, picked)))
        if error or not made:
            return error
        self.session.pick([], made[0])
        if made[0] in self.fields:
            self.session.rule_edit.emit(made[0])
        return None

    def _set(self, rule: str, text: str) -> str | None:
        pid, res = self.part_id, self.session.resolved
        return self.session.change(tr("Hodnota kóty"), lambda d: set_rule_value(d, res, pid, rule, text))

    def _change(self, label: str, fn: Callable[[Document], object]) -> None:
        self.session.change(label, fn)

    def delete(self, rule: str) -> None:
        self._change(tr("Smazání vazby"), lambda d: delete_rules(d, self.part_id, [rule]))

    def _remove_chosen(self) -> None:
        item = self.relations.currentItem()
        if item:
            self.delete(item.data(Qt.ItemDataRole.UserRole))

    def find_all(self) -> None:
        pid, res, found = self.part_id, self.session.resolved, []
        try:
            error = self.session.change(tr("Najít vazby"), lambda d: found.append(find_rules(d, res, pid)))
        except ShapeError as e:
            error = str(e)
        if not error:
            self.session.refused.emit(tr("Nalezeno vazeb: {n}", n=found[0]))
