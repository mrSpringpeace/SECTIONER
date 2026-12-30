"""Seznam dílů a operací, vlastnosti vybraného dílu a parametry."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

from PySide6.QtCore import QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtGui import QFocusEvent, QKeyEvent
from PySide6.QtWidgets import (
    QAbstractItemDelegate,
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSplitter,
    QToolButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..i18n import tr
from ..io.text import TextError, format_outline, parse_outline
from ..model.array import start_array
from ..model.document import LINE, NET, OUTLINE, CustomPoint, Document, GeomRef, Placement, piece_id, ref_to
from ..model.edit import (
    all_dependents,
    delete_parameter,
    part_to_outline,
    rebase,
    rename_parameter,
    replace_outline,
    set_free,
    set_placement,
)
from ..model.expr import is_valid_name
from ..model.shapes import SHAPES
from .array_box import ArrayBox
from .card import Card
from .fields import CommitField, ExprField, mark_invalid
from .labels import DATUMS, edge_label, path_label, point_label
from .operation_card import OPERATIONS, OperationCard, free_tip
from .session import Session
from .sketch_box import SketchBox

SIDES = {"mid": "na obě strany", "left": "vlevo od čáry", "right": "vpravo od čáry"}


def source_texts() -> list[str]:
    out = [*OPERATIONS.values(), *SIDES.values()]
    for kind in SHAPES.values():
        out += [kind.label, kind.group]
        for d in kind.dims:
            out += [d.label, d.hint] if d.hint else [d.label]
    return out


def kind_label(kind: str) -> str:
    if kind == OUTLINE:
        return tr("Volný tvar")
    if kind == LINE:
        return tr("Čára s tloušťkou")
    if kind == NET:
        return tr("Síť stěn")
    return tr(SHAPES[kind].label) if kind in SHAPES else kind


class PartsTree(QTreeWidget):
    """Díly a operace; operandy jsou pod svou operací."""

    def __init__(self, session: Session):
        super().__init__(columnCount=2)
        self.session = session
        self.setHeaderHidden(True)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setEditTriggers(QAbstractItemView.EditTrigger.EditKeyPressed
                             | QAbstractItemView.EditTrigger.DoubleClicked)
        self._shown: object = None
        self.items: dict[str, QTreeWidgetItem] = {}
        self.itemSelectionChanged.connect(self._selected)
        self.itemChanged.connect(self._renamed)
        session.changed.connect(self.refresh)
        session.selection_changed.connect(self._show_selection)
        self.refresh()

    def refresh(self) -> None:
        doc, errors = self.session.document, self.session.resolved.errors
        settled = self.session.history.document.parts          # vkládaný díl ještě není co upravovat
        sizes = {i: len(s.offsets) + 1 for i, s in self.session.resolved.spreads.items()}
        state = ([(p.id, p.name, p.kind, sizes.get(p.id), errors.get(p.id))
                  for p in doc.parts.values() if p.id in settled],
                 [(o.id, o.name, o.kind, o.target, *o.tools, errors.get(o.id)) for o in doc.operations.values()])
        if state == self._shown:
            return
        self._shown = state
        with QSignalBlocker(self):
            self.clear()
            self.items = {}
            for pid, name, kind, size, error in state[0]:
                self._add(pid, name, kind_label(kind) + (f" · {size}×" if size else ""), error)
            for oid, name, kind, *_, error in state[1]:
                self._add(oid, name, tr(OPERATIONS[kind]), error)
            owned = {i: o for o in doc.operations.values() for i in (o.target, *o.tools)}

            def loops(item: str) -> bool:
                """Poškozený soubor: operace je přes jiné operace součástí sebe samé."""
                seen: set[str] = set()
                while item in owned and item not in seen:
                    seen.add(item)
                    item = owned[item].id
                return item in seen
            for item, node in self.items.items():
                owner = owned.get(item)
                if owner and owner.id in self.items and not loops(item):
                    if item != owner.target:
                        node.setText(1, tr("nástroj") + " · " + node.text(1))
                    self.items[owner.id].addChild(node)
                else:
                    self.addTopLevelItem(node)
            self.expandAll()
            self.resizeColumnToContents(0)
        self._show_selection()

    def _add(self, item: str, name: str, about: str, error: str | None) -> None:
        node = QTreeWidgetItem([name, about])
        node.setData(0, Qt.ItemDataRole.UserRole, item)
        node.setFlags(node.flags() | Qt.ItemFlag.ItemIsEditable)
        if error:
            node.setText(1, tr("chyba"))
            node.setToolTip(0, error)
            node.setToolTip(1, error)
        self.items[item] = node

    def _selected(self) -> None:
        chosen = [n.data(0, Qt.ItemDataRole.UserRole) for n in self.selectedItems()]
        keep = [i for i in self.session.selection if i in chosen]     # pořadí výběru rozhoduje o cíli operace
        self.session.select([*keep, *(i for i in chosen if i not in keep)])

    def _show_selection(self) -> None:
        with QSignalBlocker(self):
            self.clearSelection()
            for item in self.session.selection:
                if item in self.items:
                    self.items[item].setSelected(True)
            if self.session.selection and self.session.selection[-1] in self.items:
                self.scrollToItem(self.items[self.session.selection[-1]])
        self.viewport().update()

    def finish_editing(self) -> None:
        """Potvrdí rozepsané jméno."""
        for editor in self.viewport().findChildren(QLineEdit):
            if self.state() == QAbstractItemView.State.EditingState:
                self.commitData(editor)
                self.closeEditor(editor, QAbstractItemDelegate.EndEditHint.NoHint)

    def _renamed(self, node: QTreeWidgetItem, column: int) -> None:
        item, name = node.data(0, Qt.ItemDataRole.UserRole), node.text(0).strip()
        doc = self.session.document
        if column == 0 and name and name != doc.label(item):
            def fn(d: Document) -> None:
                (d.parts.get(item) or d.operations[item]).name = name
            self.session.change(tr("Přejmenování"), fn)
        else:
            self._shown = None
            self.refresh()


def _swapped(p: Placement, **changes) -> Placement:
    """Kotva dílu s chybou: nemá polohu, kterou by šlo zachovat, tak se jen vymění."""
    p = replace(p, **changes)
    if p.kind == "origin":
        p.target, p.relative_angle = None, False
    return p


class OutlineText(QPlainTextEdit):
    confirmed = Signal()
    reverted = Signal()
    left = Signal()

    def focusOutEvent(self, e: QFocusEvent) -> None:
        super().focusOutEvent(e)
        if e.reason() not in (Qt.FocusReason.PopupFocusReason, Qt.FocusReason.ActiveWindowFocusReason,
                              Qt.FocusReason.MenuBarFocusReason):
            self.left.emit()

    def keyPressEvent(self, e: QKeyEvent) -> None:
        ctrl = e.modifiers() & Qt.KeyboardModifier.ControlModifier
        if ctrl and e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.confirmed.emit()
        elif e.key() == Qt.Key.Key_Escape:
            self.reverted.emit()
        else:
            super().keyPressEvent(e)


class PartCard(Card):
    """Rozměry, poloha a body jednoho dílu."""

    def __init__(self, session: Session, colors: Callable[[], dict]):
        super().__init__(colors)
        self.session = session
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(8, 4, 8, 8)
        self._body: QWidget | None = None
        self._built: object = None
        self.part_id: str | None = None
        session.changed.connect(self.refresh)
        session.selection_changed.connect(self.refresh)
        self.refresh()

    @property
    def item(self) -> str | None:
        return self.part_id

    # ── sestavení ───────────────────────────────────────────────────────────

    def refresh(self) -> None:
        chosen, doc = self.session.selection, self.session.document
        pid = chosen[0] if len(chosen) == 1 and chosen[0] in self.session.history.document.parts else None
        part = doc.parts.get(pid) if pid else None
        shape = part and (pid, part.kind, part.placement.kind, [c.name for c in part.points], part.array is None)
        if shape != self._built or self._body is None:
            self._built, self.part_id = shape, pid
            self._rebuild(len(chosen))
        if part:
            self._fill()

    def _rebuild(self, count: int) -> None:
        if self._body is not None:
            for field in self._body.findChildren(CommitField):
                field.retire()
            for text in self._body.findChildren(OutlineText):
                text.blockSignals(True)
            self._body.hide()
            self._layout.removeWidget(self._body)
            self._body.deleteLater()
        self._body = QWidget()
        self._layout.addWidget(self._body)
        self._grid = QGridLayout(self._body)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setColumnStretch(1, 1)
        self._row = 0
        self.dims: dict[str, ExprField] = {}
        self.point_fields: dict[tuple[str, str], CommitField | ExprField | QComboBox] = {}
        if self.part_id is None:
            text = (tr("Vybráno položek: {n}", n=count) if count
                    else tr("Vyberte díl na plátně nebo v seznamu.\nNový díl vložíte z lišty vlevo."))
            hint = QLabel(text, objectName="hint")
            hint.setWordWrap(True)
            self._grid.addWidget(hint, 0, 0, 1, 3)
            self._grid.setRowStretch(1, 1)
            return
        part = self.session.document.parts[self.part_id]
        self._title(kind_label(part.kind))
        self.array: ArrayBox | None = None
        if part.kind == LINE:
            self._line_rows()
        if part.kind == NET:
            self._net_rows()
        if part.outline is not None:
            self._outline_rows(part.kind == LINE)
        elif part.kind in SHAPES:
            for d in SHAPES[part.kind].dims:
                field = ExprField(lambda text, key=d.key: self._set_dim(key, text))
                field.edit.setPlaceholderText(tr(d.hint) if d.hint else "")
                self.dims[d.key] = field
                self._add(f"{tr(d.label)}  {d.key}", field)
        self._placement_rows(part.placement.kind)
        if part.array:
            self._title(tr("Řada"))
            self.array = ArrayBox(self.session, self.part_id)
            self._add_wide(self.array)
        else:
            self.array_button = QPushButton(tr("Rozmístit v řadě"))
            self.array_button.setToolTip(tr("Stejné kusy vedle sebe, u dílu na hraně podél ní."))
            self.array_button.clicked.connect(self.start_array)
            self._add_wide(self.array_button)
        self._point_rows(part.points)
        if part.kind != OUTLINE:
            button = QPushButton(tr("Převést na volný tvar"))
            button.setToolTip(tr("Rozměry nahradí body, které jdou upravovat jednotlivě."))
            button.clicked.connect(self.convert)
            button.setEnabled(self.part_id in self.session.resolved.parts)
            self.convert_button = button
            self._grid.addWidget(button, self._row, 0, 1, 3)
            self._row += 1
        self._grid.setRowStretch(self._row, 1)

    def _placement_rows(self, kind: str) -> None:
        self._title(tr("Poloha"))
        self.ref = self._combo(lambda name: self._rebase(ref=name))
        self._add(tr("vztažný bod"), self.ref, self._pick_button(
            True, tr("Ukázat vztažný bod na plátně"), lambda ref, _edge: self._rebase(ref=ref.name)))
        self.host = self._combo(self._set_host)
        self._add(tr("měřit od"), self.host, self._pick_button(
            False, tr("Ukázat bod nebo hranu na plátně"), self._set_target))
        if kind != "origin":
            self.target = self._combo(lambda key: self._set_target(
                replace(self._placement().target, name=key[2:]), key.startswith("e:")))
            self._add(tr("bod nebo hrana"), self.target)
        if kind == "edge":
            self.datum = self._combo(lambda name: self._rebase(datum=name))
            for key, label in DATUMS.items():
                self.datum.addItem(tr(label), key)
            self._add(tr("podél měřit"), self.datum)
        labels = (tr("podél"), tr("ven")) if kind == "edge" else ("y", "z")
        self.d1 = ExprField(lambda text: self._set_place(d1=text or "0"))
        self.d2 = ExprField(lambda text: self._set_place(d2=text or "0"))
        self.angle = ExprField(lambda text: self._set_place(angle=text or "0"))
        self._add(labels[0], self.d1)
        self._add(labels[1], self.d2)
        self._add(tr("natočení °"), self.angle)
        if kind == "edge":
            self.relative = QCheckBox(tr("natočení měřit od hrany"))
            self.relative.clicked.connect(lambda on: self._rebase(relative_angle=on))
            self._add_wide(self.relative)
        self.mirror = QCheckBox(tr("zrcadlit"))
        self.mirror.clicked.connect(lambda on: self._set_place(mirror=on))
        self._add_wide(self.mirror)
        self.free = QCheckBox(tr("volný pohyb"))
        self.free.setToolTip(free_tip())
        self.free.clicked.connect(self._set_free)
        self._add_wide(self.free)

    def _point_rows(self, points: list[CustomPoint]) -> None:
        self._title(tr("Vlastní body"))
        for c in points:
            name = CommitField(lambda text, c=c.name: self._rename_point(c, text))
            base = self._combo(lambda key, c=c.name: self._edit_point(c, base=key))
            name.setMinimumWidth(50)
            row = QWidget()
            line = QHBoxLayout(row)
            line.setContentsMargins(0, 0, 0, 6)
            self.point_fields[c.name, "name"], self.point_fields[c.name, "base"] = name, base
            for key in ("dy", "dz"):
                field = ExprField(lambda text, c=c.name, key=key: self._edit_point(c, **{key: text or "0"}))
                field.edit.setMinimumWidth(36)
                self.point_fields[c.name, key] = field
                line.addWidget(QLabel({"dy": "Δy", "dz": "Δz"}[key]))
                line.addWidget(field, 1)
            drop = QToolButton(text="×", toolTip=tr("Smazat bod"))
            drop.clicked.connect(lambda _=False, c=c.name: self.delete_point(c))
            self._grid.addWidget(name, self._row, 0)
            self._grid.addWidget(base, self._row, 1)
            self._grid.addWidget(drop, self._row, 2)
            self._grid.addWidget(row, self._row + 1, 1, 1, 2)
            self._row += 2
        add = QPushButton(tr("+ Přidat bod"))
        add.clicked.connect(self.add_point)
        self._grid.addWidget(add, self._row, 0, 1, 3)
        self._row += 1

    def _line_rows(self) -> None:
        field = ExprField(lambda text: self._set_dim("t", text))
        self.dims["t"] = field
        self._add(f"{tr('tloušťka')}  t", field)
        self.side = self._combo(self._set_side)
        for key, label in SIDES.items():
            self.side.addItem(tr(label), key)
        self.side.setToolTip(tr("Kde vůči nakreslené čáře leží materiál, při pohledu po směru kreslení."))
        self._add(tr("materiál"), self.side)
        self.closed = QCheckBox(tr("uzavřená"))
        self.closed.clicked.connect(self._set_closed)
        self._add_wide(self.closed)

    def _net_rows(self) -> None:
        self.net_size = QLabel(objectName="hint", wordWrap=True)
        self._grid.addWidget(self.net_size, self._row, 0, 1, 3)
        self._row += 1
        self.merged = QCheckBox(tr("skutečné plochy"))
        self.merged.setToolTip(tr("Překryvy stěn v uzlech se sjednotí. Bez zaškrtnutí je průřez součet stěn "
                                  "délka × tloušťka, stejně jako v řešiči."))
        self.merged.clicked.connect(self._set_merged)
        self._add_wide(self.merged)

    def _outline_rows(self, line: bool) -> None:
        self.text = OutlineText()
        self.text.setMinimumHeight(110 if line else 150)
        tip = tr("Jeden uzel na řádek: y z\narc y z r rádius – oblouk do uzlu\narc y z via y z – oblouk přes bod\n"
                 "arc y z ell a b úhel – oblouk elipsy")
        self.text.setToolTip(tip if line else tip + "\n" + tr("hole – dál následuje díra"))
        font = self.text.font()
        font.setFamilies(["Consolas", "monospace"])
        self.text.setFont(font)
        self._grid.addWidget(self.text, self._row, 0, 1, 3)
        self.text_error = QLabel(objectName="errors")
        self.text_error.setWordWrap(True)
        self.text_error.hide()
        self._grid.addWidget(self.text_error, self._row + 1, 0, 1, 3)
        apply = QPushButton(tr("Použít text  (Ctrl+Enter)"))
        apply.clicked.connect(self.apply_text)
        self.text.confirmed.connect(self.apply_text)
        self.text.reverted.connect(self.revert_text)
        self.text.left.connect(self.finish_editing)
        self._grid.addWidget(apply, self._row + 2, 0, 1, 3)
        self._row += 3
        self._title(tr("Kóty a vazby"))
        self.sketch = SketchBox(self.session, self.part_id)
        self._add_wide(self.sketch)
        self._text_shown: str | None = None

    # ── hodnoty ─────────────────────────────────────────────────────────────

    def _part(self):
        return self.session.document.parts[self.part_id]

    def _placement(self):
        return self._part().placement

    def _fill(self) -> None:
        doc, res, part = self.session.document, self.session.resolved, self._part()
        p, values = part.placement, res.values
        for key, field in self.dims.items():
            field.show_text(part.dims.get(key, ""), values)
        if part.kind == LINE:
            self.side.setCurrentIndex(self.side.findData(part.side))
            self.closed.setChecked(bool(part.outline and part.outline.closed))
        if part.outline is not None:
            text = format_outline(part.outline)
            if text != self._text_shown:
                self._text_shown = text
                self.text.setPlainText(text)
                self._explain(None)
            self.sketch.fill()
        if part.net is not None:
            thick = list(dict.fromkeys(w.t for w in part.net.walls))
            shown = ", ".join(thick[:6]) + (" …" if len(thick) > 6 else "")
            self.net_size.setText(tr("Stěn: {walls}, uzlů: {nodes}. Tloušťky: {t}", walls=len(part.net.walls),
                                     nodes=len(part.net.nodes), t=shown))
            self.merged.setChecked(part.net.merged)
        built = res.parts.get(self.part_id)
        if part.kind != OUTLINE:
            self.convert_button.setEnabled(built is not None)
        if self.array:
            self.array.fill()
        else:
            self.array_button.setEnabled(built is not None)
        names = list(built.points) if built else [p.ref]
        self._options(self.ref, [(point_label(n), n) for n in names], p.ref)
        taboo = all_dependents(doc, self.part_id)
        hosts = [(tr("počátek souřadnic"), "")] + [(q.name, q.id) for q in doc.parts.values() if q.id not in taboo]
        now = self._host_item(p)
        if "#" in now:                           # jeden kus řady jde ukázat jen na plátně
            hosts.append((doc.label(now), now))
        self._options(self.host, hosts, now)
        if p.kind != "origin":
            host = res.body(p.target)
            options = [(tr("bod: {name}", name=point_label(n)), f"p:{n}") for n in host.points] if host else []
            options += [(tr("hrana: {name}", name=path_label(n)), f"e:{n}") for n in host.paths] if host else []
            options += [(tr("hrana: {name}", name=edge_label(n)), f"e:{n}") for n in host.edges] if host else []
            self._options(self.target, options, f"{'e' if p.kind == 'edge' else 'p'}:{p.target.name}")
        if p.kind == "edge":
            self.datum.setCurrentIndex(self.datum.findData(p.datum))
            self.relative.setChecked(p.relative_angle)
        self.d1.show_text(p.d1, values)
        self.d2.show_text(p.d2, values)
        self.angle.show_text(p.angle, values)
        self.mirror.setChecked(p.mirror)
        self.free.setChecked(part.free)
        for c in part.points:
            self.point_fields[c.name, "name"].show_text(c.name)
            earlier = names[:names.index(c.name)] if c.name in names else [c.base]
            self._options(self.point_fields[c.name, "base"], [(point_label(n), n) for n in earlier], c.base)
            self.point_fields[c.name, "dy"].show_text(c.dy, values)
            self.point_fields[c.name, "dz"].show_text(c.dz, values)

    # ── úpravy ──────────────────────────────────────────────────────────────

    def _change(self, label: str, fn: Callable[[Document], None]) -> str | None:
        error = self.session.change(label, fn)
        if error:
            self._fill_choices()
        return error

    @staticmethod
    def _host_item(p: Placement) -> str:
        """Díl nebo kus řady, na kterém poloha visí; prázdné pro počátek."""
        return piece_id(p.target.part, p.target.instance) if p.kind != "origin" and p.target else ""

    def _fill_choices(self) -> None:
        """Odmítnutá volba se v seznamu vrátí na platnou."""
        p = self._placement()
        self.ref.setCurrentIndex(self.ref.findData(p.ref))
        self.host.setCurrentIndex(self.host.findData(self._host_item(p)))
        self.mirror.setChecked(p.mirror)

    def _set_dim(self, key: str, text: str) -> str | None:
        pid = self.part_id

        def fn(d: Document) -> None:
            if text:
                d.parts[pid].dims[key] = text
            else:
                d.parts[pid].dims.pop(key, None)
        return self._change(tr("Rozměr {dim}", dim=key), fn)

    def _set_place(self, **changes) -> str | None:
        pid = self.part_id

        def fn(d: Document) -> None:
            d.parts[pid].placement = replace(d.parts[pid].placement, **changes)
        return self._change(tr("Poloha"), fn)

    def _rebase(self, **changes) -> None:
        pid, res = self.part_id, self.session.resolved
        if pid in res.parts:
            self._change(tr("Poloha"), lambda d: set_placement(d, pid, rebase(d, res, pid, **changes)))
            return
        p = _swapped(self._placement(), **changes)
        self._change(tr("Poloha"), lambda d: set_placement(d, pid, p))
        self._fill_choices()

    def _set_free(self, on: bool) -> None:
        pid = self.part_id
        self._change(tr("Volný pohyb"), lambda d: set_free(d, self.session.resolved, pid, on))
        if self.part_id == pid:
            self.free.setChecked(self._part().free)

    def _set_host(self, host: str) -> None:
        if not host:
            self._rebase(kind="origin")
        elif self._host_item(self._placement()) != host:
            self._rebase(kind="point", target=ref_to(host, "centroid"), relative_angle=False)

    def _set_target(self, ref: GeomRef, is_edge: bool) -> None:
        if is_edge:
            self._rebase(kind="edge", target=ref, datum="mid", relative_angle=True)
        else:
            self._rebase(kind="point", target=ref, relative_angle=False)

    def add_point(self) -> None:
        pid = self.part_id

        def fn(d: Document) -> None:
            built = self.session.resolved.parts.get(pid)
            used = set(built.points) if built else {c.name for c in d.parts[pid].points}
            i = next(i for i in range(1, 10_000) if f"{tr('bod')}{i}" not in used)
            d.parts[pid].points.append(CustomPoint(f"{tr('bod')}{i}"))
        self._change(tr("Vlastní bod"), fn)

    def _edit_point(self, name: str, **changes) -> str | None:
        pid = self.part_id

        def fn(d: Document) -> None:
            d.parts[pid].points = [replace(c, **changes) if c.name == name else c for c in d.parts[pid].points]
        return self._change(tr("Vlastní bod"), fn)

    def _rename_point(self, old: str, new: str) -> str | None:
        pid = self.part_id
        if not new or "." in new:
            return tr("Jméno bodu nesmí být prázdné ani obsahovat tečku.")

        def fn(d: Document) -> None:
            for c in d.parts[pid].points:
                c.name = new if c.name == old else c.name
                c.base = new if c.base == old else c.base
            for q in d.parts.values():
                p = q.placement
                if q.id == pid and p.ref == old:
                    p.ref = new
                if p.kind == "point" and (p.target.part, p.target.name) == (pid, old):
                    p.target = replace(p.target, name=new)
        return self._change(tr("Vlastní bod"), fn)

    def delete_point(self, name: str) -> None:
        """Smaže bod; co ho používalo, zůstane na místě."""
        pid, res = self.part_id, self.session.resolved

        def moved(d: Document, part: str, **changes) -> Placement:
            if part in res.parts:
                return rebase(d, res, part, **changes)
            return _swapped(d.parts[part].placement, **changes)

        def fn(d: Document) -> None:
            for q in d.parts.values():
                p = q.placement
                if q.id == pid and p.ref == name:
                    q.placement = moved(d, pid, ref="centroid")
                elif p.kind == "point" and (p.target.part, p.target.name) == (pid, name):
                    q.placement = moved(d, q.id, kind="origin")
            gone = next(c for c in d.parts[pid].points if c.name == name)
            for c in d.parts[pid].points:
                if c.base == name:
                    c.base, c.dy, c.dz = gone.base, f"({gone.dy})+({c.dy})", f"({gone.dz})+({c.dz})"
            d.parts[pid].points.remove(gone)
        self._change(tr("Smazání"), fn)

    def _set_side(self, side: str) -> None:
        pid = self.part_id
        if self._change(tr("Strana materiálu"), lambda d: setattr(d.parts[pid], "side", side)):
            self.side.setCurrentIndex(self.side.findData(self._part().side))

    def _set_closed(self, on: bool) -> None:
        pid, res, outline = self.part_id, self.session.resolved, replace(self._part().outline, closed=on)
        if not self.finish_editing() or self._change(
                tr("Úprava obrysu"), lambda d: replace_outline(d, res, pid, outline)):
            self.closed.setChecked(self._part().outline.closed)

    def _set_merged(self, on: bool) -> None:
        pid = self.part_id
        if self._change(tr("Skutečné plochy"), lambda d: setattr(d.parts[pid].net, "merged", on)):
            self.merged.setChecked(self._part().net.merged)

    def start_array(self) -> None:
        pid, res = self.part_id, self.session.resolved
        if pid in res.parts:
            self._change(tr("Řada"), lambda d: start_array(d, res, pid))
        if self.array:
            self.array.fields["count"].edit.setFocus()
            self.array.fields["count"].edit.selectAll()

    def convert(self) -> None:
        pid, res = self.part_id, self.session.resolved
        if pid in res.parts:
            self._change(tr("Převod na volný tvar"), lambda d: part_to_outline(d, res, pid))

    def _explain(self, error: str | None, line: int = 0) -> None:
        self.text_error.setText(error or "")
        self.text_error.setVisible(bool(error))
        mark_invalid(self.text, error)
        if line:
            cursor = self.text.textCursor()
            cursor.setPosition(self.text.document().findBlockByNumber(line - 1).position())
            cursor.movePosition(cursor.MoveOperation.EndOfBlock, cursor.MoveMode.KeepAnchor)
            self.text.setTextCursor(cursor)

    def finish_editing(self) -> bool:
        """Použije rozepsaný obrys; False znamená, že je v něm chyba."""
        if self.part_id and self._part().outline is not None and self.text.toPlainText() != self._text_shown:
            return self.apply_text()
        return True

    def revert_text(self) -> None:
        self.text.setPlainText(self._text_shown or "")
        self._explain(None)

    def apply_text(self) -> bool:
        pid, res = self.part_id, self.session.resolved
        try:
            outline = parse_outline(self.text.toPlainText(), self._part().outline, self._part().kind == LINE)
        except TextError as e:
            self._explain(str(e), e.line)
            return False
        shown, self._text_shown = self._text_shown, None
        error = self.session.change(tr("Úprava obrysu"), lambda d: replace_outline(d, res, pid, outline))
        self._explain(error)
        if error:
            self._text_shown = shown
        elif self._text_shown is None:
            self._fill()
        return not error


class ParameterPanel(QWidget):
    """Pojmenovaná čísla, která jdou použít v každém poli."""

    def __init__(self, session: Session):
        super().__init__()
        self.session = session
        box = QVBoxLayout(self)
        box.setContentsMargins(8, 4, 8, 8)
        box.addWidget(QLabel(tr("Parametry"), objectName="groupTitle"))
        self._grid = QGridLayout()
        self._grid.setColumnStretch(1, 1)
        box.addLayout(self._grid)
        add = QPushButton(tr("+ Přidat parametr"))
        add.clicked.connect(self.add)
        box.addWidget(add)
        box.addStretch(1)
        self.names: dict[str, CommitField] = {}
        self.fields: dict[str, ExprField] = {}
        self._rows: list[QWidget] = []
        session.changed.connect(self.refresh)
        self.refresh()

    def refresh(self) -> None:
        params = self.session.document.parameters
        if list(params) != list(self.fields):
            for field in (*self.names.values(), *(f.edit for f in self.fields.values())):
                field.retire()
            for w in self._rows:
                w.hide()
                self._grid.removeWidget(w)
                w.deleteLater()
            self._rows, self.names, self.fields = [], {}, {}
            for i, name in enumerate(params):
                label = CommitField(lambda text, name=name: self._rename(name, text))
                label.setFixedWidth(90)
                field = ExprField(lambda text, name=name: self._set(name, text))
                drop = QToolButton(text="×", toolTip=tr("Smazat parametr"))
                drop.clicked.connect(lambda _=False, name=name: self.delete(name))
                self.names[name], self.fields[name] = label, field
                for column, w in enumerate((label, field, drop)):
                    self._grid.addWidget(w, i, column)
                    self._rows.append(w)
        for name, text in params.items():
            self.names[name].show_text(name)
            self.fields[name].show_text(text, self.session.resolved.values)

    def add(self) -> None:
        used = self.session.document.parameters
        name = next(n for n in (*"tabcdhkmnprsuvw", *(f"p{i}" for i in range(1, 10_000)))
                    if n not in used and is_valid_name(n))
        self.session.change(tr("Nový parametr"), lambda d: d.parameters.__setitem__(name, "1"))
        if name in self.names:
            self.names[name].setFocus()
            self.names[name].selectAll()

    def _set(self, name: str, text: str) -> str | None:
        return self.session.change(tr("Parametr {name}", name=name),
                                   lambda d: d.parameters.__setitem__(name, text))

    def _rename(self, old: str, new: str) -> str | None:
        return self.session.change(tr("Parametr {name}", name=new), lambda d: rename_parameter(d, old, new))

    def delete(self, name: str) -> None:
        self.session.change(tr("Smazání"), lambda d: delete_parameter(d, name))


class PartsPanel(QSplitter):
    def __init__(self, session: Session, colors: Callable[[], dict]):
        super().__init__(Qt.Orientation.Vertical)
        self.tree = PartsTree(session)
        self.card = PartCard(session, colors)
        self.operation = OperationCard(session, colors)
        self.parameters = ParameterPanel(session)
        self.addWidget(self.tree)
        cards = QWidget()
        stack = QVBoxLayout(cards)
        stack.setContentsMargins(0, 0, 0, 0)
        stack.addWidget(self.operation)
        stack.addWidget(self.card, 1)

        session.selection_changed.connect(self._switch)
        self._switch()
        for w in (cards, self.parameters):
            area = QScrollArea(widgetResizable=True)
            area.setWidget(w)
            self.addWidget(area)
        self._area: QScrollArea = self.widget(1)
        self.setChildrenCollapsible(False)
        self.setSizes([130, 480, 130])

    def _switch(self) -> None:
        self.card.setVisible(self.operation.op_id is None)
        if self.card.session.piece:              # po kliknutí na kus řady je hned vidět, co s ním jde dělat
            QTimer.singleShot(0, self, self._show_array)

    def _show_array(self) -> None:
        if self.card.array:
            self._area.ensureWidgetVisible(self.card.array)


