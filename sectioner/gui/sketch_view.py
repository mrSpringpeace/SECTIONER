"""Kóty a značky vazeb na plátně: kde leží, co na nich stojí a na kterou se kliklo."""
from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field

from PySide6.QtCore import QPointF, QRectF, QSizeF, Qt
from PySide6.QtGui import QColor, QFocusEvent, QFontMetricsF, QKeyEvent, QPainter
from PySide6.QtWidgets import QLineEdit

from ..geometry.curves import Transform
from ..model.document import Outline, Rule
from ..model.expr import format_number, is_plain_number
from ..model.sketch import CENTER, DIMENSIONS, Given, Sketch
from .fields import mark_invalid

MARKS = {"horizontal": "H", "vertical": "V", "parallel": "∥", "perpendicular": "⊥", "tangent": "T", "equal": "=",
         "concentric": "◎", "on": "•", "fix": "■"}
_TIGHT = 34          # kratší hrana na obrazovce značky neukazuje, dokud není vybraná


@dataclass
class Label:
    """Popisek jedné vazby. Vazba dvou hran má značku u obou."""
    rule: Rule
    text: str
    box: QRectF
    lines: list[tuple[QPointF, QPointF]] = field(default_factory=list)


def _unit(a: QPointF, b: QPointF) -> QPointF:
    size = math.hypot(b.x() - a.x(), b.y() - a.y())
    return (b - a) / size if size > 1e-9 else QPointF(1, 0)


class ValueEntry(QLineEdit):
    """Hodnota kóty psaná přímo na plátně. Enter nebo klik jinam ji zapíše, Esc nechá původní."""

    def __init__(self, canvas, rule: Rule, box: QRectF, commit: Callable[[str], str | None],
                 done: Callable[[], None]):
        super().__init__(rule.value, canvas)
        self.rule = rule.id
        self._commit, self._done, self._open = commit, done, True
        self.setFixedWidth(110)
        self.adjustSize()
        at = box.center() - QPointF(self.width() / 2, self.height() / 2)
        self.move(int(max(0, min(at.x(), canvas.width() - self.width()))),
                  int(max(0, min(at.y(), canvas.height() - self.height()))))
        self.show()
        self.setFocus()
        self.selectAll()

    def close_entry(self) -> None:
        if self._open:
            self._open = False
            self._done()

    def finish(self) -> None:
        """Zapíše hodnotu a zavře pole; odmítnutou hodnotu zahodí."""
        if self._open:
            self._accept()
            self.close_entry()

    def _accept(self) -> str | None:
        self._open = False                       # zápis překreslí plátno a pole nesmí zapsat podruhé
        error = self._commit(self.text().strip())
        self._open = True
        return error

    def keyPressEvent(self, e: QKeyEvent) -> None:
        if e.key() == Qt.Key.Key_Escape:
            self.close_entry()
        elif e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            error = self._accept()
            mark_invalid(self, error)
            if not error:
                self.close_entry()
        else:
            super().keyPressEvent(e)

    def focusOutEvent(self, e: QFocusEvent) -> None:
        super().focusOutEvent(e)
        away = Qt.FocusReason.ActiveWindowFocusReason, Qt.FocusReason.PopupFocusReason
        if e.reason() not in away:
            self.finish()


