"""Nástroje plátna: výběr a tažení dílů, ukázání bodu nebo hrany."""
from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import replace

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent, QPainter
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QWidget

from ..geometry.curves import Pt
from ..i18n import tr
from ..model.document import Document, GeomRef, Placement
from ..model.edit import all_dependents, delete_operation, delete_part, dependents, move_by
from ..model.expr import check_syntax, format_number, is_plain_number
from ..model.resolve import ResolvedPart, resolve
from ..model.snapping import Grab, Snap, drag, is_locked
from .fields import mark_invalid
from .labels import edge_label, point_label

_ARROWS = {Qt.Key.Key_Left: (-1, 0), Qt.Key.Key_Right: (1, 0), Qt.Key.Key_Up: (0, 1), Qt.Key.Key_Down: (0, -1)}


class Tool:
    cursor = Qt.CursorShape.ArrowCursor
    hint = ""
    wants_tab = False

    def __init__(self, canvas):
        self.canvas = canvas
        self.session = canvas.session

    def press(self, e: QMouseEvent) -> None: ...
    def move(self, e: QMouseEvent) -> None: ...
    def release(self, e: QMouseEvent) -> None: ...
    def double_click(self, e: QMouseEvent) -> None: ...
    def paint(self, painter: QPainter) -> None: ...
    def model_changed(self) -> None: ...
    def interrupt(self) -> None: ...
    def leave(self) -> None: ...

    @property
    def can_undo(self) -> bool:
        """Zda má nástroj rozdělanou práci, kterou krok zpět vrátí dřív než model."""
        return False

    def undo(self) -> None: ...

    def key(self, e: QKeyEvent) -> bool:
        return False


def turned(p: Placement, mirror: bool) -> Placement:
    if mirror:
        return replace(p, mirror=not p.mirror)
    if is_plain_number(p.angle):
        return replace(p, angle=format_number(math.remainder(float(p.angle.replace(",", ".")) + 90, 360)))
    return replace(p, angle=f"{p.angle}+90")


def handles(part: ResolvedPart) -> dict[str, Pt]:
    """Body dílu k uchopení; z bodů na stejném místě jen první."""
    out: dict[str, Pt] = {}
    seen = set()
    for name, p in part.points.items():
        key = (round(p[0], 6), round(p[1], 6))
        if key not in seen:
            seen.add(key)
            out[name] = p
    return out


class NumberEntry(QWidget):
    """Políčka pro přesné vzdálenosti, která se objeví při psaní během tažení."""

    def __init__(self, canvas, labels: tuple[str, str], values: tuple[str, str], first: str, digit: str,
                 done: Callable[[bool], None], edited: Callable[[str, str], None]):
        super().__init__(canvas)
        self._done, self._edited = done, edited
        row = QHBoxLayout(self)
        row.setContentsMargins(4, 4, 4, 4)
        self.fields: dict[str, QLineEdit] = {}
        for key, label, value in zip(("d1", "d2"), labels, values, strict=True):
            row.addWidget(QLabel(label))
            field = QLineEdit(value)
            field.setFixedWidth(80)
            field.installEventFilter(self)
            field.textEdited.connect(lambda _t: self._edited(self.fields["d1"].text(), self.fields["d2"].text()))
            self.fields[key] = field
            row.addWidget(field)
        self.setAutoFillBackground(True)
        self.adjustSize()
        self.show()
        self.fields[first].setFocus()
        self.fields[first].setText(digit)
        self._edited(self.fields["d1"].text(), self.fields["d2"].text())

    def place(self, q: QPointF) -> None:
        room = self.parentWidget()
        self.move(int(min(q.x() + 16, room.width() - self.width())),
                  int(min(q.y() + 10, room.height() - self.height())))

    def show_error(self, error: str | None) -> None:
        for field in self.fields.values():
            mark_invalid(field, error)

    def eventFilter(self, obj, event) -> bool:
        if event.type() == QEvent.Type.KeyPress:
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self._done(True)
                return True
            if event.key() == Qt.Key.Key_Escape:
                self._done(False)
                return True
            if event.key() in (Qt.Key.Key_Tab, Qt.Key.Key_Backtab):
                other = self.fields["d2" if obj is self.fields["d1"] else "d1"]
                other.setFocus()
                other.selectAll()
                return True
        return super().eventFilter(obj, event)


