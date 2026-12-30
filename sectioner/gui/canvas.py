"""Kreslicí plocha: zobrazení průřezu, přiblížení a předávání myši zvolenému nástroji."""
from __future__ import annotations

import math
from collections.abc import Collection

import shapely
from PySide6.QtCore import QLineF, QPoint, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QContextMenuEvent,
    QKeyEvent,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QPolygonF,
    QTransform,
    QWheelEvent,
)
from PySide6.QtWidgets import QWidget

from ..geometry.curves import Pt
from ..model.array import nice_step
from ..model.document import part_of, piece_id
from ..model.resolve import ResolvedPart
from ..model.shapes import BuiltShape
from ..model.snapping import SnapOptions
from . import theme
from .session import Session

REACH = 8.0            # dosah přichycení a kliknutí v obrazových bodech
MIN_SCALE, MAX_SCALE = 1e-3, 1e5


class Canvas(QWidget):
    cursor_moved = Signal(object)            # poloha (y, z), nebo None mimo plátno
    tool_changed = Signal()
    message = Signal(str)                    # proč něco nešlo
    placed = Signal(str)                     # položený nový díl
    menu_requested = Signal(QPoint)          # pravé tlačítko; poloha na obrazovce

    def __init__(self, session: Session, parent: QWidget | None = None):
        super().__init__(parent)
        from .tools import SelectTool
        self.session = session
        self.scale = 8.0                     # obrazových bodů na mm
        self.offset = QPointF(0, 0)          # poloha počátku od středu plátna
        self.colors = theme.tokens("grey")
        self.snap_enabled = True
        self.grid_enabled = True
        self.fixed_grid = 0.0                # 0 = krok podle přiblížení
        self.show_marks = True
        self._paths: dict[tuple[int, int], tuple[BuiltShape, QPainterPath]] = {}
        self._pan: QPointF | None = None
        self._home = SelectTool(self)
        self.tool = self._home
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumSize(320, 240)
        session.changed.connect(self._on_changed)
        session.interrupted.connect(self._on_interrupted)
        session.torsion_changed.connect(self.update)
        session.selection_changed.connect(self._on_changed)

    # ── převody a přiblížení ────────────────────────────────────────────────

    def to_screen(self, p: Pt) -> QPointF:
        return QPointF(self.width() / 2 + self.offset.x() + p[0] * self.scale,
                       self.height() / 2 + self.offset.y() - p[1] * self.scale)

    def to_world(self, q: QPointF) -> Pt:
        return ((q.x() - self.width() / 2 - self.offset.x()) / self.scale,
                (self.height() / 2 + self.offset.y() - q.y()) / self.scale)

    def zoom_at(self, q: QPointF, factor: float) -> None:
        held = self.to_world(q)
        self.scale = min(max(self.scale * factor, MIN_SCALE), MAX_SCALE)
        moved = self.to_screen(held)
        self.offset += q - moved
        self.update()

    def bounds(self) -> tuple[float, float, float, float] | None:
        boxes = [p.polygon.bounds for p in self.session.resolved.bodies.values()]
        if not boxes:
            return None
        lows, highs = zip(*((b[:2], b[2:]) for b in boxes), strict=True)
        return (*map(min, zip(*lows, strict=True)), *map(max, zip(*highs, strict=True)))

    def fit(self) -> None:
        y0, z0, y1, z1 = self.bounds() or (-50.0, -40.0, 50.0, 40.0)
        room_y, room_z = max(self.width() - 90, 50), max(self.height() - 90, 50)
        size = max((y1 - y0) / room_y, (z1 - z0) / room_z, 1e-6)
        self.scale = min(max(1 / size, MIN_SCALE), MAX_SCALE)
        self.offset = QPointF(-(y0 + y1) / 2 * self.scale, (z0 + z1) / 2 * self.scale)
        self.update()

    @property
    def grid_step(self) -> float:
        """Krok mřížky; stálý krok se při velkém oddálení zdvojnásobuje, aby byl vidět."""
        if self.fixed_grid:
            step = self.fixed_grid
            while step * self.scale < 5:
                step *= 2
            return step
        return nice_step(14 / self.scale)

    def snap_options(self, modifiers: Qt.KeyboardModifier) -> SnapOptions:
        free = bool(modifiers & Qt.KeyboardModifier.AltModifier)
        straight = bool(modifiers & Qt.KeyboardModifier.ShiftModifier)
        return SnapOptions(reach=REACH / self.scale, tidy=nice_step((0.5 if free else 3) / self.scale),
                           grid=self.grid_step if self.grid_enabled and not free else 0.0,
                           targets=self.snap_enabled and not free and not straight)

    # ── co je pod kurzorem ──────────────────────────────────────────────────

    def part_at(self, p: Pt) -> str | None:
        found = self.item_at(p)
        return found and part_of(found)

    def item_at(self, p: Pt) -> str | None:
        """Díl nebo kus řady pod kurzorem. Z více překrytých vyhraje nejmenší, jinak nejbližší hrana."""
        point = shapely.Point(p)
        inside, near = [], []
        for pid, part in self.session.resolved.bodies.items():
            d = part.polygon.distance(point)
            if d == 0:
                inside.append((part.polygon.area, pid))
            elif d * self.scale <= REACH / 2:
                near.append((d, pid))
        found = min(inside or near, default=None)
        return found[1] if found else None

    def snap_point(self, p: Pt, modifiers, skip: Collection[str] = ()) -> tuple[Pt, bool]:
        """Bod přichycený na díly nebo mřížku a zda jde o bod dílu."""
        o = self.snap_options(modifiers)
        bodies = self.session.resolved.bodies.values() if o.targets else ()
        parts = [q for q in bodies if part_of(q.id) not in skip]
        spots = [(math.dist(p, q), q) for part in parts for q in part.points.values()]
        best = min([*spots, (math.dist(p, (0.0, 0.0)), (0.0, 0.0))] if o.targets else [(math.inf, p)])
        if best[0] <= o.reach:
            return best[1], True
        for part in parts:
            for edge in part.edges.values():
                d1, d2 = edge.project(p, "mid")
                if edge.length > 1e-9 and abs(d1) <= edge.length / 2 and abs(d2) <= o.reach / 2:
                    return edge.frame("mid", d1).origin, True
        step = o.grid or o.tidy
        return (round(p[0] / step) * step, round(p[1] / step) * step), False

    # ── nástroje ────────────────────────────────────────────────────────────

    def set_tool(self, tool=None) -> None:
        """Přepne nástroj; bez argumentu se vrátí k výběru."""
        old, self.tool = self.tool, tool or self._home
        old.leave()
        self.setCursor(self.tool.cursor)
        self.tool_changed.emit()
        self.update()

    def edit_outline(self, part_id: str) -> None:
        from .outline_editor import NodeTool
        self.set_tool()                          # předchozí úprava nejdřív skončí
        self.set_tool(NodeTool(self, part_id, self.message.emit))

    def draw_outline(self, host: str | None = None, line: bool = False) -> None:
        from .outline_editor import DrawTool
        self.set_tool(DrawTool(self, host, self.message.emit, line))

    def _on_interrupted(self) -> None:
        self.tool.interrupt()

    def _on_changed(self) -> None:
        self.tool.model_changed()
        self.update()

    def mousePressEvent(self, e: QMouseEvent) -> None:
        self.setFocus()
        if e.button() == Qt.MouseButton.MiddleButton:
            self._pan = e.position()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        else:
            self.tool.press(e)

    def mouseMoveEvent(self, e: QMouseEvent) -> None:
        if self._pan is not None:
            self.offset += e.position() - self._pan
            self._pan = e.position()
            self.update()
            return
        self.cursor_moved.emit(self.to_world(e.position()))
        self.tool.move(e)

    def mouseReleaseEvent(self, e: QMouseEvent) -> None:
        if e.button() == Qt.MouseButton.MiddleButton:
            self._pan = None
            self.setCursor(self.tool.cursor)
        else:
            self.tool.release(e)

    def mouseDoubleClickEvent(self, e: QMouseEvent) -> None:
        self.tool.double_click(e)

    def leaveEvent(self, e) -> None:
        self.cursor_moved.emit(None)

    def contextMenuEvent(self, e: QContextMenuEvent) -> None:
        """Myš obslouží nástroj, protože pravým tlačítkem se taky ruší; tady jen klávesa nabídky."""
        if e.reason() == QContextMenuEvent.Reason.Keyboard and self.tool is self._home:
            self.menu_requested.emit(e.globalPos())
        e.accept()

    def wheelEvent(self, e: QWheelEvent) -> None:
        self.zoom_at(e.position(), 1.0015 ** e.angleDelta().y())

    def keyPressEvent(self, e: QKeyEvent) -> None:
        if not self.tool.key(e):
            super().keyPressEvent(e)

    def focusNextPrevChild(self, forward: bool) -> bool:
        return False if self.tool.wants_tab else super().focusNextPrevChild(forward)

    # ── kreslení ────────────────────────────────────────────────────────────

    def _view(self) -> QTransform:
        o = self.to_screen((0.0, 0.0))
        return QTransform(self.scale, 0, 0, -self.scale, o.x(), o.y())

    def _shape_path(self, part: ResolvedPart) -> QPainterPath:
        """Obrys v místních osách, tak jemný, jak je při daném přiblížení vidět."""
        level = math.ceil(math.log2(self.scale))
        key = (id(part.shape), level)
        if key not in self._paths:
            if len(self._paths) > 3000:
                self._paths.clear()
            path = QPainterPath()
            for contour in part.shape.region.contours:
                pts = contour.flatten(lambda r: 0.2 / 2.0**level)
                path.addPolygon(QPolygonF([QPointF(*p) for p in pts]))
                path.closeSubpath()
            self._paths[key] = (part.shape, path)
        return self._paths[key][1]

    def part_path(self, part: ResolvedPart) -> QPainterPath:
        """Obrys dílu v obrazových bodech."""
        tf = part.transform
        (a, b), (c, d) = tf.direction((1.0, 0.0)), tf.direction((0.0, 1.0))
        return (QTransform(a, b, c, d, tf.dy, tf.dz) * self._view()).map(self._shape_path(part))

    def geometry_path(self, geom) -> QPainterPath:
        path = QPainterPath()
        for polygon in getattr(geom, "geoms", [geom]):
            for ring in (polygon.exterior, *polygon.interiors):
                path.addPolygon(QPolygonF([QPointF(*p) for p in ring.coords]))
                path.closeSubpath()
        return self._view().map(path)

    def pen(self, color: str, width: float = 1.0, style: Qt.PenStyle = Qt.PenStyle.SolidLine) -> QPen:
        pen = QPen(QColor(self.colors[color]), width, style)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        return pen

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(self.colors["canvas"]))
        self._paint_grid(painter)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        self._paint_parts(painter)
        if self.show_marks and self.session.properties:
            self._paint_marks(painter)
        self._paint_warnings(painter)
        self.tool.paint(painter)
        painter.end()

    def _paint_grid(self, painter: QPainter) -> None:
        y0, z1 = self.to_world(QPointF(0, 0))
        y1, z0 = self.to_world(QPointF(self.width(), self.height()))
        step = self.grid_step
        if self.grid_enabled:
            minor, major = [], []
            for i in range(math.ceil(y0 / step), math.floor(y1 / step) + 1):
                x = round(self.to_screen((i * step, 0)).x()) + 0.5
                (minor if i % 5 else major).append(QLineF(x, 0, x, self.height()))
            for i in range(math.ceil(z0 / step), math.floor(z1 / step) + 1):
                y = round(self.to_screen((0, i * step)).y()) + 0.5
                (minor if i % 5 else major).append(QLineF(0, y, self.width(), y))
            for lines, color in ((minor, "grid"), (major, "grid_major")):
                painter.setPen(self.pen(color))
                painter.drawLines(lines)
        o = self.to_screen((0.0, 0.0))
        x, y = round(o.x()) + 0.5, round(o.y()) + 0.5
        painter.setPen(self.pen("axes"))
        painter.drawLines([QLineF(x, 0, x, self.height()), QLineF(0, y, self.width(), y)])
        painter.setPen(self.pen("text2"))
        painter.drawText(QPointF(self.width() - 14, y - 5), "y")
        painter.drawText(QPointF(x + 5, 13), "z")

    def _paint_parts(self, painter: QPainter) -> None:
        res, asm = self.session.resolved, self.session.resolved.assembly
        chosen, top, bodies = set(self.session.selection), set(asm.top), res.bodies
        for item in asm.top:
            on = part_of(item) in chosen
            fill = QColor(self.colors["chosen" if on else "part"])
            fill.setAlphaF(0.85)
            painter.setBrush(fill)
            painter.setPen(self.pen("chosen_line" if on else "part_line", 1.6 if on else 1.1))
            painter.drawPath(self.part_path(bodies[item]) if item in bodies
                             else self.geometry_path(asm.items[item]))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for pid, part in bodies.items():
            if pid not in top:
                on = part_of(pid) in chosen
                painter.setPen(self.pen("chosen_line", 1.8) if on
                               else self.pen("ghost", 1, Qt.PenStyle.DashLine))
                painter.drawPath(self.part_path(part))
        piece = len(chosen) == 1 and res.copies.get(piece_id(*chosen, self.session.piece))
        if piece:
            painter.setPen(self.pen("snap", 2.2))
            painter.drawPath(self.part_path(piece))

    def _paint_marks(self, painter: QPainter) -> None:
        p = self.session.properties
        c = (p.cy, p.cz)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(self.pen("axes", 1, Qt.PenStyle.DotLine))
        corner = self.to_screen((p.cy + p.y_left, p.cz + p.z_top))
        painter.drawRect(QRectF(corner, self.to_screen((p.cy + p.y_right, p.cz + p.z_bot))))
        if p.alpha is not None:
            a = math.radians(p.alpha)
            painter.setPen(self.pen("principal", 1, Qt.PenStyle.DashDotLine))
            size = max(p.y_right - p.y_left, p.z_top - p.z_bot) * 0.52 + 18 / self.scale
            for label, dy, dz in (("1", math.cos(a), math.sin(a)), ("2", -math.sin(a), math.cos(a))):
                end = self.to_screen((c[0] + dy * size, c[1] + dz * size))
                painter.drawLine(self.to_screen((c[0] - dy * size, c[1] - dz * size)), end)
                painter.drawText(end + QPointF(4, -4), label)
        q = self.to_screen(c)
        painter.setPen(self.pen("centroid", 1.6))
        painter.drawEllipse(q, 5, 5)
        painter.drawLines([QLineF(q.x() - 8, q.y(), q.x() + 8, q.y()), QLineF(q.x(), q.y() - 8, q.x(), q.y() + 8)])
        t = self.session.torsion
        if t and t.y_sc is not None and t.z_sc is not None:
            s = self.to_screen((t.y_sc, t.z_sc))
            painter.setPen(self.pen("shear", 1.6))
            painter.drawPolygon(QPolygonF([s + QPointF(*d) for d in ((0, -6), (6, 0), (0, 6), (-6, 0))]))
            painter.drawPoint(s)

    def _paint_warnings(self, painter: QPainter) -> None:
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(self.pen("warn", 2))
        asm = self.session.resolved.assembly
        spots = [c.where for c in asm.warnings]
        spots += [asm.parts[pid].points["centroid"] for pid in asm.unsupported]
        for spot in spots:
            painter.drawEllipse(self.to_screen(spot), 11, 11)

    def paint_handle(self, painter: QPainter, p: Pt, active: bool = False, round_: bool = False) -> None:
        q, r = self.to_screen(p), 5.0 if active else 3.5
        painter.setPen(self.pen("snap" if active else "chosen_line", 1.4))
        painter.setBrush(QColor(self.colors["snap" if active else "s2"]))
        box = QRectF(q.x() - r, q.y() - r, 2 * r, 2 * r)
        if round_:
            painter.drawEllipse(box)
        else:
            painter.drawRect(box)

    def paint_label(self, painter: QPainter, q: QPointF, text: str) -> None:
        """Popisek u kurzoru na podkladu, aby byl čitelný nad kresbou."""
        box = painter.fontMetrics().boundingRect(text).adjusted(-5, -3, 5, 3)
        x = min(q.x() + 14, self.width() - box.width() - 4)
        y = max(q.y() - 14, box.height() + 4)
        rect = QRectF(x, y - box.height(), box.width(), box.height())
        painter.setPen(self.pen("border_strong"))
        painter.setBrush(QColor(self.colors["s2"]))
        painter.drawRoundedRect(rect, 3, 3)
        painter.setPen(self.pen("text"))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, text)
