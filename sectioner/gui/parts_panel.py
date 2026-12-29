"""Seznam dílů a operací, vlastnosti vybraného dílu a parametry."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

from PySide6.QtCore import QSignalBlocker, Qt, Signal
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
from ..model.document import OUTLINE, CustomPoint, Document, GeomRef, Outline, Placement
from ..model.edit import (
    all_dependents,
    delete_parameter,
    part_to_outline,
    rebase,
    rename_parameter,
    replace_outline,
    set_placement,
)
from ..model.expr import is_valid_name
from ..model.shapes import SHAPES
from .fields import CommitField, ExprField, mark_invalid
from .icons import action_icon
from .labels import DATUMS, edge_label, point_label
from .session import Session

OPERATIONS = {"union": "Sjednocení", "difference": "Odečtení", "intersection": "Průnik"}


def source_texts() -> list[str]:
    out = [*OPERATIONS.values()]
    for kind in SHAPES.values():
        out += [kind.label, kind.group]
        for d in kind.dims:
            out += [d.label, d.hint] if d.hint else [d.label]
    return out


def kind_label(kind: str) -> str:
    if kind == OUTLINE:
        return tr("Volný tvar")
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
        state = ([(p.id, p.name, p.kind, errors.get(p.id)) for p in doc.parts.values() if p.id in settled],
                 [(o.id, o.name, o.kind, o.target, *o.tools, errors.get(o.id)) for o in doc.operations.values()])
        if state == self._shown:
            return
        self._shown = state
        with QSignalBlocker(self):
            self.clear()
            self.items = {}
            for pid, name, kind, error in state[0]:
                self._add(pid, name, kind_label(kind), error)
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


class PartCard(QWidget):
    """Rozměry, poloha a body jednoho dílu."""
    pick_requested = Signal(str, bool, object)     # díl, vlastní bod?, co s ukázaným místem

    def __init__(self, session: Session, colors: Callable[[], dict]):
        super().__init__()
        self.session = session
        self._colors = colors
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(8, 4, 8, 8)
        self._body: QWidget | None = None
        self._built: object = None
        self.part_id: str | None = None
        session.changed.connect(self.refresh)
        session.selection_changed.connect(self.refresh)
        self.refresh()

    # ── sestavení ───────────────────────────────────────────────────────────

    def refresh(self) -> None:
        chosen, doc = self.session.selection, self.session.document
        pid = chosen[0] if len(chosen) == 1 and chosen[0] in self.session.history.document.parts else None
        part = doc.parts.get(pid) if pid else None
        shape = part and (pid, part.kind, part.placement.kind, [c.name for c in part.points])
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
        if part.kind == OUTLINE:
            self._outline_rows()
        elif part.kind in SHAPES:
            for d in SHAPES[part.kind].dims:
                field = ExprField(lambda text, key=d.key: self._set_dim(key, text))
                field.edit.setPlaceholderText(tr(d.hint) if d.hint else "")
                self.dims[d.key] = field
                self._add(f"{tr(d.label)}  {d.key}", field)
        self._placement_rows(part.placement.kind)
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

    def _title(self, text: str) -> None:
        self._grid.addWidget(QLabel(text, objectName="groupTitle"), self._row, 0, 1, 3)
        self._row += 1

    def _add(self, label: str, widget: QWidget, extra: QWidget | None = None) -> None:
        self._grid.addWidget(QLabel(label), self._row, 0)
        self._grid.addWidget(widget, self._row, 1, 1, 1 if extra else 2)
        if extra:
            self._grid.addWidget(extra, self._row, 2)
        self._row += 1

    def _pick_button(self, own: bool, tip: str, done: Callable[[GeomRef, bool], None]) -> QToolButton:
        button = QToolButton()
        button.setIcon(action_icon("pick", self._colors(), 16))
        button.setToolTip(tip)
        button.clicked.connect(lambda: self.pick_requested.emit(self.part_id, own, done))
        return button

    def _combo(self, chosen: Callable[[str], None]) -> QComboBox:
        box = QComboBox()
        box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        box.setMinimumContentsLength(8)
        box.activated.connect(lambda _i: chosen(box.currentData()))
        return box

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
                GeomRef(self._placement().target.part, key[2:]), key.startswith("e:")))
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
            self._grid.addWidget(self.relative, self._row, 0, 1, 3)
            self._row += 1
        self.mirror = QCheckBox(tr("zrcadlit"))
        self.mirror.clicked.connect(lambda on: self._set_place(mirror=on))
        self._grid.addWidget(self.mirror, self._row, 0, 1, 3)
        self._row += 1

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

    def _outline_rows(self) -> None:
        self.text = OutlineText()
        self.text.setMinimumHeight(150)
        self.text.setToolTip(tr("Jeden uzel na řádek: y z\narc y z r rádius – oblouk do uzlu\n"
                                "arc y z via y z – oblouk přes bod\nhole – dál následuje díra"))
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
        self._text_shown: str | None = None

    # ── hodnoty ─────────────────────────────────────────────────────────────

    def _part(self):
        return self.session.document.parts[self.part_id]

    def _placement(self):
        return self._part().placement

    @staticmethod
    def _options(box: QComboBox, options: list[tuple[str, str]], chosen: str) -> None:
        if [(box.itemText(i), box.itemData(i)) for i in range(box.count())] != options:
            box.clear()
            for label, key in options:
                box.addItem(label, key)
        box.setCurrentIndex(box.findData(chosen))

    def _fill(self) -> None:
        doc, res, part = self.session.document, self.session.resolved, self._part()
        p, values = part.placement, res.values
        for key, field in self.dims.items():
            field.show_text(part.dims.get(key, ""), values)
        if part.kind == OUTLINE:
            text = format_outline(part.outline or Outline())
            if text != self._text_shown:
                self._text_shown = text
                self.text.setPlainText(text)
                self._explain(None)
        built = res.parts.get(self.part_id)
        if part.kind != OUTLINE:
            self.convert_button.setEnabled(built is not None)
        names = list(built.points) if built else [p.ref]
        self._options(self.ref, [(point_label(n), n) for n in names], p.ref)
        taboo = all_dependents(doc, self.part_id)
        hosts = [(tr("počátek souřadnic"), "")] + [(q.name, q.id) for q in doc.parts.values() if q.id not in taboo]
        self._options(self.host, hosts, p.target.part if p.kind != "origin" and p.target else "")
        if p.kind != "origin":
            host = res.parts.get(p.target.part)
            options = [(tr("bod: {name}", name=point_label(n)), f"p:{n}") for n in host.points] if host else []
            options += [(tr("hrana: {name}", name=edge_label(n)), f"e:{n}") for n in host.edges] if host else []
            self._options(self.target, options, f"{'e' if p.kind == 'edge' else 'p'}:{p.target.name}")
        if p.kind == "edge":
            self.datum.setCurrentIndex(self.datum.findData(p.datum))
            self.relative.setChecked(p.relative_angle)
        self.d1.show_text(p.d1, values)
        self.d2.show_text(p.d2, values)
        self.angle.show_text(p.angle, values)
        self.mirror.setChecked(p.mirror)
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

    def _fill_choices(self) -> None:
        """Odmítnutá volba se v seznamu vrátí na platnou."""
        p = self._placement()
        self.ref.setCurrentIndex(self.ref.findData(p.ref))
        self.host.setCurrentIndex(self.host.findData(p.target.part if p.kind != "origin" and p.target else ""))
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

    def _set_host(self, host: str) -> None:
        if not host:
            self._rebase(kind="origin")
        elif self._placement().kind == "origin" or self._placement().target.part != host:
            self._rebase(kind="point", target=GeomRef(host, "centroid"), relative_angle=False)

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
                if p.kind == "point" and p.target == GeomRef(pid, old):
                    p.target = GeomRef(pid, new)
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
                elif p.kind == "point" and p.target == GeomRef(pid, name):
                    q.placement = moved(d, q.id, kind="origin")
            gone = next(c for c in d.parts[pid].points if c.name == name)
            for c in d.parts[pid].points:
                if c.base == name:
                    c.base, c.dy, c.dz = gone.base, f"({gone.dy})+({c.dy})", f"({gone.dz})+({c.dz})"
            d.parts[pid].points.remove(gone)
        self._change(tr("Smazání"), fn)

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
        if self.part_id and self._part().kind == OUTLINE and self.text.toPlainText() != self._text_shown:
            return self.apply_text()
        return True

    def revert_text(self) -> None:
        self.text.setPlainText(self._text_shown or "")
        self._explain(None)

    def apply_text(self) -> bool:
        pid, res = self.part_id, self.session.resolved
        try:
            outline = parse_outline(self.text.toPlainText(), self._part().outline)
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
        self.parameters = ParameterPanel(session)
        self.addWidget(self.tree)
        for w in (self.card, self.parameters):
            area = QScrollArea(widgetResizable=True)
            area.setWidget(w)
            self.addWidget(area)
        self.setChildrenCollapsible(False)
        self.setSizes([130, 480, 130])


