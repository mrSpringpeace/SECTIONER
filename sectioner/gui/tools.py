"""Nástroje plátna: výběr a tažení dílů, ukázání bodu nebo hrany."""
from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import replace

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent, QPainter
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QWidget

from ..geometry.curves import Pt, Transform
from ..i18n import tr
from ..model.document import Document, GeomRef, Placement, part_of, piece_id, ref_to
from ..model.edit import (
    all_dependents,
    carrier,
    delete_operation,
    delete_part,
    dependents,
    members,
    move_by,
    move_rigid,
)
from ..model.expr import check_syntax, format_number, is_plain_number
from ..model.resolve import Resolved, ResolvedPart, locate, resolve
from ..model.snapping import Grab, Snap, SnapOptions, drag, is_locked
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


def centre(resolved: Resolved, item: str) -> Pt | None:
    """Těžiště výsledku operace, bez šumu z dělení oblouků; None u operace s chybou."""
    if item in resolved.errors or item not in resolved.assembly.operations:
        return None
    c = resolved.assembly.geometry(item).centroid
    return round(c.x, 6), round(c.y, 6)


def turn_group(doc: Document, item: str, mirror: bool) -> None:
    """Otočí o 90° nebo zrcadlí výsledek operace jako celek. Celek na kotvě se jí drží."""
    res, ids = resolve(doc), members(doc, item)
    lead = carrier(doc, ids)
    p = doc.parts[lead].placement if lead else None
    if p and p.kind != "origin" and lead in res.parts:
        pivot = res.parts[lead].points[p.ref]
    else:
        pivot = centre(res, item) or next((res.parts[i].points["centroid"] for i in ids if i in res.parts), (0, 0))
    move_rigid(doc, res, ids, Transform(0.0 if mirror else math.pi / 2, mirror=mirror).about(pivot))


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
        self._members: list[str] = []            # díly, které se táhnou jako jeden celek
        self._dragging = False
        self._menu = False                       # stisknuté pravé tlačítko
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
        if len(self.session.selection) == 1 and self.session.selection[0] in self.session.document.operations:
            return tr("Tažení posune celek · dvojklik vybere díl uvnitř · pravé tlačítko nabídne úpravy")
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

    def _object_at(self, hit: str) -> str:
        """Co znamená klik na díl: celý výsledek operace, nebo díl, když už se vybírá uvnitř ní."""
        asm = self.session.resolved.assembly
        whole = asm.outer(hit)
        inside = any(i != whole and asm.outer(i) == whole for i in self.session.selection)
        return hit if inside or whole in self.session.resolved.errors else whole

    def _hit(self, world: Pt) -> tuple[str | None, int]:
        """Díl pod kurzorem a u řady číslo jeho kusu."""
        item = self.canvas.item_at(world)
        number = item.partition("#")[2] if item else ""
        return item and part_of(item), int(number or 0)

    def _choose(self, hit: str, piece: int) -> None:
        item = self._object_at(hit)
        self.session.select([item], piece if item == hit else 0)

    def _press_menu(self, world: Pt) -> None:
        self._menu = True
        hit, piece = self._hit(world)
        if hit is None:
            self.session.select([])
        elif hit not in self.session.selected_parts:
            self._choose(hit, piece)
        elif self.session.selection == [hit]:
            self.session.select([hit], piece)

    def press(self, e: QMouseEvent) -> None:
        if self._entry:
            self._finish_entry(True)
            return
        if e.button() == Qt.MouseButton.RightButton and self._grab is None and self._band is None:
            self._press_menu(self.canvas.to_world(e.position()))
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
        hit, piece = self._hit(world)
        if hit is None:
            self._band = q
            if not toggle:
                self.session.select([])
            return
        chosen = self.session.selection
        if toggle:
            item = self._object_at(hit)
            self.session.select([i for i in chosen if i != item] if item in chosen else [*chosen, item])
            return
        if hit not in self.session.selected_parts:
            self._choose(hit, piece)
        elif chosen == [hit]:
            self.session.select([hit], piece)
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
            self._members = self._group()
            self._grab_root()
            self.canvas.tool_changed.emit()
        self._drag_to(q, e.modifiers())

    def _group(self) -> list[str]:
        """Vybrané díly, když se mají hýbat jako jedno těleso, tedy když je mezi nimi operace."""
        return self.session.selected_parts if self.session.selected_operations else []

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
        options = self.canvas.snap_options(modifiers)
        others = [i for i in self._members if i != self._grab.part] or self._companions()
        if self._members and is_locked(doc.parts[self._grab.part].placement):
            self._drag_locked(pos, options)
            return
        self._placement, self._snap = drag(doc, res, self._grab, pos, options, others)
        self._refusal = self._apply(self._placement, others)

    def _drag_locked(self, pos: Pt, o: SnapOptions) -> None:
        """Celek chycený za díl s polohou danou výrazem: pohne se, jen když to výraz dovolí."""
        doc, res = self._base
        dy, dz = (round((a - b) / o.tidy) * o.tidy for a, b in zip(pos, self._grab.start, strict=True))
        self._placement, self._snap = doc.parts[self._grab.part].placement, None
        self._refusal = self.session.preview(
            lambda d: move_rigid(d, res, self._members, Transform(0.0, dy, dz)))

    def _apply_group(self, placement: Placement) -> str | None:
        """Celek následuje chycený díl. Novou kotvu dostane, jen když ji unese za všechny díly."""
        doc, res = self._base
        me, ids = self._grab.part, self._members
        lead = me if carrier(doc, ids) == me else ""

        def fn(d: Document) -> None:
            built = res.parts[me]
            goal = locate(d, res, replace(d.parts[me], placement=placement), built.local_points)
            if lead:
                d.parts[me].placement = replace(placement)
            move_rigid(d, res, ids, built.transform.inverse().then(goal), lead)
        return self.session.preview(fn)

    def _apply(self, placement: Placement, others: list[str]) -> str | None:
        if self._members:
            return self._apply_group(placement)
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
        if e.button() == Qt.MouseButton.RightButton and self._menu:
            self._menu = False
            self.canvas.menu_requested.emit(e.globalPosition().toPoint())
            return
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
        res = self.session.resolved
        beyond = {part_of(i) for i, p in res.bodies.items()
                  if not (y0 <= p.polygon.bounds[0] and p.polygon.bounds[2] <= y1
                          and z0 <= p.polygon.bounds[1] and p.polygon.bounds[3] <= z1)}
        covered = res.parts.keys() - beyond              # z řady musí být uvnitř všechny kusy
        found = [i for i in dict.fromkeys(map(part_of, res.assembly.top))
                 if covered.issuperset(members(self.session.document, i))]
        keep = self.session.selection if e.modifiers() & Qt.KeyboardModifier.ControlModifier else []
        self.session.select([*keep, *found])

    def double_click(self, e: QMouseEvent) -> None:
        if e.button() != Qt.MouseButton.LeftButton:
            return
        hit = self.canvas.part_at(self.canvas.to_world(e.position()))
        if hit and hit not in self.session.selection:       # první dvojklik vstoupí do operace
            self._reset()
            self.session.select([hit])
        elif hit and self.session.document.parts[hit].outline:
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
        if self._members and p.kind == "origin":
            labels = (f"{self.session.document.label(self._grab.part)}: y", "z")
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
        group = self._group()
        parts = self.session.selected_parts
        carried = [all_dependents(self._base[0], i) - {i} for i in parts]
        movers = [i for i in parts if i in self._base[1].parts and not any(i in c for c in carried)]

        def fn(d: Document) -> None:
            if group:
                move_rigid(d, self._base[1], group, Transform(0.0, dy, dz))
                return
            for pid in movers:
                d.parts[pid].placement = move_by(*self._base, pid, dy, dz)
        self.session.change(tr("Posunutí"), fn, merge="nudge:" + ",".join(movers))
        self._base = None

    def turn_selected(self, mirror: bool = False) -> None:
        """Otočí vybrané díly o 90° kolem vztažného bodu, nebo je zrcadlí. Operaci otočí jako celek."""
        doc = self.session.history.document
        under = {o: members(doc, o) for o in self.session.selected_operations}
        groups = [o for o in under if not any(set(under[o]) < set(ids) for ids in under.values())]
        loose = [i for i in self.session.selected_parts if not any(i in ids for ids in under.values())]

        def fn(d: Document) -> None:
            for item in groups:
                turn_group(d, item, mirror)
            for pid in loose:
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
        if self._members and not snap and self._refusal:
            return
        text = f"{tr('podél')} {d1}   {tr('ven')} {d2}" if p.kind == "edge" else f"y {d1}   z {d2}"
        if snap and snap.target:
            label = edge_label if p.kind == "edge" else point_label
            host = self.session.document.label(piece_id(snap.target.part, snap.target.instance))
            text = f"{host}: {label(snap.target.name)}   {text}"
        elif self._members:
            text = f"{self.session.document.label(self._grab.part)}: {text}"
        canvas.paint_label(painter, self._pos, text)