class SelectTool(Tool):
    """Výběr kliknutím nebo rámečkem a tažení vybraných dílů."""

    def __init__(self, canvas):
        super().__init__(canvas)
        self._reset()

    def _reset(self) -> None:
        self._pressed: QPointF | None = None
        self._grab: Grab | None = None
        self._base: tuple | None = None          # model na začátku tažení
        self._dragging = False
        self._band: QPointF | None = None
        self._snap: Snap | None = None
        self._placement: Placement | None = None
        self._pos = QPointF()
        self._hover: str | None = None
        self._entry: NumberEntry | None = None
        self._bad_entry = False
        self._refusal: str | None = None         # proč poslední poloha nejde použít

    @property
    def wants_tab(self) -> bool:                  # type: ignore[override]
        return self._dragging

    @property
    def hint(self) -> str:                        # type: ignore[override]
        if self._dragging:
            return tr("Alt vypne přichytávání · Shift drží směr · číslo zadá vzdálenost · Esc vrátí")
        return ""

    def _single(self) -> ResolvedPart | None:
        chosen = self.session.selection
        return self.session.resolved.parts.get(chosen[0]) if len(chosen) == 1 else None

    def _handle_at(self, q: QPointF) -> str | None:
        part = self._single()
        if part is None:
            return None
        near = [((self.canvas.to_screen(p) - q).manhattanLength(), n) for n, p in handles(part).items()]
        best = min(near, default=(math.inf, ""))
        return best[1] if best[0] <= 9 else None

    def press(self, e: QMouseEvent) -> None:
        if self._entry:
            self._finish_entry(True)
            return
        if e.button() != Qt.MouseButton.LeftButton:
            return
        q = e.position()
        self._pressed = self._pos = q
        world = self.canvas.to_world(q)
        toggle = e.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier)
        point = None if toggle else self._handle_at(q)
        if point:
            self._grab = Grab(self.session.selection[0], world, point)
            return
        hit = self.canvas.part_at(world)
        if hit is None:
            self._band = q
            if not toggle:
                self.session.select([])
            return
        chosen = self.session.selection
        if toggle:
            self.session.select([i for i in chosen if i != hit] if hit in chosen else [*chosen, hit])
            return
        if hit not in self.session.selected_parts:
            self.session.select([hit])
        self._grab = Grab(hit, world)

    def move(self, e: QMouseEvent) -> None:
        q = e.position()
        if self._entry:
            return
        self._pos = q
        if self._band is not None:
            self.canvas.update()
            return
        if self._grab is None:
            hover = self._handle_at(q)
            if hover != self._hover:
                self._hover = hover
                self.canvas.update()
            return
        if not self._dragging:
            if (q - self._pressed).manhattanLength() < 5:
                return
            self._dragging = True
            self._base = (self.session.document, self.session.resolved)
            self._grab_root()
            self.canvas.tool_changed.emit()
        self._drag_to(q, e.modifiers())

    def _grab_root(self) -> None:
        """Když díl nese jiný vybraný díl, táhne se ten; jinak by se posunul dvakrát."""
        me = self._grab.part
        for i in self.session.selected_parts:
            if i != me and me in all_dependents(self._base[0], i) and i in self._base[1].parts:
                me = i
        if me != self._grab.part:
            self._grab = Grab(me, self._grab.start)

    def _companions(self) -> list[str]:
        """Další vybrané díly, které se samy nehýbou s některým jiným taženým dílem."""
        doc, me = self._base[0], self._grab.part
        chosen = [i for i in self.session.selected_parts if i != me]
        carried = [all_dependents(doc, i) - {i} for i in (me, *chosen)]
        return [i for i in chosen if not any(i in c for c in carried)]

    def _drag_to(self, q: QPointF, modifiers) -> None:
        doc, res = self._base
        pos, start = self.canvas.to_world(q), self._grab.start
        if modifiers & Qt.KeyboardModifier.ShiftModifier:
            dy, dz = pos[0] - start[0], pos[1] - start[1]
            pos = (pos[0], start[1]) if abs(dy) >= abs(dz) else (start[0], pos[1])
        others = self._companions()
        self._placement, self._snap = drag(doc, res, self._grab, pos, self.canvas.snap_options(modifiers), others)
        self._refusal = self._apply(self._placement, others)

    def _apply(self, placement: Placement, others: list[str]) -> str | None:
        doc, res = self._base
        me = self._grab.part

        def fn(d: Document) -> None:
            d.parts[me].placement = replace(placement)
            if not others:
                return
            moved = resolve(d).parts.get(me)
            if moved:
                a, b = res.parts[me].points["centroid"], moved.points["centroid"]
                for pid in others:
                    if pid in res.parts:
                        d.parts[pid].placement = move_by(doc, res, pid, b[0] - a[0], b[1] - a[1])
        return self.session.preview(fn)

    def release(self, e: QMouseEvent) -> None:
        if self._entry or e.button() != Qt.MouseButton.LeftButton:
            return
        if self._band is not None:
            self._select_in_band(e)
        elif self._dragging:
            if self._refusal:
                self.session.cancel_preview()
                self.canvas.message.emit(self._refusal)
            else:
                self.session.commit_preview(tr("Posunutí"))
        self._reset()
        self.canvas.tool_changed.emit()
        self.canvas.update()

    def _select_in_band(self, e: QMouseEvent) -> None:
        if (e.position() - self._band).manhattanLength() < 5:
            return
        (y0, z0), (y1, z1) = self.canvas.to_world(self._band), self.canvas.to_world(e.position())
        y0, y1, z0, z1 = min(y0, y1), max(y0, y1), min(z0, z1), max(z0, z1)
        found = [pid for pid, p in self.session.resolved.parts.items()
                 if y0 <= p.polygon.bounds[0] and p.polygon.bounds[2] <= y1
                 and z0 <= p.polygon.bounds[1] and p.polygon.bounds[3] <= z1]
        keep = self.session.selection if e.modifiers() & Qt.KeyboardModifier.ControlModifier else []
        self.session.select([*keep, *found])

    def double_click(self, e: QMouseEvent) -> None:
        hit = self.canvas.part_at(self.canvas.to_world(e.position()))
        if hit and self.session.document.parts[hit].outline:
            self._reset()
            self.session.select([hit])
            self.canvas.edit_outline(hit)

    # ── klávesy ─────────────────────────────────────────────────────────────

    def key(self, e: QKeyEvent) -> bool:
        if self._dragging:
            if e.key() == Qt.Key.Key_Escape:
                self._cancel()
            elif e.text() and e.text() in "0123456789-.,":
                self._type(e.text())
            return True
        if e.key() == Qt.Key.Key_Escape:
            self.session.select([])
            return True
        if e.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.delete_selected()
            return True
        if e.key() in (Qt.Key.Key_R, Qt.Key.Key_M) and self.session.selection and not e.modifiers():
            self.turn_selected(mirror=e.key() == Qt.Key.Key_M)
            return True
        if e.key() in _ARROWS and self.session.selection:
            step = self.canvas.grid_step * (0.1 if e.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1)
            dy, dz = _ARROWS[e.key()]
            self.nudge(dy * step, dz * step)
            return True
        return False

    @property
    def can_undo(self) -> bool:
        return self._dragging

    def undo(self) -> None:
        self._cancel()

    def interrupt(self) -> None:
        if self._dragging:
            self._cancel()

    def _cancel(self) -> None:
        self.session.cancel_preview()
        if self._entry:
            self._entry.hide()
            self._entry.deleteLater()
        self._reset()
        self.canvas.setFocus()
        self.canvas.tool_changed.emit()
        self.canvas.update()

    def _type(self, text: str) -> None:
        if is_locked(self._base[0].parts[self._grab.part].placement):
            return
        old, new = self._grab.start, self.canvas.to_world(self._pos)
        sideways = abs(new[0] - old[0]) >= abs(new[1] - old[1])
        first = "d1" if self._placement.kind == "edge" or sideways else "d2"
        p = self._placement
        labels = (tr("podél"), tr("ven")) if p.kind == "edge" else ("y", "z")
        self._entry = NumberEntry(self.canvas, labels, (p.d1, p.d2), first, text, self._finish_entry, self._typed)
        self._entry.place(self._pos)

    def _typed(self, d1: str, d2: str) -> None:
        try:
            check_syntax(d1)
            check_syntax(d2)
            error = self._apply(replace(self._placement, d1=d1, d2=d2), self._companions())
        except ValueError as e:
            error = str(e)
        self._bad_entry = error is not None
        if self._entry:
            self._entry.show_error(error)

    def _finish_entry(self, keep: bool) -> None:
        if keep and self._bad_entry:
            return
        if keep:
            self.session.commit_preview(tr("Posunutí"))
        self._cancel()

    def nudge(self, dy: float, dz: float) -> None:
        self._base = (self.session.document, self.session.resolved)
        parts = self.session.selected_parts
        carried = [all_dependents(self._base[0], i) - {i} for i in parts]
        movers = [i for i in parts if i in self._base[1].parts and not any(i in c for c in carried)]

        def fn(d: Document) -> None:
            for pid in movers:
                d.parts[pid].placement = move_by(*self._base, pid, dy, dz)
        self.session.change(tr("Posunutí"), fn, merge="nudge:" + ",".join(movers))
        self._base = None

    def turn_selected(self, mirror: bool = False) -> None:
        """Otočí vybrané díly o 90° kolem vztažného bodu, nebo je zrcadlí."""
        chosen = self.session.selected_parts

        def fn(d: Document) -> None:
            for pid in chosen:
                d.parts[pid].placement = turned(d.parts[pid].placement, mirror)
        self.session.change(tr("Zrcadlení") if mirror else tr("Otočení"), fn)

    def delete_selected(self) -> None:
        """Smaže vybrané díly, s operací i její díly."""
        chosen, operations = self.session.selected_parts, self.session.selected_operations
        if not chosen and not operations:
            return
        doc = self.session.history.document
        freed = dict.fromkeys(doc.label(i) for c in chosen for i in dependents(doc, c) if i not in chosen)

        def fn(d: Document) -> None:
            res = resolve(d)                     # mazáním se polohy ostatních dílů nemění
            for pid in chosen:
                delete_part(d, res, pid)
            for oid in operations:               # zbyly jen ty s neplatnými odkazy
                if oid in d.operations:
                    delete_operation(d, oid)
        if not self.session.change(tr("Smazání"), fn) and freed:
            self.canvas.message.emit(tr("Už nejsou ukotvené, zůstaly na místě: {names}.", names=", ".join(freed)))

    def model_changed(self) -> None:
        part = self._single()
        if self._hover and (part is None or self._hover not in part.points):
            self._hover = None

    def leave(self) -> None:
        if self._dragging or self._band is not None or self._grab is not None:
            self._cancel()

    # ── kreslení ────────────────────────────────────────────────────────────

    def paint(self, painter: QPainter) -> None:
        canvas = self.canvas
        if self._band is not None:
            painter.setPen(canvas.pen("accent", 1, Qt.PenStyle.DashLine))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(QRectF(self._band, self._pos).normalized())
            return
        part = self._single()
        if part is not None and not self._dragging:
            for name, p in handles(part).items():
                canvas.paint_handle(painter, p, name == self._hover, round_=name == "centroid")
            if self._hover:
                canvas.paint_label(painter, canvas.to_screen(part.points[self._hover]), point_label(self._hover))
        if self._dragging and self._placement:
            self._paint_drag(painter)

    def _paint_drag(self, painter: QPainter) -> None:
        canvas, snap, p = self.canvas, self._snap, self._placement
        if snap and snap.kind in ("edge", "edge_edge") and snap.target:
            paint_edge(canvas, painter, snap.target)
        moved = self.session.resolved.parts.get(self._grab.part)
        if snap and moved:
            canvas.paint_handle(painter, moved.points[p.ref], active=True)
        if self._entry:
            return
        d1, d2 = p.d1, p.d2
        text = f"{tr('podél')} {d1}   {tr('ven')} {d2}" if p.kind == "edge" else f"y {d1}   z {d2}"
        if snap and snap.target:
            label = edge_label if p.kind == "edge" else point_label
            text = f"{self.session.document.label(snap.target.part)}: {label(snap.target.name)}   {text}"
        canvas.paint_label(painter, self._pos, text)


