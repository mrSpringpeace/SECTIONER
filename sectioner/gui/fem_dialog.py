"""Řez konečněprvkovým modelem: rovina, jednotky, převzaté vlastnosti a výpis toho, co převzít nejde."""
from __future__ import annotations

import math

import numpy as np
from PySide6.QtCore import QPointF, Qt, QTimer
from PySide6.QtGui import QPainter, QPainterPath
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from ..geometry.curves import Transform
from ..i18n import tr
from ..io.cad import make_plane
from ..model.document import Document
from ..model.expr import ExprError, evaluate
from ..model.fem import FemModel
from ..model.femcut import Cut, CutPlane, cut, to_parts
from .fields import mark_invalid
from .preview import Box, Placing, View

UNITS = {"mm": 1.0, "m": 1000.0, "in": 25.4}
_STEPS = 1000
_AXES = {"X": (1.0, 0.0, 0.0), "Y": (0.0, 1.0, 0.0), "Z": (0.0, 0.0, 1.0)}


def cut_plane(normal: tuple[float, float, float], offset: float) -> CutPlane:
    """Rovina s normálou, jak ji uživatel zadal; osy obrázku se řídí stejnými pravidly jako u CADu."""
    n = np.array(normal) / math.hypot(*normal)
    p = make_plane(tuple(n), offset)
    return CutPlane(n, offset, np.array(p.across), np.array(p.up))


def cut_bounds(found: Cut, tf: Transform, chosen: set[int] | None = None) -> Box:
    points = [tf.apply(found.nodes[k]) for w in found.walls if chosen is None or w.prop in chosen
              for k in (w.a, w.b)]
    for bar in found.bars:
        if chosen is None or bar.prop in chosen:
            place = bar.transform.then(tf)
            points += [place.apply(p) for p in bar.shape.polygon.exterior.coords]
    if not points:
        return 0.0, 0.0, 0.0, 0.0
    ys, zs = zip(*points, strict=True)
    return min(ys), min(zs), max(ys), max(zs)


class Preview(View):
    """Náhled řezu. Klik zapne nebo vypne celou vlastnost."""

    def __init__(self, colors: dict):
        super().__init__(colors)
        self.found: Cut | None = None

    def bounds(self) -> Box:
        return cut_bounds(self.found, self.tf) if self.found else (0.0, 0.0, 0.0, 0.0)

    def _bar(self, bar) -> QPainterPath:
        out = QPainterPath()
        for ring in (bar.shape.polygon.exterior, *bar.shape.polygon.interiors):
            out.addPath(self.polyline([bar.transform.apply(p) for p in ring.coords], True))
        return out

    def at(self, q: QPointF) -> int:
        if self.found is None:
            return -1
        for bar in self.found.bars:
            box = self._bar(bar)
            if box.contains(q) or box.boundingRect().adjusted(-4, -4, 4, 4).contains(q):
                return bar.prop
        nodes = self.found.nodes
        for w in self.found.walls:
            if self.near([self.to_screen(nodes[w.a]), self.to_screen(nodes[w.b])], q):
                return w.prop
        return -1

    def paint(self, painter: QPainter) -> None:
        if self.found is None:
            return
        nodes = self.found.nodes
        for w in self.found.walls:
            self.style(painter, w.prop, False, w.t * self.scale if w.prop in self.on else 0.0)
            painter.drawLine(self.to_screen(nodes[w.a]), self.to_screen(nodes[w.b]))
        for bar in self.found.bars:
            self.style(painter, bar.prop, True)
            painter.drawPath(self._bar(bar))