class Layout:
    """Rozloží popisky tak, aby se nekryly."""

    def __init__(self, canvas, g: Given, outline: Outline, tf: Transform, metrics: QFontMetricsF,
                 picked: set[str]):
        self.canvas, self.tf, self.metrics = canvas, tf, metrics
        self.sketch = Sketch(g)
        self.labels: list[Label] = []
        spots = [self.spot(n) for n in self.sketch.at]
        self.taken = [QRectF(p.x() - 5, p.y() - 5, 10, 10) for p in spots]      # uzly zůstanou vidět
        self.middle = QPointF(sum(p.x() for p in spots) / len(spots), sum(p.y() for p in spots) / len(spots))
        for rule in outline.rules:
            if rule.kind in DIMENSIONS:
                self._dimension(rule)
        for rule in outline.rules:
            if rule.kind not in DIMENSIONS:
                self._mark(rule, picked)

    def spot(self, name: str) -> QPointF:
        return self.canvas.to_screen(self.tf.apply(self.sketch.point(name, self.sketch.x0)))

    def edge_middle(self, edge: str) -> QPointF:
        a, b = self.sketch.edges[edge]
        k = self.sketch.bulge(edge, self.sketch.x0) if not self.sketch.is_line(edge) else 0.0
        (py, pz), (qy, qz) = (self.sketch.point(n, self.sketch.x0) for n in (a, b))
        return self.canvas.to_screen(self.tf.apply(((py + qy) / 2 + (qz - pz) * k / 2,
                                                    (pz + qz) / 2 - (qy - py) * k / 2)))

    def _free_box(self, center: QPointF, text: str, step: QPointF, near: bool = False) -> QRectF:
        """Místo popisku; dokud se kryje s jiným nebo s uzlem, posouvá se o ``step``. S ``near`` hledá nejbližší
        volné místo všemi směry, takže značka zůstane u své hrany."""
        size = self.metrics.boundingRect(text)
        width, height = max(size.width() + 8, 15.0), size.height() + 2
        corner = center - QPointF(width / 2, height / 2)
        side = QPointF(-step.y(), step.x())
        moves = [step * i for i in range(12)]
        if near:
            moves = sorted((step * (i / 2) + side * (k / 2) for i in range(-6, 7) for k in range(-6, 7)),
                           key=lambda p: round(math.hypot(p.x(), p.y()), 6))
        for move in moves:
            box = QRectF(corner + move, QSizeF(width, height))
            if not any(box.intersects(other) for other in self.taken):
                break
        self.taken.append(box)
        return box

    def _outward(self, p: QPointF, along: QPointF) -> QPointF:
        """Kolmice, která vede od středu obrysu."""
        out = QPointF(-along.y(), along.x())
        away = p - self.middle
        return out if out.x() * away.x() + out.y() * away.y() >= 0 else -out

    def _text(self, rule: Rule) -> str:
        value = format_number(float(f"{self.sketch.measure(rule.kind, rule.a, rule.b):.6g}"))
        text = {"radius": f"R {value}", "angle": f"{value}°"}.get(rule.kind, value)
        return text if is_plain_number(rule.value) else f"{rule.value} = {text}"

    def _dimension(self, rule: Rule) -> None:
        text, sketch = self._text(rule), self.sketch
        if rule.kind in ("length", "dy", "dz"):
            p, q = self.spot(rule.a), self.spot(rule.b)
            along = _unit(p, q)
            if rule.kind != "length":            # směr měření je osa dílu, i když je díl otočený
                axis = (1.0, 0.0) if rule.kind == "dy" else (0.0, 1.0)
                y, z = self.tf.direction(axis)
                along = QPointF(y, -z)
            out = self._outward((p + q) / 2, along)
            reach = max(p.x() * out.x() + p.y() * out.y(), q.x() * out.x() + q.y() * out.y()) + 24
            ends = [s + out * (reach - s.x() * out.x() - s.y() * out.y()) for s in (p, q)]
            start = (ends[0] + ends[1]) / 2
            box = self._free_box(start, text, out * 19)
            shift = out * ((box.center() - start).x() * out.x() + (box.center() - start).y() * out.y())
            ends = [e + shift for e in ends]
            lines = [(p, ends[0]), (q, ends[1]), (ends[0], ends[1])]
        elif rule.kind == "gap":
            p, (a, b) = self.spot(rule.a), (self.spot(n) for n in sketch.edges[rule.b])
            along = _unit(a, b)
            t = (p - a).x() * along.x() + (p - a).y() * along.y()
            foot = a + along * t
            box = self._free_box((p + foot) / 2, text, along * 17)
            lines = [(p, foot)]
            if not 0 <= t <= math.hypot(b.x() - a.x(), b.y() - a.y()):
                lines.append((a if t < 0 else b, foot))
        elif rule.kind == "radius":
            middle, center = self.edge_middle(rule.a), self.spot(rule.a + CENTER)
            inward = _unit(middle, center)
            far = math.hypot(center.x() - middle.x(), center.y() - middle.y())
            box = self._free_box(middle - inward * 26, text, -inward * 17)
            lines = [(box.center(), middle + inward * min(far, 60.0))]
        else:
            corner = sketch.corner(rule.a, rule.b) if rule.b else None
            if corner:
                p = self.spot(corner)
                arms = [_unit(p, self.edge_middle(e)) for e in (rule.a, rule.b)]
                half = _unit(QPointF(), arms[0] + arms[1])
                box = self._free_box(p + half * 34, text, half * 17)
                lines = [(p + arms[0] * 22, p + half * 22), (p + half * 22, p + arms[1] * 22)]
            else:
                p = self.edge_middle(rule.a)
                out = self._outward(p, _unit(*(self.spot(n) for n in sketch.edges[rule.a])))
                box = self._free_box(p + out * 20, text, out * 17)
                lines = [(p, box.center())]
                if rule.b:
                    lines.append((self.edge_middle(rule.b), box.center()))
        self.labels.append(Label(rule, text, box, lines))

    def _mark(self, rule: Rule, picked: set[str]) -> None:
        sketch, text = self.sketch, MARKS[rule.kind]
        corner = sketch.corner(rule.a, rule.b) if rule.kind == "tangent" else None
        for ref in (corner,) if corner else (rule.a, rule.b):
            if not ref:
                continue
            if ref in sketch.edges:
                a, b = (self.spot(n) for n in sketch.edges[ref])
                if math.hypot(b.x() - a.x(), b.y() - a.y()) < _TIGHT and not {rule.a, rule.b, rule.id} & picked:
                    continue
                along, p = _unit(a, b), self.edge_middle(ref)
            else:
                lengths = [self._drawn(e) for e, ends in sketch.edges.items() if ref in ends]
                if lengths and max(lengths) < _TIGHT and not {rule.a, rule.b, rule.id} & picked:
                    continue
                along, p = QPointF(1, 0), self.spot(ref)
            inward = -self._outward(p, along)
            self.labels.append(Label(rule, text, self._free_box(p + inward * 13, text, along * 17, True)))

    def _drawn(self, edge: str) -> float:
        a, b = (self.spot(n) for n in self.sketch.edges[edge])
        return math.hypot(b.x() - a.x(), b.y() - a.y())

    def centers(self) -> dict[str, QPointF]:
        """Středy oblouků, od kterých jde kótovat."""
        return {e + CENTER: self.spot(e + CENTER) for e in self.sketch.edges if self.sketch.is_arc(e)}

    def at(self, q: QPointF) -> str | None:
        return next((label.rule.id for label in self.labels if label.box.contains(q)), None)

    def box(self, rule: str) -> QRectF | None:
        return next((label.box for label in self.labels if label.rule.id == rule), None)

    def paint(self, painter: QPainter, chosen: str | None) -> None:
        colors = self.canvas.colors
        for label in self.labels:
            now = label.rule.id == chosen
            name = "snap" if now else "principal"
            painter.setPen(self.canvas.pen(name, 1.4 if now else 1.0))
            for a, b in label.lines:
                painter.drawLine(a, b)
        for label in self.labels:
            now = label.rule.id == chosen
            back = QColor(colors["canvas"])
            back.setAlpha(225)
            painter.setBrush(back)
            painter.setPen(self.canvas.pen("snap", 1.4) if now else Qt.PenStyle.NoPen)
            painter.drawRoundedRect(label.box, 3, 3)
            painter.setPen(self.canvas.pen("snap" if now else "principal"))
            painter.drawText(label.box, Qt.AlignmentFlag.AlignCenter, label.text)
