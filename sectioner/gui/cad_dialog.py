"""Import křivek z CADu: výběr roviny, nalezené tvary, mezery a náhled."""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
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
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..geometry.curves import Path, Transform
from ..i18n import tr
from ..io.cad import CadFile, Plane
from ..model.document import Document
from ..model.expr import ExprError, evaluate
from ..model.importing import Found, problem, recognise, to_part
from .fields import mark_invalid
from .preview import Box, Placing, View


def plane_label(plane: Plane) -> str:
    for name, part in zip("XYZ", plane.normal, strict=True):
        if part == 1:
            where = f"{name} = {plane.offset:.6g} mm"
            break
    else:
        where = tr("šikmá, normála ({n})", n="; ".join(f"{v:.3g}" for v in plane.normal))
    return tr("{where}, křivek: {n}", where=where, n=plane.count)


def bounds(found: list[Found], tf: Transform) -> Box:
    paths = [f.paths[0].transformed(tf) for f in found]
    y0, z0, y1, z1 = (max((p.support(d) for p in paths), default=0.0) for d in ((-1, 0), (0, -1), (1, 0), (0, 1)))
    return -y0, -z0, y1, z1


class Preview(View):
    """Náhled tvarů. Klik tvar zapne nebo vypne."""

    def __init__(self, colors: dict):
        super().__init__(colors)
        self.found: list[Found] = []

    def show_found(self, found: list[Found], tf: Transform) -> None:
        self.found, self.tf = found, tf
        self.refit()

    def bounds(self) -> Box:
        return bounds(self.found, self.tf)

    def _path(self, path: Path) -> QPainterPath:
        return self.polyline(path.flatten(lambda _r: 0.2 / self.scale), path.closed)

    def _shape(self, found: Found) -> QPainterPath:
        out = QPainterPath()
        for path in found.paths:
            out.addPath(self._path(path))
        return out

    def at(self, q: QPointF) -> int:
        best, size = -1, math.inf
        for i, f in enumerate(self.found):
            hit = self._shape(f).contains(q) if f.closed else self.near(
                [self.to_screen(p) for p in f.paths[0].flatten(lambda _r: 0.2 / self.scale)], q)
            if hit and f.length < size:
                best, size = i, f.length
        return best

    def paint(self, painter: QPainter) -> None:
        for i, f in enumerate(self.found):
            self.style(painter, i, filled=f.closed)
            painter.drawPath(self._shape(f))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for f in self.found:
            for gaps, color in (([f.open_gap] if f.open_gap else [], "warn"), (f.joined, "principal")):
                for gap in gaps:
                    a, b = self.to_screen(gap.p), self.to_screen(gap.q)
                    r = max(9.0, math.hypot(a.x() - b.x(), a.y() - b.y()) / 2 + 5)
                    painter.setPen(QPen(QColor(self.colors[color]), 2))
                    painter.drawEllipse((a + b) / 2, r, r)