class FemDialog(QDialog):
    def __init__(self, model: FemModel, values: dict[str, float], colors: dict, units: str = "mm",
                 parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle(tr("Řez modelem: {name}", name=model.name))
        self.resize(1080, 720)
        self.source, self.values = model, values
        self.model = model
        self.found = Cut(model)
        self.off: set[int] = set()               # vypnuté vlastnosti; platí i po posunu roviny
        self._range = (0.0, 0.0)
        self._used = model.used_points()

        self.units = QComboBox()
        for name in UNITS:
            self.units.addItem(name, name)
        self.units.setCurrentIndex(max(self.units.findData(units), 0))
        self.size = QLabel(objectName="hint", wordWrap=True)
        self.axis = QComboBox()
        for name in _AXES:
            self.axis.addItem(tr("kolmo k ose {axis}", axis=name), name)
        self.axis.addItem(tr("šikmo, zadaná normála"), "")
        self.normal_label, self.normal = QLabel(tr("Normála x; y; z")), QLineEdit("1; 0; 0")
        self.position_label, self.position = QLabel(), QLineEdit()
        self.slider = QSlider(Qt.Orientation.Horizontal, maximum=_STEPS)
        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list.setWordWrap(True)
        self.notice = QLabel(objectName="notice", wordWrap=True)
        self.missed_label = QLabel(tr("Nepřevezme se:"))
        self.missed = QListWidget()
        self.missed.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.missed.setWordWrap(True)
        self.placing = Placing()
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                        | QDialogButtonBox.StandardButton.Cancel)
        self.insert = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.insert.setText(tr("Vložit"))
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("Zrušit"))

        grid = QGridLayout()
        for row, (label, field) in enumerate((
                (QLabel(tr("Délky v souboru jsou v")), self.units), (QLabel(tr("Rovina řezu")), self.axis),
                (self.normal_label, self.normal), (self.position_label, self.position))):
            grid.addWidget(label, row, 0)
            grid.addWidget(field, row, 1)
        side = QVBoxLayout()
        side.addLayout(grid)
        side.addWidget(self.slider)
        side.addWidget(self.size)
        side.addWidget(QLabel(tr("Proříznuté vlastnosti:")))
        side.addWidget(self.list, 3)
        side.addWidget(self.notice)
        side.addWidget(self.missed_label)
        side.addWidget(self.missed, 2)
        side.addWidget(self.placing)
        side.addWidget(self.buttons)
        self.preview = Preview(colors)
        row_ = QHBoxLayout(self)
        row_.addWidget(self.preview, 3)
        row_.addLayout(side, 2)

        self._later = QTimer(self, singleShot=True, interval=40)       # táhne se plynule i velkým modelem
        self._later.timeout.connect(self.recut)
        self.units.currentIndexChanged.connect(self._new_units)
        self.axis.currentIndexChanged.connect(self._new_axis)
        self.normal.editingFinished.connect(self._new_axis)
        self.position.textChanged.connect(self._typed)
        self.slider.valueChanged.connect(self._slid)
        self.placing.changed.connect(self._place)
        self.list.itemChanged.connect(self._marked)
        self.list.currentRowChanged.connect(self._show_current)
        self.preview.clicked.connect(self._toggle)
        self.buttons.accepted.connect(self._accept)
        self.buttons.rejected.connect(self.reject)
        self._new_units()

    # ── zadání roviny ───────────────────────────────────────────────────────

    @property
    def factor(self) -> float:
        return UNITS[self.units.currentData()]

    def _normal(self) -> tuple[float, float, float] | None:
        if self.axis.currentData():
            return _AXES[self.axis.currentData()]
        try:
            values = [evaluate(v, self.values) for v in self.normal.text().split(";")]
            fine = len(values) == 3 and math.hypot(*values) > 0
            error = None if fine else tr("Zadejte tři čísla, třeba 1; 0; 0.")
        except ExprError as e:
            values, error = [], str(e)
        mark_invalid(self.normal, error)
        return None if error else (values[0], values[1], values[2])

    def _offset(self) -> float | None:
        try:
            value, error = evaluate(self.position.text(), self.values), None
        except ExprError as e:
            value, error = None, str(e)
        mark_invalid(self.position, error)
        return value

    def _new_units(self, *_args) -> None:
        unit = self.units.currentData()
        self.model = self.source.scaled(self.factor)
        size = np.ptp(self._used, axis=0) * self.factor
        self.size.setText(tr("Model má {size} mm. Pokud to nesedí, změňte jednotky.",
                             size=" × ".join(f"{v:.5g}" for v in size)))
        self.position_label.setText(tr("Poloha roviny [{unit}]", unit=unit))
        if self.position.text():
            self.recut(refit=True)
        else:
            self._new_axis()

    def _new_axis(self, *_args) -> None:
        own = not self.axis.currentData()
        self.normal.setVisible(own)
        self.normal_label.setVisible(own)
        n = self._normal()
        if n is None:
            self.recut()
            return
        along = self._used @ (np.array(n) / math.hypot(*n))
        self._range = float(along.min()), float(along.max())
        self.slider.blockSignals(True)
        self.slider.setValue(_STEPS // 2)
        self.slider.blockSignals(False)
        self._write_position(sum(self._range) / 2)
        self.recut(refit=True)

    def _write_position(self, value: float) -> None:
        step = (self._range[1] - self._range[0]) / _STEPS
        digits = max(0, 1 - math.floor(math.log10(step))) if step > 0 else 3
        self.position.blockSignals(True)
        self.position.setText(f"{round(value, digits):.{digits}f}".rstrip("0").rstrip(".") if digits
                              else f"{value:.0f}")
        mark_invalid(self.position, None)
        self.position.blockSignals(False)

    def _slid(self, step: int) -> None:
        low, high = self._range
        self._write_position(low + (high - low) * step / _STEPS)
        self._later.start()

    def _typed(self, *_args) -> None:
        value, (low, high) = self._offset(), self._range
        if value is not None and high > low:
            self.slider.blockSignals(True)
            self.slider.setValue(round((min(max(value, low), high) - low) / (high - low) * _STEPS))
            self.slider.blockSignals(False)
        self._later.start()

    # ── řez ─────────────────────────────────────────────────────────────────

    def recut(self, refit: bool = False) -> None:
        self._later.stop()
        normal, offset = self._normal(), self._offset()
        if normal is None or offset is None:
            self.found = Cut(self.model)
        else:
            self.found = cut(self.model, cut_plane(normal, offset * self.factor))
        self._fill()
        self.preview.found = self.found
        self._place(refit)

    def _fill(self) -> None:
        found = self.found
        lengths, bars = {}, {}
        for w in found.walls:
            lengths[w.prop] = lengths.get(w.prop, 0.0) + math.dist(found.nodes[w.a], found.nodes[w.b])
        for b in found.bars:
            bars[b.prop] = bars.get(b.prop, 0) + 1
        self.list.blockSignals(True)
        self.list.clear()
        for i in found.used:
            prop = self.model.properties[i]
            text = prop.title
            if i in lengths:
                text += "\n" + (tr("t = {t} mm, délka {length} mm", t=f"{prop.t:.4g}", length=f"{lengths[i]:.5g}")
                                if prop.t is not None else tr("délka {length} mm", length=f"{lengths[i]:.5g}"))
            if i in bars:
                text += "\n" + tr("prutů: {n}", n=bars[i])
            if prop.note:
                text += "\n" + prop.note
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, i)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Unchecked if i in self.off else Qt.CheckState.Checked)
            self.list.addItem(item)
        self.list.blockSignals(False)
        self.preview.current = -1
        self.missed.clear()
        self.missed.addItems([tr("{label}, prvků: {n}", label=m.label, n=m.count) + "\n" + m.reason
                              for m in found.missed])
        self.missed.addItems([tr("{label}, prvků v modelu: {n}", label=name, n=n) + "\n"
                              + tr("prvek, který program nezná; jestli ho řez protíná, neví")
                              for name, n in self.model.unknown.items()])
        some = self.missed.count() > 0
        self.missed.setVisible(some)
        self.missed_label.setVisible(some)
        said = []
        if not found.used:
            said.append(tr("Rovina neprotíná žádný prvek, který jde převzít."))
        if found.on_nodes:
            said.append(tr("Rovina prochází uzly sítě. Berou se prvky, které k ní přiléhají ze strany "
                           "menších souřadnic."))
        if found.tilt > 1:
            said.append(tr("Některé prvky nejsou k rovině kolmé, nejvíc o {angle}°. Jejich tloušťka se kvůli tomu "
                           "nezvětšuje.", angle=f"{found.tilt:.0f}"))
        self.notice.setText("\n".join(said))
        self.notice.setVisible(bool(said))
        self._marked()

    @property
    def chosen(self) -> set[int]:
        return set(self.found.used) - self.off

    def _marked(self, *_args) -> None:
        for i in range(self.list.count()):
            item = self.list.item(i)
            prop = item.data(Qt.ItemDataRole.UserRole)
            (self.off.discard if item.checkState() == Qt.CheckState.Checked else self.off.add)(prop)
        self.preview.on = self.chosen
        self.preview.update()
        self.insert.setEnabled(bool(self.chosen))

    def _show_current(self, row: int) -> None:
        self.preview.current = self.list.item(row).data(Qt.ItemDataRole.UserRole) if row >= 0 else -1
        self.preview.update()

    def _toggle(self, prop: int) -> None:
        for i in range(self.list.count()):
            item = self.list.item(i)
            if item.data(Qt.ItemDataRole.UserRole) == prop:
                self.list.setCurrentRow(i)
                item.setCheckState(Qt.CheckState.Unchecked if item.checkState() == Qt.CheckState.Checked
                                   else Qt.CheckState.Checked)

    # ── vložení ─────────────────────────────────────────────────────────────

    @property
    def transform(self) -> Transform:
        return self.placing.transform(lambda tf: cut_bounds(self.found, tf, self.chosen))

    def _place(self, refit: bool = True) -> None:
        self.preview.tf = self.transform
        self.preview.refit() if refit else self.preview.refresh()

    def _accept(self) -> None:
        if self._later.isActive():               # Enter hned po psaní nesmí vložit předchozí řez
            self.recut()
        if self.insert.isEnabled():
            self.accept()

    def add_to(self, document: Document) -> list[str]:
        """Vloží vybrané vlastnosti jako díly a vrátí je."""
        return to_parts(document, self.found, self.chosen, self.transform)
