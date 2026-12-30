"""Společné části dialogů importu: náhled s posunem a přiblížením a natočení vkládaných tvarů."""
from __future__ import annotations

import math
from collections.abc import Callable, Sequence

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QCheckBox, QGridLayout, QPushButton, QWidget

from ..geometry.curves import Pt, Transform
from ..i18n import tr

Box = tuple[float, float, float, float]


class View(QWidget):
    """Náhled. Kolečko přibližuje, tažení posouvá, klik vybere položku; co se kreslí, určí potomek."""
    clicked = Signal(int)

    def __init__(self, colors: dict):
        super().__init__()
        self.colors = colors
        self.on: set[int] = set()
        self.current = -1
        self.tf = Transform()
        self.scale, self._offset = 1.0, QPointF()
        self._press: QPointF | None = None
        self._moved = self._own_view = False
        self.setMinimumSize(420, 380)

    # ── doplní potomek ──────────────────────────────────────────────────────

    def bounds(self) -> Box:
        raise NotImplementedError

    def at(self, q: QPointF) -> int:
        raise NotImplementedError

    def paint(self, painter: QPainter) -> None:
        raise NotImplementedError

    # ── zobrazení ───────────────────────────────────────────────────────────

    def refit(self) -> None:
        self._own_view = False
        self._fit()
        self.update()

    def refresh(self) -> None:
        """Nový obsah; pohled, který si uživatel nastavil, zůstane."""
        if not self._own_view:
            self._fit()
        self.update()

    def _fit(self) -> None:
        y0, z0, y1, z1 = self.bounds()
        width, height = max(y1 - y0, 1e-3), max(z1 - z0, 1e-3)
        self.scale = min((self.width() - 60) / width, (self.height() - 60) / height)
        self._offset = QPointF(self.width() / 2 - (y0 + y1) / 2 * self.scale,
                               self.height() / 2 + (z0 + z1) / 2 * self.scale)

    def resizeEvent(self, _event) -> None:
        if not self._own_view:
            self._fit()

    def to_screen(self, p: Pt) -> QPointF:
        y, z = self.tf.apply(p)
        return QPointF(self._offset.x() + y * self.scale, self._offset.y() - z * self.scale)

    def polyline(self, points: Sequence[Pt], closed: bool) -> QPainterPath:
        out = QPainterPath()
        for i, p in enumerate(points):
            (out.lineTo if i else out.moveTo)(self.to_screen(p))
        if closed:
            out.closeSubpath()
        return out

    @staticmethod
    def near(points: Sequence[QPointF], q: QPointF) -> bool:
        """Leží bod do pěti pixelů od lomené čáry?"""
        spot = QRectF(q.x() - 5, q.y() - 5, 10, 10)
        for a, b in zip(points, points[1:], strict=False):
            piece = QPainterPath(a)
            piece.lineTo(b)
            if piece.intersects(spot):
                return True
        return False

    def style(self, painter: QPainter, i: int, filled: bool, width: float = 0.0) -> None:
        """Pero a výplň položky podle toho, jestli je zapnutá a vybraná."""
        on, now = i in self.on, i == self.current
        painter.setPen(QPen(QColor(self.colors["chosen_line" if now else "part_line" if on else "ghost"]),
                            max(2.2 if now else 1.4, width),
                            Qt.PenStyle.SolidLine if on else Qt.PenStyle.DashLine, Qt.PenCapStyle.FlatCap))
        painter.setBrush(QColor(self.colors["chosen" if now else "part"]) if on and filled
                         else Qt.BrushStyle.NoBrush)

    # ── myš ─────────────────────────────────────────────────────────────────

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
            i = self.at(e.position())
            if i >= 0:
                self.clicked.emit(i)
        self._press = None

    def wheelEvent(self, e) -> None:
        factor, q = 1.0015 ** e.angleDelta().y(), e.position()
        self.scale *= factor
        self._offset = q + (self._offset - q) * factor
        self._own_view = True
        self.update()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(self.colors["canvas"]))
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.paint(painter)
        painter.end()


class Placing(QWidget):
    """Otočení, zrcadlení a posun vkládaných tvarů k počátku."""
    changed = Signal()

    def __init__(self):
        super().__init__()
        self._turn, self._mirror = 0, False
        self.turn, self.mirror = QPushButton(tr("Otočit o 90°")), QPushButton(tr("Zrcadlit"))
        self.to_origin = QCheckBox(tr("Posunout k počátku os"))
        grid = QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.addWidget(self.turn, 0, 0)
        grid.addWidget(self.mirror, 0, 1)
        grid.setColumnStretch(2, 1)
        grid.addWidget(self.to_origin, 1, 0, 1, 3)
        self.turn.clicked.connect(self._rotate)
        self.mirror.clicked.connect(self._flip)
        self.to_origin.toggled.connect(lambda _on: self.changed.emit())

    def _rotate(self) -> None:
        self._turn = (self._turn + 1) % 4
        self.changed.emit()

    def _flip(self) -> None:
        self._mirror, self._turn = not self._mirror, -self._turn % 4      # zrcadlí se to, co je vidět
        self.changed.emit()

    def transform(self, bounds: Callable[[Transform], Box]) -> Transform:
        tf = Transform(self._turn * math.pi / 2, mirror=self._mirror)
        if self.to_origin.isChecked():
            y, z, _, _ = bounds(tf)
            tf = Transform(tf.angle, -y, -z, tf.mirror)
        return tf