class CadDialog(QDialog):
    def __init__(self, cad: CadFile, document: Document, values: dict[str, float], colors: dict,
                 parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle(tr("Import z CADu: {name}", name=cad.name))
        self.resize(980, 640)
        self.cad, self.document, self.values = cad, document, values
        self.found: list[Found] = []

        self.planes = QComboBox()
        for plane in cad.planes:
            self.planes.addItem(plane_label(plane), plane)
        self.outside = QLabel(objectName="hint", wordWrap=True)
        self.placing = Placing()
        self.gap, self.t = QLineEdit("0"), QLineEdit("1")
        self.t_label = QLabel(tr("Tloušťka otevřených čar t [mm]"))
        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.list.setWordWrap(True)
        self.notice = QLabel(objectName="notice", wordWrap=True)
        self.join = QPushButton()

        grid = QGridLayout()
        grid.addWidget(QLabel(tr("Rovina řezu")), 0, 0)
        grid.addWidget(self.planes, 0, 1)
        grid.addWidget(QLabel(tr("Spojit mezery do [mm]")), 1, 0)
        grid.addWidget(self.gap, 1, 1)
        grid.addWidget(self.t_label, 2, 0)
        grid.addWidget(self.t, 2, 1)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                        | QDialogButtonBox.StandardButton.Cancel)
        self.insert = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.insert.setText(tr("Vložit"))
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("Zrušit"))
        side = QVBoxLayout()
        side.addLayout(grid)
        side.addWidget(self.outside)
        side.addWidget(self.list, 1)
        side.addWidget(self.notice)
        side.addWidget(self.join)
        side.addWidget(self.placing)
        side.addWidget(self.buttons)
        self.preview = Preview(colors)
        row = QHBoxLayout(self)
        row.addWidget(self.preview, 3)
        row.addLayout(side, 2)

        self.planes.currentIndexChanged.connect(self._recognise)
        self.gap.textChanged.connect(self._recognise)
        self.t.textChanged.connect(self._check)
        self.placing.changed.connect(self._place)
        self.join.clicked.connect(lambda: self.gap.setText(self.join.property("gap")))
        self.list.itemChanged.connect(self._marked)
        self.list.currentRowChanged.connect(self._show_current)
        self.preview.clicked.connect(self._toggle)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        self._recognise()

    # ── stav ────────────────────────────────────────────────────────────────

    def _number(self, field: QLineEdit, least: float) -> float | None:
        """Hodnota pole, nebo označené pole."""
        try:
            value = evaluate(field.text(), self.values)
            error = None if value >= least else tr("Hodnota nesmí být záporná.")
        except ExprError as e:
            value, error = None, str(e)
        mark_invalid(field, error)
        return None if error else value

    @property
    def transform(self) -> Transform:
        return self.placing.transform(lambda tf: bounds(self.found, tf))

    @property
    def chosen(self) -> list[Found]:
        return [f for i, f in enumerate(self.found) if self.list.item(i).checkState() == Qt.CheckState.Checked]

    def _recognise(self, *_args) -> None:
        gap = self._number(self.gap, 0.0)
        if gap is None:
            self.insert.setEnabled(False)
            return
        plane = self.planes.currentData()
        self.found = recognise(*self.cad.sections(plane), gap)
        outside = len(self.cad.curves) - int(self.cad.inside(plane).sum())
        self.outside.setText(tr("Mimo tuto rovinu leží křivek: {n}. Ty se nevloží.", n=outside))
        self.outside.setVisible(outside > 0)
        self.list.blockSignals(True)
        self.list.clear()
        for _ in self.found:
            item = QListWidgetItem()
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked)
            self.list.addItem(item)
        self.list.blockSignals(False)
        lines = any(not f.closed for f in self.found)
        self.t.setVisible(lines)
        self.t_label.setVisible(lines)
        sizes = sorted(f.open_gap.size for f in self.found if f.open_gap)
        self.notice.setVisible(bool(sizes))
        self.join.setVisible(bool(sizes))
        if sizes:
            # o kousek víc než největší z mezer podobné velikosti, ať se zavřou naráz
            most = max(s for s in sizes if s <= 10 * sizes[0])
            size = f"{_round_up(most):g}"
            self.notice.setText(tr("Obrys není uzavřený, chybí {size} mm. Místo je v náhledu v kroužku. "
                                   "Nespojený se vloží jako čára s tloušťkou.", size=f"{sizes[0]:.3g}"))
            self.join.setText(tr("Spojit mezery do {size} mm", size=size))
            self.join.setProperty("gap", size)
        self._check(first=True)
        self._place()

    def _check(self, *_args, first: bool = False) -> None:
        """Popisky a chyby tvarů; tvar, který nejde sestavit, se nejdřív odškrtne."""
        t = self._number(self.t, 0.0)
        self.list.blockSignals(True)
        for i, f in enumerate(self.found):
            item, bad = self.list.item(i), None
            if f.closed or t is not None:
                bad = problem(to_part(self.document, f, self.t.text()), self.values)
            y0, z0, y1, z1 = bounds([f], Transform())
            size = f"{y1 - y0:.4g} × {z1 - z0:.4g} mm"
            text = tr("Obrys {size}", size=size) if f.closed else tr(
                "Čára {size}, délka {length} mm", size=size, length=f"{f.length:.5g}")
            if len(f.paths) > 1:
                text += ", " + tr("děr: {n}", n=len(f.paths) - 1)
            if f.joined:
                text += "\n" + tr("Spojeno, největší mezera {size} mm.",
                                  size=f"{max(g.size for g in f.joined):.3g}")
            if bad:
                text += "\n" + bad
            item.setText(text)
            item.setData(Qt.ItemDataRole.UserRole, bad)
            item.setData(Qt.ItemDataRole.ForegroundRole, QColor(self.preview.colors["danger_fg"]) if bad else None)
            if first and bad:
                item.setCheckState(Qt.CheckState.Unchecked)
        self.list.blockSignals(False)
        self._marked()

    def _marked(self, *_args) -> None:
        rows = [self.list.item(i) for i in range(self.list.count())]
        on = {i for i, r in enumerate(rows) if r.checkState() == Qt.CheckState.Checked}
        self.preview.on = on
        self.preview.update()
        bad = any(rows[i].data(Qt.ItemDataRole.UserRole) for i in on) or self.gap.property("invalid")
        lines = any(not self.found[i].closed for i in on)
        self.insert.setEnabled(bool(on) and not bad and not (lines and self.t.property("invalid")))

    def _show_current(self, row: int) -> None:
        self.preview.current = row
        self.preview.update()

    def _toggle(self, i: int) -> None:
        item = self.list.item(i)
        self.list.setCurrentRow(i)
        item.setCheckState(Qt.CheckState.Unchecked if item.checkState() == Qt.CheckState.Checked
                           else Qt.CheckState.Checked)

    def _place(self, *_args) -> None:
        self.preview.show_found(self.found, self.transform)

    def add_to(self, document: Document) -> list[str]:
        """Vloží vybrané tvary jako díly a vrátí je."""
        added = []
        for f in self.chosen:
            part = to_part(document, f, self.t.text().strip(), self.transform)
            document.parts[part.id] = part
            added.append(part.id)
        return added


def _round_up(value: float) -> float:
    step = 10.0 ** math.floor(math.log10(value))
    return math.ceil(value / step * 1.0001) * step