def paint_edge(canvas, painter: QPainter, ref: GeomRef) -> None:
    part = canvas.session.resolved.body(ref)
    track = part and part.tracks.get(ref.name)
    if track is None:
        return
    pts = [canvas.to_screen(p) for p in track.flatten(0.2 / canvas.scale)]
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
    """Jedno ukázání na bod nebo hranu. ``part`` smí být u vlastních bodů i operace; výsledek
    dostane ``callback(odkaz, je_hrana)``."""
    cursor = Qt.CursorShape.CrossCursor

    def __init__(self, canvas, part: str, own: bool, callback: Callable[[GeomRef, bool], None]):
        super().__init__(canvas)
        self.hint = (tr("Ukažte bod dílu · Esc zruší") if own
                     else tr("Ukažte bod nebo hranu jiného dílu · Esc zruší"))
        self._callback = callback
        self._own = own
        self._for = part
        if own:
            self._parts = members(self.session.document, part)
        else:
            taboo = all_dependents(self.session.document, part)
            self._parts = [i for i in self.session.resolved.bodies if part_of(i) not in taboo]
        self._found: tuple[GeomRef, bool] | None = None
        self._pos = QPointF()

    def model_changed(self) -> None:
        if self.session.selection != [self._for]:
            self.canvas.set_tool()
        elif self._found and self.session.resolved.body(self._found[0]) is None:
            self._found = None

    def _candidates(self):
        bodies = self.session.resolved.bodies
        for pid in self._parts:
            part = bodies.get(pid)
            if part:
                yield pid, part

    def _find(self, q: QPointF) -> tuple[GeomRef, bool] | None:
        best, found = 10.0, None
        for pid, part in self._candidates():
            for name, p in handles(part).items():
                d = (self.canvas.to_screen(p) - q)
                size = math.hypot(d.x(), d.y())
                if size < best:
                    best, found = size, (ref_to(pid, name), False)
        if found or self._own:
            return found
        world = self.canvas.to_world(q)
        for pid, part in self._candidates():
            for name, edge in part.edges.items():
                d1, d2 = edge.project(world, "mid")
                if edge.length > 1e-9 and abs(d1) <= edge.length / 2 and abs(d2) * self.canvas.scale < best:
                    best, found = abs(d2) * self.canvas.scale, (ref_to(pid, name), True)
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
                part = self.session.resolved.body(ref)
                self.canvas.paint_handle(painter, part.points[ref.name], active=True)
            host = self.session.document.label(piece_id(ref.part, ref.instance))
            self.canvas.paint_label(painter, self._pos, label if ref.part == self._for else f"{host}: {label}")