def paint_edge(canvas, painter: QPainter, ref: GeomRef) -> None:
    part = canvas.session.resolved.parts.get(ref.part)
    if part is None or ref.name not in part.edges:
        return
    seg = part.edges[ref.name].seg
    pts = [canvas.to_screen(p) for p in seg.flatten(0.2 / canvas.scale)]
    painter.setPen(canvas.pen("snap", 3))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPolyline(pts)


class InsertTool(SelectTool):
    """Nový díl se drží kurzoru, přichytává se jako při tažení a kliknutím se položí."""
    cursor = Qt.CursorShape.CrossCursor

    def __init__(self, canvas, part):
        super().__init__(canvas)
        self._part = part
        self._start(None)

    @property
    def hint(self) -> str:                        # type: ignore[override]
        return tr("Klik položí díl · R otočí · M zrcadlí · číslo zadá vzdálenost · "
                  "Alt vypne přichytávání · Esc zruší")

    def _start(self, modifiers) -> None:
        doc = self.session.history.copy()
        doc.parts[self._part.id] = replace(self._part)
        res = resolve(doc)
        self._base, self._dragging = (doc, res), True
        self._grab = Grab(self._part.id, res.parts[self._part.id].points["centroid"])
        if modifiers is not None:
            self._drag_to(self._pos, modifiers)

    def _companions(self) -> list[str]:
        return []

    def _apply(self, placement: Placement, others: list[str]) -> str | None:
        part = replace(self._part, placement=replace(placement))
        return self.session.preview(lambda d: d.parts.__setitem__(part.id, part))

    def press(self, e: QMouseEvent) -> None:
        if self._entry:
            self._finish_entry(True)
        elif e.button() == Qt.MouseButton.RightButton:
            self._cancel()
        elif e.button() == Qt.MouseButton.LeftButton:
            self._pos = e.position()
            self._drag_to(self._pos, e.modifiers())
            self._keep()

    def move(self, e: QMouseEvent) -> None:
        if not self._entry:
            self._pos = e.position()
            self._drag_to(self._pos, e.modifiers())

    def release(self, e: QMouseEvent) -> None: ...
    def double_click(self, e: QMouseEvent) -> None: ...

    def key(self, e: QKeyEvent) -> bool:
        if e.key() in (Qt.Key.Key_R, Qt.Key.Key_M):
            self._part = replace(self._part, placement=turned(self._part.placement, e.key() == Qt.Key.Key_M))
            self._start(e.modifiers())
            return True
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if not self.session.is_previewing:   # kurzor na plátně ještě nebyl
                self.session.preview(lambda d: d.parts.__setitem__(self._part.id, self._part))
            self._keep()
            return True
        if e.text() and e.text() in "0123456789-.," and self._placement is None:
            return True
        return super().key(e)

    def _keep(self) -> None:
        self.session.commit_preview(tr("Vložení dílu"))
        self.canvas.set_tool()
        self.session.select([self._part.id])
        self.canvas.placed.emit(self._part.id)

    def _finish_entry(self, keep: bool) -> None:
        if not keep:
            self._cancel()
        elif not self._bad_entry:
            self._entry.deleteLater()
            self._keep()

    def _cancel(self) -> None:
        super()._cancel()
        if self.canvas.tool is self:
            self.canvas.set_tool()

    def leave(self) -> None:
        super()._cancel()


