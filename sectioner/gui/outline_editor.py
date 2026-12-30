"""Kreslení volného obrysu a jeho úpravy po uzlech."""
from __future__ import annotations

import math
from collections.abc import Callable

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QFontMetricsF, QKeyEvent, QMouseEvent, QPainter, QPainterPath

from ..geometry.curves import Bezier, Edge, Pt
from ..geometry.spline import through
from ..i18n import tr
from ..model.document import LINE, OUTLINE, Part, Placement
from ..model.edit import all_dependents, replace_outline
from ..model.expr import ExprError, evaluate
from ..model.nodes import (
    add_rule,
    bend_edge,
    curve_edge,
    delete_rules,
    evaluator,
    handle_point,
    handles,
    make_loop,
    move_handle,
    move_node,
    remove_node,
    set_rule_value,
    split_edge,
)
from ..model.outline import arc_through
from ..model.shapes import ShapeError
from ..model.sketch import CENTER, DIMENSIONS
from .labels import point_label
from .sketch_view import Layout, ValueEntry
from .tools import NumberEntry, Tool


class DrawTool(Tool):
    """Nový obrys kliknutími. S ``host`` kreslí díru do hotového obrysu, s ``line`` čáru s tloušťkou."""
    cursor = Qt.CursorShape.CrossCursor
    wants_tab = True

    def __init__(self, canvas, host: str | None = None, message: Callable[[str], None] | None = None,
                 line: bool = False):
        super().__init__(canvas)
        self.host = host
        self.line = line
        self.points: list[tuple[Pt, Pt | None]] = []
        self.smooth: set[int] = set()            # pořadí uzlů, do kterých vede plynulá křivka
        self._spline = False                     # další uzly se propojí plynule
        self._message = message or (lambda _text: None)
        self._arc = False
        self._via: Pt | None = None
        self._pos: Pt = (0.0, 0.0)
        self._snapped = False
        self._entry: NumberEntry | None = None

    @property
    def hint(self) -> str:                        # type: ignore[override]
        if self._arc and self._via is None:
            return tr("Klikněte bod, kterým oblouk prochází · A zpět na úsečku")
        if self._arc:
            return tr("Klikněte konec oblouku")
        if self._spline:
            return tr("Klikejte body, kterými má plynulá křivka procházet · S zpět na úsečky · Enter ukončí")
        if self.line:
            return tr("Klik přidá uzel · A oblouk · S plynulá křivka · číslo zadá posun od posledního uzlu · "
                      "Shift drží směr · Enter čáru ukončí · klik na první uzel ji uzavře · "
                      "Backspace vrátí uzel · Esc zruší")
        return tr("Klik přidá uzel · A oblouk · S plynulá křivka · číslo zadá posun od posledního uzlu · "
                  "Shift drží směr · Enter uzavře · Backspace vrátí uzel · Esc zruší")

    def _at(self, e: QMouseEvent) -> Pt:
        p = self.canvas.to_world(e.position())
        if self.points and e.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            last = self.points[-1][0]
            level = abs(p[0] - last[0]) >= abs(p[1] - last[1])
            p, self._snapped = self.canvas.snap_point(p, e.modifiers())
            return (p[0], last[1]) if level else (last[0], p[1])
        p, self._snapped = self.canvas.snap_point(p, e.modifiers())
        return p

    def _over_first(self, q: QPointF) -> bool:
        return len(self.points) > 1 and (self.canvas.to_screen(self.points[0][0]) - q).manhattanLength() <= 9

    def move(self, e: QMouseEvent) -> None:
        if not self._entry:
            self._pos = self.points[0][0] if self._over_first(e.position()) else self._at(e)
            self.canvas.update()

    def press(self, e: QMouseEvent) -> None:
        if self._entry:
            self._entry_done(True)
        elif e.button() == Qt.MouseButton.RightButton:
            self.finish()
        elif e.button() == Qt.MouseButton.LeftButton:
            if self._over_first(e.position()) and (not self._arc or self._via):
                self.finish(closed=True)
            else:
                self.add(self._at(e))

    def double_click(self, e: QMouseEvent) -> None:
        self.press(e)

    def add(self, p: Pt) -> None:
        if self._arc and self._via is None and self.points:
            self._via = p
        elif not self.points or math.dist(p, self.points[-1][0]) > 1e-6:
            if self._spline and self.points and not self._via:
                self.smooth.add(len(self.points))
            self.points.append((p, self._via))
            self._arc, self._via = False, None
        self._pos = p
        self.canvas.tool_changed.emit()
        self.canvas.update()

    def key(self, e: QKeyEvent) -> bool:
        k = e.key()
        if k == Qt.Key.Key_Escape:
            self.canvas.set_tool()
        elif k in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.finish()
        elif k == Qt.Key.Key_Backspace:
            self._take_back()
        elif k == Qt.Key.Key_A and self.points:
            self._arc, self._via = not self._arc, None
        elif k == Qt.Key.Key_S:
            self._spline, self._arc, self._via = not self._spline, False, None
        elif e.text() and e.text() in "0123456789-.," and self.points:
            self._entry = NumberEntry(self.canvas, ("Δy", "Δz"), ("0", "0"), "d1", e.text(), self._entry_done,
                                      self._typed)
            self._entry.place(self.canvas.to_screen(self._pos))
        else:
            return False
        self.canvas.tool_changed.emit()
        self.canvas.update()
        return True

    def _typed(self, d1: str, d2: str) -> None:
        values, last = self.session.resolved.values, self.points[-1][0]
        try:
            self._pos = (last[0] + evaluate(d1, values), last[1] + evaluate(d2, values))
            error = None
        except ExprError as e:
            error = str(e)
        self._bad = error is not None
        if self._entry:
            self._entry.show_error(error)
        self.canvas.update()

    def _entry_done(self, keep: bool) -> None:
        if keep and self._bad:
            return
        self.leave()
        self.canvas.setFocus()
        if keep:
            self.add(self._pos)

    @property
    def can_undo(self) -> bool:
        return bool(self.points)

    def undo(self) -> None:
        self.leave()
        self._take_back()
        self.canvas.setFocus()
        self.canvas.tool_changed.emit()
        self.canvas.update()

    def _take_back(self) -> None:
        if self._via or self._arc:
            self._arc, self._via = False, None
        elif self.points:
            self.points.pop()
            self.smooth.discard(len(self.points))

    def model_changed(self) -> None:
        host = self.session.document.parts.get(self.host) if self.host else None
        if self.host and (host is None or host.outline is None or self.host not in self.session.resolved.parts):
            self.canvas.set_tool()

    def leave(self) -> None:
        if self._entry:
            self._entry.hide()
            self._entry.deleteLater()
            self._entry = None

    def finish(self, closed: bool = False) -> None:
        points, closed = list(self.points), closed or not self.line
        if self._via and points and closed:      # rozdělaný oblouk uzavře obrys
            points[0] = (points[0][0], self._via)
        if not closed and len(points) < 2:
            self._message(tr("Čára potřebuje aspoň dva uzly."))
            return
        curves = self._smoothed(points, closed)
        if closed and len(points) < (2 if any(via for _, via in points) or curves else 3):
            self._message(tr("Uzavřená čára potřebuje aspoň tři uzly.") if self.line
                          else tr("Obrys potřebuje aspoň tři uzly."))
            return
        session = self.session
        if self.host:
            built, host = session.resolved.parts[self.host], self.host
            back = built.transform.inverse()
            local = [(back.apply(p), via and back.apply(via)) for p, via in points]
            curves = {i: c.transformed(back) for i, c in curves.items()}
            outline = make_loop(local, session.document.parts[host].outline, curves=curves)
            error = session.change(tr("Díra"), lambda d: replace_outline(d, session.resolved, host, outline))
            new = host
        else:
            new = session.document.new_id()
            name, kind, dims = (tr("Čára"), LINE, {"t": "1"}) if self.line else (tr("Volný tvar"), OUTLINE, {})
            part = Part(new, session.document.new_name(name), kind, dims,
                        placement=Placement(ref="origin"), outline=make_loop(points, closed=closed, curves=curves))
            error = session.change(tr("Vložení dílu"), lambda d: d.parts.__setitem__(new, part))
        if error:
            self._message(error)
            return
        self.canvas.set_tool()
        session.select([new])
        if self.line:
            self.canvas.placed.emit(new)         # tloušťka se zadává hned po nakreslení

    def _smoothed(self, points: list[tuple[Pt, Pt | None]], closed: bool = False,
                  smooth: set[int] | None = None) -> dict[int, Bezier]:
        """Úseky plynulých křivek podle uzlu, do kterého vedou. Celý plynulý obrys se i uzavře plynule."""
        n, out = len(points), {}
        smooth = self.smooth if smooth is None else smooth
        if closed and n > 2 and smooth >= set(range(1, n)):
            rows = through([*(p for p, _ in points), points[0][0]])
            return {(i + 1) % n: c for i, c in enumerate(rows)}
        i = 1
        while i < n:
            last = i
            while last < n and last in smooth:
                last += 1
            if last - i > 1:                     # dva body spojí úsečka
                out |= dict(enumerate(through([p for p, _ in points[i - 1:last]]), i))
            i = max(last, i + 1)
        return out

    def paint(self, painter: QPainter) -> None:
        canvas = self.canvas
        path = QPainterPath()
        ahead = [] if self._arc and self._via is None else [(self._pos, self._via)]
        points = [*self.points, *ahead]
        curves = self._smoothed(self.points)
        if self._spline and self.points and math.dist(self._pos, self.points[-1][0]) > 1e-6:
            curves = self._smoothed(points, smooth=self.smooth | {len(self.points)})
        for i, (p, via) in enumerate(points):
            q = canvas.to_screen(p)
            if i == 0:
                path.moveTo(q)
                continue
            if i in curves:
                for r in curves[i].flatten(0.2 / canvas.scale)[1:]:
                    path.lineTo(canvas.to_screen(r))
                continue
            if via:
                try:
                    for r in arc_through(points[i - 1][0], via, p).flatten(0.2 / canvas.scale)[1:]:
                        path.lineTo(canvas.to_screen(r))
                    continue
                except ShapeError:
                    pass
            path.lineTo(q)
        painter.setPen(canvas.pen("chosen_line", 1.8))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawPath(path)
        for p, _ in self.points:
            canvas.paint_handle(painter, p)
        if self._via:
            canvas.paint_handle(painter, self._via, round_=True)
        canvas.paint_handle(painter, self._pos, active=self._snapped)
        if not self._entry:
            text = f"y {self._pos[0]:.6g}   z {self._pos[1]:.6g}"
            if self.points:
                last = self.points[-1][0]
                text += (f"   Δ {self._pos[0] - last[0]:.6g}; {self._pos[1] - last[1]:.6g}"
                         f"   L {math.dist(self._pos, last):.6g}")
            canvas.paint_label(painter, canvas.to_screen(self._pos), text)


