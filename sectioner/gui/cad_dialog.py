"""Import křivek z CADu: výběr roviny, nalezené tvary, mezery a náhled."""
from __future__ import annotations

import math

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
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

Box = tuple[float, float, float, float]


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


class Preview(QWidget):
    """Náhled tvarů. Klik tvar zapne nebo vypne, kolečko přibližuje, tažení posouvá."""
    clicked = Signal(int)

    def __init__(self, colors: dict):
        super().__init__()
        self.colors = colors
        self.found: list[Found] = []
        self.on: set[int] = set()
        self.current = -1
        self.tf = Transform()
        self._scale, self._offset = 1.0, QPointF()
        self._press: QPointF | None = None
        self._moved = self._own_view = False
        self.setMinimumSize(420, 380)

    def show_found(self, found: list[Found], tf: Transform) -> None:
        self.found, self.tf, self._own_view = found, tf, False
        self._fit()
        self.update()

    def _fit(self) -> None:
        y0, z0, y1, z1 = bounds(self.found, self.tf)
        width, height = max(y1 - y0, 1e-3), max(z1 - z0, 1e-3)
        self._scale = min((self.width() - 60) / width, (self.height() - 60) / height)
        self._offset = QPointF(self.width() / 2 - (y0 + y1) / 2 * self._scale,
                               self.height() / 2 + (z0 + z1) / 2 * self._scale)

    def resizeEvent(self, _event) -> None:
        if not self._own_view:
            self._fit()

    def to_screen(self, p) -> QPointF:
        y, z = self.tf.apply(p)
        return QPointF(self._offset.x() + y * self._scale, self._offset.y() - z * self._scale)

    def _path(self, path: Path) -> QPainterPath:
        out = QPainterPath()
        for i, p in enumerate(path.flatten(lambda _r: 0.2 / self._scale)):
            (out.lineTo if i else out.moveTo)(self.to_screen(p))
        if path.closed:
            out.closeSubpath()
        return out

    def _shape(self, found: Found) -> QPainterPath:
        out = QPainterPath()
        for path in found.paths:
            out.addPath(self._path(path))
        return out

    def _at(self, q: QPointF) -> int:
        spot = QRectF(q.x() - 5, q.y() - 5, 10, 10)
        best, size = -1, math.inf
        for i, f in enumerate(self.found):
            shape = self._shape(f)
            hit = shape.contains(q) if f.closed else self._near(f.paths[0], spot)
            if hit and f.length < size:
                best, size = i, f.length
        return best

    def _near(self, path: Path, spot: QRectF) -> bool:
        pts = [self.to_screen(p) for p in path.flatten(lambda _r: 0.2 / self._scale)]
        for a, b in zip(pts, pts[1:], strict=False):
            piece = QPainterPath(a)
            piece.lineTo(b)
            if piece.intersects(spot):
                return True
        return False

    def mousePressEvent(self, e) -> None:
        self._press, self._moved = e.position(), False

    def mouseMoveEvent(self, e) -> None:
        if self._press is None or (not self._moved and (e.position() - self._press).manhattanLength() < 5):
            return
        self._offset += e.position() - self._press
        self._press, self._moved, self._own_view = e.position(), True, True
        self.update()

    def mouseReleaseEvent(self, e) -> None:
        if self._press is not None and not self._moved:
            i = self._at(e.position())
            if i >= 0:
                self.clicked.emit(i)
        self._press = None

    def wheelEvent(self, e) -> None:
        factor, q = 1.0015 ** e.angleDelta().y(), e.position()
        self._scale *= factor
        self._offset = q + (self._offset - q) * factor
        self._own_view = True
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(self.colors["canvas"]))
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        for i, f in enumerate(self.found):
            on, now = i in self.on, i == self.current
            painter.setPen(QPen(QColor(self.colors["chosen_line" if now else "part_line" if on else "ghost"]),
                                2.2 if now else 1.4, Qt.PenStyle.SolidLine if on else Qt.PenStyle.DashLine))
            fill = on and f.closed
            painter.setBrush(QColor(self.colors["chosen" if now else "part"]) if fill else Qt.BrushStyle.NoBrush)
            painter.drawPath(self._shape(f))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for f in self.found:
            for gaps, color in (([f.open_gap] if f.open_gap else [], "warn"), (f.joined, "principal")):
                for gap in gaps:
                    a, b = self.to_screen(gap.p), self.to_screen(gap.q)
                    r = max(9.0, math.hypot(a.x() - b.x(), a.y() - b.y()) / 2 + 5)
                    painter.setPen(QPen(QColor(self.colors[color]), 2))
                    painter.drawEllipse((a + b) / 2, r, r)
        painter.end()


class CadDialog(QDialog):
    def __init__(self, cad: CadFile, document: Document, values: dict[str, float], colors: dict,
                 parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle(tr("Import z CADu: {name}", name=cad.name))
        self.resize(980, 640)
        self.cad, self.document, self.values = cad, document, values
        self.found: list[Found] = []
        self._turn, self._mirror = 0, False

        self.planes = QComboBox()
        for plane in cad.planes:
            self.planes.addItem(plane_label(plane), plane)
        self.outside = QLabel(objectName="hint", wordWrap=True)
        turn = QPushButton(tr("Otočit o 90°"))
        mirror = QPushButton(tr("Zrcadlit"))
        self.to_origin = QCheckBox(tr("Posunout k počátku os"))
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
        turns = QHBoxLayout()
        turns.addWidget(turn)
        turns.addWidget(mirror)
        turns.addStretch(1)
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
        side.addLayout(turns)
        side.addWidget(self.to_origin)
        side.addWidget(self.buttons)
        self.preview = Preview(colors)
        row = QHBoxLayout(self)
        row.addWidget(self.preview, 3)
        row.addLayout(side, 2)

        self.planes.currentIndexChanged.connect(self._recognise)
        self.gap.textChanged.connect(self._recognise)
        self.t.textChanged.connect(self._check)
        turn.clicked.connect(self._rotate)
        mirror.clicked.connect(self._flip)
        self.to_origin.toggled.connect(self._place)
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
        tf = Transform(self._turn * math.pi / 2, mirror=self._mirror)
        if self.to_origin.isChecked():
            y, z, _, _ = bounds(self.found, tf)
            tf = Transform(tf.angle, -y, -z, tf.mirror)
        return tf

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

    def _rotate(self) -> None:
        self._turn = (self._turn + 1) % 4
        self._place()

    def _flip(self) -> None:
        self._mirror, self._turn = not self._mirror, -self._turn % 4      # zrcadlí se to, co je vidět
        self._place()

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