class PickTool(Tool):
    """Jedno ukázání na bod nebo hranu; výsledek dostane ``callback(odkaz, je_hrana)``."""
    cursor = Qt.CursorShape.CrossCursor

    def __init__(self, canvas, part: str, own: bool, callback: Callable[[GeomRef, bool], None]):
        super().__init__(canvas)
        self.hint = (tr("Ukažte bod dílu · Esc zruší") if own
                     else tr("Ukažte bod nebo hranu jiného dílu · Esc zruší"))
        self._callback = callback
        self._own = own
        self._for = part
        taboo = all_dependents(self.session.document, part)
        self._parts = [part] if own else [i for i in self.session.resolved.parts if i not in taboo]
        self._found: tuple[GeomRef, bool] | None = None
        self._pos = QPointF()

    def model_changed(self) -> None:
        if self.session.selection != [self._for]:
            self.canvas.set_tool()
        elif self._found and self._found[0].part not in self.session.resolved.parts:
            self._found = None

    def _candidates(self):
        for pid in self._parts:
            part = self.session.resolved.parts.get(pid)
            if part:
                yield pid, part

    def _find(self, q: QPointF) -> tuple[GeomRef, bool] | None:
        best, found = 10.0, None
        for pid, part in self._candidates():
            for name, p in handles(part).items():
                d = (self.canvas.to_screen(p) - q)
                size = math.hypot(d.x(), d.y())
                if size < best:
                    best, found = size, (GeomRef(pid, name), False)
        if found or self._own:
            return found
        world = self.canvas.to_world(q)
        for pid, part in self._candidates():
            for name, edge in part.edges.items():
                d1, d2 = edge.project(world, "mid")
                if edge.length > 1e-9 and abs(d1) <= edge.length / 2 and abs(d2) * self.canvas.scale < best:
                    best, found = abs(d2) * self.canvas.scale, (GeomRef(pid, name), True)
        return found

    def move(self, e: QMouseEvent) -> None:
        self._pos, self._found = e.position(), self._find(e.position())
        self.canvas.update()

    def press(self, e: QMouseEvent) -> None:
        if e.button() == Qt.MouseButton.RightButton:
            self.canvas.set_tool()
            return
        found = self._find(e.position())
        if found:
            self.canvas.set_tool()
            self._callback(*found)

    def key(self, e: QKeyEvent) -> bool:
        if e.key() == Qt.Key.Key_Escape:
            self.canvas.set_tool()
            return True
        return False

    def paint(self, painter: QPainter) -> None:
        for _, part in self._candidates():
            for p in handles(part).values():
                self.canvas.paint_handle(painter, p)
        if self._found:
            ref, is_edge = self._found
            label = edge_label(ref.name) if is_edge else point_label(ref.name)
            if is_edge:
                paint_edge(self.canvas, painter, ref)
            else:
                part = self.session.resolved.parts[ref.part]
                self.canvas.paint_handle(painter, part.points[ref.name], active=True)
            name = "" if self._own else f"{self.session.document.label(ref.part)}: "
            self.canvas.paint_label(painter, self._pos, name + label)