class NodeTool(Tool):
    """Úprava hotového obrysu: tažení, vkládání a mazání uzlů."""

    def __init__(self, canvas, part_id: str, message: Callable[[str], None] | None = None):
        super().__init__(canvas)
        self.part_id = part_id
        self.chosen: str | None = None
        self._hover: str | None = None
        self._drag = False
        self._refusal: str | None = None
        self._message = message or (lambda _text: None)
        self._layout: Layout | None = None
        self.hint = tr("Tažením posunete uzel · dvojklik na hranu vloží uzel · Ctrl přidá do výběru · D kóta · "
                       "A oblouk · S plynulá křivka · Delete smaže uzel nebo vazbu · Esc konec úprav")
        self._entry: ValueEntry | None = None
        self.session.picked_changed.connect(canvas.update)
        self.session.rule_edit.connect(self.edit_value)
        self.session.sketch(part_id)

    @property
    def _part(self):
        return self.session.resolved.parts.get(self.part_id)

    def _nodes(self) -> dict[str, Pt]:
        outline = self.session.document.parts[self.part_id].outline
        if outline is None:
            return {}
        if self._part is None:
            return {}
        out = {n.id: self._part.points[n.id] for loop in outline.loops for n in loop}
        return out | {name: handle_point(self._part, name, edge) for name, (_, edge) in handles(outline).items()
                      if edge in self._part.shape.curves}

    def _node_at(self, q: QPointF) -> str | None:
        near = [((self.canvas.to_screen(p) - q).manhattanLength(), n) for n, p in self._nodes().items()]
        best = min(near, default=(math.inf, None))
        return best[1] if best[0] <= 10 else None

    def _edge_at(self, q: QPointF) -> str | None:
        if self._part is None:
            return None
        p, best, found = self.canvas.to_world(q), 9.0, None
        if self._part.shape.paths:               # u čáry s tloušťkou platí klik kamkoli do materiálu
            best += max(t for _, t in self._part.shape.walls) * self.canvas.scale
        for name, seg in self._part.shape.curves.items():
            edge = Edge(seg).transformed(self._part.transform)
            d1, d2 = edge.project(p, "mid")
            if abs(d1) <= edge.length / 2 and abs(d2) * self.canvas.scale < best:
                best, found = abs(d2) * self.canvas.scale, name
        return found

    def model_changed(self) -> None:
        nodes = self._nodes() if self.part_id in self.session.document.parts else {}
        self.chosen = self.chosen if self.chosen in nodes else None
        self._hover = self._hover if self._hover in nodes else None
        part = self.session.document.parts.get(self.part_id)
        if part is None or part.outline is None or self.session.selection != [self.part_id]:
            self.canvas.set_tool()
            return
        names = {x for loop in part.outline.loops for n in loop for x in (n.id, n.edge, n.edge + CENTER)}
        known = {r.id for r in part.outline.rules}
        rule = self.session.rule if self.session.rule in known else None
        if self._entry and self._entry.rule not in known:
            self._close_entry()
        self.session.pick([r for r in self.session.picked if r in names], rule)

    def _ref_at(self, q: QPointF) -> str | None:
        """Uzel, střed oblouku nebo hrana pod kurzorem."""
        node = self._node_at(q)
        if node:
            return None if ":" in node else node
        for name, p in (self._layout.centers() if self._layout else {}).items():
            if (p - q).manhattanLength() <= 8:
                return name
        return self._edge_at(q)

    def edit_value(self, rule_id: str) -> None:
        """Otevře pole s hodnotou kóty na jejím místě."""
        outline, pid = self.session.document.parts[self.part_id].outline, self.part_id
        rule = next((r for r in outline.rules if r.id == rule_id and r.kind in DIMENSIONS), None)
        self._close_entry()
        layout = self._arrange()
        box = layout.box(rule_id) if layout else None
        if rule is None or box is None:
            return
        self._entry = ValueEntry(self.canvas, rule, box, lambda text: self.session.change(
            tr("Hodnota kóty"), lambda d: set_rule_value(d, self.session.resolved, pid, rule_id, text)),
            self._close_entry)

    def _close_entry(self) -> None:
        entry, self._entry = self._entry, None
        if entry:
            entry.close_entry()
            had = entry.hasFocus()
            entry.hide()
            entry.deleteLater()
            if had:
                self.canvas.setFocus()

    def press(self, e: QMouseEvent) -> None:
        if e.button() != Qt.MouseButton.LeftButton:
            return
        if self._entry:
            self._entry.finish()
            self._arrange()
        self._drag = False
        self._start = e.position()
        rule = self._layout.at(e.position()) if self._layout and self._node_at(e.position()) is None else None
        if rule:
            self.chosen = None
            self.session.pick([], rule)
            return
        self.chosen, ref = self._node_at(e.position()), self._ref_at(e.position())
        more = bool(e.modifiers() & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier))
        if not more:
            self.session.pick([ref] if ref else [])
        elif ref:
            picked = self.session.picked
            self.session.pick([r for r in picked if r != ref] if ref in picked else [*picked, ref])
        if self.chosen is None and ref is None and not more \
                and self.canvas.part_at(self.canvas.to_world(e.position())) != self.part_id:
            self.canvas.set_tool()
        self.canvas.update()

    def move(self, e: QMouseEvent) -> None:
        if not e.buttons() & Qt.MouseButton.LeftButton or self.chosen is None:
            self._hover = self._node_at(e.position())
            self.canvas.update()
            return
        if not self._drag and (e.position() - self._start).manhattanLength() < 4:
            return
        if not self._drag:
            self._drag, self._base = True, self.session.resolved
            self._carried = all_dependents(self.session.document, self.part_id)
        p, _ = self.canvas.snap_point(self.canvas.to_world(e.position()), e.modifiers(), self._carried)
        base, node, pid = self._base, self.chosen, self.part_id
        local = base.parts[pid].transform.inverse().apply(p)
        move = move_handle if ":" in node else move_node
        self._refusal = self.session.preview(lambda d: move(d, base, pid, node, local))

    def release(self, e: QMouseEvent) -> None:
        if self._drag and self._refusal:
            self.session.cancel_preview()
            self._message(self._refusal)
        elif self._drag:
            self.session.commit_preview(tr("Posunutí uzlu"))
        self._drag = False

    def double_click(self, e: QMouseEvent) -> None:
        rule = self._layout.at(e.position()) if self._layout and self._node_at(e.position()) is None else None
        if rule:
            self.edit_value(rule)
            return
        edge = self._edge_at(e.position())
        if edge and self._node_at(e.position()) is None:
            world, res = self.canvas.to_world(e.position()), self.session.resolved
            added: list[str] = []
            error = self.session.change(tr("Vložení uzlu"), lambda d: added.append(
                split_edge(d, res, self.part_id, edge, world)))
            self.chosen = added[0] if added and not error else None
            self._message(error or "")

    def key(self, e: QKeyEvent) -> bool:
        res, pid, node = self.session.resolved, self.part_id, self.chosen
        if e.key() == Qt.Key.Key_Escape:
            if self._drag:
                self.interrupt()
            else:
                self.canvas.set_tool()
            return True
        if e.key() == Qt.Key.Key_D and not e.modifiers():
            made: list[str] = []
            picked = list(self.session.picked)
            error = self.session.change(tr("Kóta nebo vazba"),
                                        lambda d: made.append(add_rule(d, res, pid, "dimension", picked)))
            if not error:
                self.session.pick([], made[0])
                self.session.rule_edit.emit(made[0])
            return True
        if e.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            if self.session.rule:
                rule = self.session.rule
                self.session.change(tr("Smazání vazby"), lambda d: delete_rules(d, pid, [rule]))
                return True
            if node and ":" not in node:
                self.chosen = None
                self._message(self.session.change(tr("Smazání uzlu"),
                                                  lambda d: remove_node(d, res, pid, node)) or "")
            return True
        if e.key() in (Qt.Key.Key_A, Qt.Key.Key_S):
            edge = self._edge_at(QPointF(self.canvas.mapFromGlobal(self.canvas.cursor().pos())))
            if edge is None and node:
                outline = self.session.document.parts[pid].outline
                edge = handles(outline)[node][1] if ":" in node else next(
                    n.edge for loop in outline.loops for n in loop if n.id == node)
            edge = edge or next((r for r in self.session.picked if r in self._part.shape.curves), None) \
                if self._part else None
            if edge:
                name, change = (tr("Oblouk"), bend_edge) if e.key() == Qt.Key.Key_A else (tr("Spline"), curve_edge)
                self._message(self.session.change(name, lambda d: change(d, res, pid, edge)) or "")
            return True
        return False

    @property
    def can_undo(self) -> bool:
        return self._drag

    def undo(self) -> None:
        self.interrupt()

    def interrupt(self) -> None:
        if self._drag:
            self._drag, self.chosen = False, None
            self.session.cancel_preview()

    def leave(self) -> None:
        self.interrupt()
        self._close_entry()
        self.session.picked_changed.disconnect(self.canvas.update)
        self.session.rule_edit.disconnect(self.edit_value)
        self.session.sketch(None)

    def _arrange(self) -> Layout | None:
        """Rozmístí kóty a značky podle současného tvaru a pohledu."""
        part, outline = self._part, self.session.document.parts[self.part_id].outline
        self._layout = part and Layout(
            self.canvas, evaluator(self.session.resolved.values)(outline), outline, part.transform,
            QFontMetricsF(self.canvas.font()), {*self.session.picked, self.session.rule or ""})
        return self._layout

    def _paint_rules(self, painter: QPainter) -> None:
        part, outline = self._part, self.session.document.parts[self.part_id].outline
        if self._arrange() is None:
            return
        rule = next((r for r in outline.rules if r.id == self.session.rule), None)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        for refs, color in (([rule.a, rule.b] if rule else [], "snap"), (self.session.picked, "snap")):
            for ref in refs:
                if ref in part.shape.curves:
                    seg = part.shape.curves[ref].transformed(part.transform)
                    points = [self.canvas.to_screen(p) for p in seg.flatten(0.2 / self.canvas.scale)]
                    painter.setPen(self.canvas.pen(color, 3))
                    painter.drawPolyline(points)
        for name, q in self._layout.centers().items():
            size = 5 if name in self.session.picked else 3
            painter.setPen(self.canvas.pen("snap" if name in self.session.picked else "ghost", 1.2))
            painter.drawLine(QPointF(q.x() - size, q.y()), QPointF(q.x() + size, q.y()))
            painter.drawLine(QPointF(q.x(), q.y() - size), QPointF(q.x(), q.y() + size))
        self._layout.paint(painter, self.session.rule)

    def paint(self, painter: QPainter) -> None:
        self._paint_rules(painter)
        nodes = self._nodes()
        painter.setPen(self.canvas.pen("chosen_line", 1, Qt.PenStyle.DotLine))
        for name, (owner, _) in handles(self.session.document.parts[self.part_id].outline).items():
            if name in nodes:
                painter.drawLine(self.canvas.to_screen(nodes[owner]), self.canvas.to_screen(nodes[name]))
        for name, p in nodes.items():
            self.canvas.paint_handle(painter, p, name in (self._hover, self.chosen, *self.session.picked),
                                     round_=":" in name)
        named = self.chosen or self._hover
        if named in nodes:
            p = nodes[named]
            self.canvas.paint_label(painter, self.canvas.to_screen(p),
                                    f"{point_label(named)}   y {p[0]:.6g}   z {p[1]:.6g}")
