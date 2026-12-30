"""Hlavní okno: nabídky, lišty, práce se soubory a propojení panelů."""
from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import TypeVar

from PySide6.QtCore import QPoint, QSize, Qt, QTimer
from PySide6.QtGui import QAction, QActionGroup, QCloseEvent, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QSplitter,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from ..i18n import DEFAULT, set_language, tr
from ..io.beamer import save_beamer
from ..io.cad import SUFFIXES, CadError, read_cad
from ..io.catalog import CatalogItem, load_catalog, save_user_item
from ..io.clip import copy_parts, paste_parts
from ..io.femfile import FEM_SUFFIXES, FemError, read_fem
from ..io.sect import load_sect
from ..model.document import OUTLINE, Document, Operation, Part, Placement, part_of, piece_id
from ..model.edit import delete_operation, set_free
from ..model.resolve import resolve
from ..model.shapes import SHAPES
from . import theme
from .cad_dialog import CadDialog
from .canvas import Canvas
from .catalog_dialog import CatalogDialog
from .fem_dialog import FemDialog
from .fields import CommitField
from .icons import action_icon, shape_icon
from .inbox import MACRO, Inbox
from .manual import ManualWindow
from .operation_card import OPERATIONS
from .parts_panel import PartsPanel
from .results_panel import ResultsPanel
from .session import Session
from .settings import Settings, catalog_dir
from .tools import InsertTool, PickTool

_Dialog = TypeVar("_Dialog", CadDialog, FemDialog)
THEMES = {"grey": "Šedý", "light": "Světlý", "dark": "Tmavý", "system": "Podle Windows"}
EXAMPLE_DIR = Path(__file__).parent.parent.parent / "examples"
EXAMPLES = {"stringer.sect": "Podélník s příložkami", "fuselage_tub.sect": "Vana trupu",
            "wing_section.stp": "Řez křídlem ze STEP", "fuselage_section.bdf": "Úsek trupu z Nastranu"}
EXAMPLE_PARTS = ["Podélník", "Příložka", "Potah", "Podlaha", "Klobouk", "Z výztuha", "Lem"]


def source_texts() -> list[str]:
    return [*THEMES.values(), *EXAMPLES.values(), *EXAMPLE_PARTS]


def load_example(path: Path) -> Document:
    """Příklad s názvy dílů v jazyce programu."""
    doc = load_sect(path)
    for part in doc.parts.values():
        word, space, number = part.name.rpartition(" ")
        part.name = tr(word) + space + number if number.isdigit() else tr(part.name)
    return doc


class MainWindow(QMainWindow):
    def __init__(self, session: Session | None = None):
        super().__init__()
        self.settings = Settings()
        self.session = session or Session(parent=self)
        set_language(self.settings.text("language", DEFAULT))
        self.session.joined_export = self.settings.flag("joined_export")
        self.setAcceptDrops(True)
        self.resize(1360, 860)
        self._apply_theme()
        self._build()
        self.session.changed.connect(self._on_changed)
        self.session.selection_changed.connect(self._on_selection)
        self.session.refused.connect(self.show_message)
        self._manual: ManualWindow | None = None
        self.inbox = Inbox(self)
        self.inbox.received.connect(self._from_catia)
        geometry = self.settings.raw("geometry")
        if geometry:
            self.restoreGeometry(geometry)

    # ── sestavení okna ──────────────────────────────────────────────────────

    @property
    def colors(self) -> dict:
        return theme.tokens(self.settings.text("theme", "grey"))

    def _apply_theme(self) -> None:
        theme.apply_theme(QApplication.instance(), self.settings.text("theme", "grey"))

    def _build(self) -> None:
        """Vytvoří obsah okna; po změně motivu nebo jazyka se zavolá znovu."""
        old = getattr(self, "canvas", None)
        for bar in self.findChildren(QToolBar):
            self.removeToolBar(bar)
            bar.deleteLater()
        for action in self.actions():
            self.removeAction(action)
            action.deleteLater()
        self.menuBar().clear()

        self.canvas = Canvas(self.session)
        self.canvas.colors = self.colors
        self.parts = PartsPanel(self.session, lambda: self.colors)
        self.results = ResultsPanel(self.session)
        self.errors = QLabel(objectName="errors")
        self.errors.setWordWrap(True)
        middle = QWidget()
        box = QVBoxLayout(middle)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(0)
        box.addWidget(self.errors)
        box.addWidget(self.canvas, 1)
        self.split = QSplitter(Qt.Orientation.Horizontal)
        for w in (self.parts, middle, self.results):
            self.split.addWidget(w)
        self.split.setStretchFactor(1, 1)
        self.split.setCollapsible(1, False)
        self.split.setSizes([360, 620, 380])
        state = self.settings.raw("split")
        if state:
            self.split.restoreState(state)

        self._make_actions()
        status = self.statusBar()
        for label in status.findChildren(QLabel):
            status.removeWidget(label)
            label.deleteLater()
        self.hint = QLabel()
        self.position = QLabel()
        status.addWidget(self.hint, 1)
        status.addPermanentWidget(self.position)

        self.canvas.cursor_moved.connect(self._show_position)
        self.canvas.tool_changed.connect(self._on_tool)
        self.canvas.message.connect(self.show_message)
        self.canvas.placed.connect(self._focus_dims)
        self.canvas.menu_requested.connect(self.show_menu)
        for card in (self.parts.card, self.parts.operation):
            card.pick_requested.connect(
                lambda item, own, done: self.canvas.set_tool(PickTool(self.canvas, item, own, done)))
        for name in ("snap_enabled", "grid_enabled", "show_marks"):
            setattr(self.canvas, name, self.settings.flag(name))
        try:
            self.canvas.fixed_grid = float(self.settings.text("grid", "0"))
        except ValueError:
            self.canvas.fixed_grid = 0.0
        replaced = self.takeCentralWidget()
        if replaced:
            replaced.hide()
            replaced.deleteLater()
        self.setCentralWidget(self.split)
        if old is not None:
            self.canvas.scale, self.canvas.offset = old.scale, old.offset
        self._on_changed()
        self._on_selection()
        self._on_tool()

    def _action(self, text: str, run, keys: str | QKeySequence.StandardKey | None = None, icon: str = "",
                checked: bool | None = None, in_field: bool = False) -> QAction:
        """Akce okna. Rozepsané pole se před ní potvrdí, pokud nepatří právě jemu (``in_field``)."""
        action = QAction(text, self)
        if keys is not None:
            action.setShortcut(QKeySequence(keys))
        if icon:
            action.setIcon(action_icon(icon, self.colors))
        if checked is not None:
            action.setCheckable(True)
            action.setChecked(checked)
            action.toggled.connect(run)
        else:
            action.triggered.connect(lambda _=False: (in_field or self.finish_editing(), run()))
        shown = action.shortcut().toString(QKeySequence.SequenceFormat.NativeText)
        action.setToolTip(f"{text.replace('&', '')}  ({shown})" if shown else text.replace("&", ""))
        self.addAction(action)
        return action

    def _make_actions(self) -> None:
        a, std = self._action, QKeySequence.StandardKey
        self.act_new = a(tr("Nový"), self.new, std.New, "new")
        self.act_open = a(tr("Otevřít…"), self.open_dialog, std.Open, "open")
        self.act_import = a(tr("Importovat STEP nebo IGES…"), self.import_dialog, "Ctrl+I", "import")
        self.act_fem = a(tr("Řez modelem z Nastranu nebo Abaqusu…"), self.fem_dialog, "Ctrl+Shift+I", "mesh")
        self.act_macro = a(tr("Uložit makro pro CATIA V5…"), self.save_macro)
        self.act_save = a(tr("Uložit"), self.save, std.Save, "save")
        self.act_save_as = a(tr("Uložit jako…"), self.save_as, "Ctrl+Shift+S")
        self.act_beamer = a(tr("Uložit pro BEAMER…"), self.export_beamer)
        self.act_joined = a(tr("Pro BEAMER dotýkající se díly spojit"), self._set_joined,
                            checked=self.session.joined_export)
        self.act_quit = a(tr("Konec"), self.close)
        self.act_undo = a(tr("Zpět"), self.undo, std.Undo, "undo")
        self.act_redo = a(tr("Znovu"), self.session.redo, "Ctrl+Y", "redo", in_field=True)
        self.act_copy = a(tr("Kopírovat díly"), self.copy, std.Copy, in_field=True)
        self.act_cut = a(tr("Vyjmout díly"), self.cut, std.Cut, in_field=True)
        self.act_paste = a(tr("Vložit díly"), self.paste, std.Paste, in_field=True)
        self.act_duplicate = a(tr("Zdvojit"), self.duplicate, "Ctrl+D", "duplicate")
        self.act_delete = a(tr("Smazat"), lambda: self._home().delete_selected())
        self.act_all = a(tr("Vybrat vše"), self.select_all, std.SelectAll, in_field=True)
        self.act_turn = a(tr("Otočit o 90°") + "\tR", lambda: self._home().turn_selected())
        self.act_mirror = a(tr("Zrcadlit") + "\tM", lambda: self._home().turn_selected(mirror=True))
        self.act_free = a(tr("Volný pohyb"), self.toggle_free)
        self.act_free.setCheckable(True)
        self.act_fit = a(tr("Zobrazit vše") + "\tF", self.canvas.fit, icon="fit")
        self.act_grid = a(tr("Mřížka"), lambda on: self._toggle("grid_enabled", on), "Ctrl+G", "grid",
                          self.settings.flag("grid_enabled"))
        self.act_snap = a(tr("Přichytávat k dílům"), lambda on: self._toggle("snap_enabled", on), "F9", "snap",
                          self.settings.flag("snap_enabled"))
        self.act_marks = a(tr("Těžiště a hlavní osy"), lambda on: self._toggle("show_marks", on), icon="marks",
                           checked=self.settings.flag("show_marks"))
        self.act_grid_step = a(tr("Krok mřížky…"), self.ask_grid)
        self.act_draw = a(tr("Kreslit obrys"), lambda: self.canvas.draw_outline(), "Ctrl+L", "outline")
        self.act_line = a(tr("Kreslit čáru s tloušťkou"), lambda: self.canvas.draw_outline(line=True),
                          "Ctrl+Shift+L", "line")
        self.act_array = a(tr("Rozmístit v řadě"), lambda: self.parts.card.start_array(), icon="array")
        self.act_detach = a(tr("Osamostatnit kus"), lambda: self.parts.card.array.detach_piece())
        self.act_omit = a(tr("Vynechat kus"), lambda: self.parts.card.array.omit_piece())
        self.act_explode = a(tr("Rozpadnout řadu"), lambda: self.parts.card.array.explode_array())
        self.act_hole = a(tr("Kreslit díru do obrysu"), self.draw_hole)
        self.act_nodes = a(tr("Upravit uzly obrysu"), self.edit_nodes)
        self.act_catalog = a(tr("Katalog profilů…"), self.open_catalog, "Ctrl+K", "catalog")
        self.act_to_catalog = a(tr("Uložit profil do katalogu…"), self.save_to_catalog)
        self.ops = {kind: a(tr(label), lambda kind=kind: self.combine(kind), icon=kind)
                    for kind, label in OPERATIONS.items()}
        self.act_split = a(tr("Rozpadnout operaci"), self.split_operation)
        self.act_manual = a(tr("Manuál"), self.show_manual, std.HelpContents)
        self.act_about = a(tr("O programu"), self.about)
        self.shape_actions = {}
        for key, shape in SHAPES.items():
            action = a(tr(shape.label), lambda key=key: self.insert_shape(key))
            action.setIcon(shape_icon(key, self.colors))
            self.shape_actions[key] = action

        bar = self.menuBar()
        menu = bar.addMenu(tr("Soubor"))
        menu.addActions([self.act_new, self.act_open])
        self.recent = menu.addMenu(tr("Naposledy otevřené"))
        self.recent.aboutToShow.connect(self._fill_recent)
        examples = menu.addMenu(tr("Příklady"))
        for name, label in EXAMPLES.items():
            action = examples.addAction(tr(label), lambda name=name: self.open_example(EXAMPLE_DIR / name))
            action.setEnabled((EXAMPLE_DIR / name).is_file())
        menu.addActions([self.act_save, self.act_save_as])
        menu.addSeparator()
        menu.addActions([self.act_import, self.act_fem, self.act_macro])
        menu.addSeparator()
        menu.addActions([self.act_beamer, self.act_joined])
        menu.addSeparator()
        menu.addAction(self.act_quit)
        menu = bar.addMenu(tr("Úpravy"))
        menu.addActions([self.act_undo, self.act_redo])
        menu.addSeparator()
        menu.addActions([self.act_cut, self.act_copy, self.act_paste, self.act_duplicate, self.act_delete,
                         self.act_all])
        menu.addSeparator()
        menu.addActions([self.act_turn, self.act_mirror, self.act_free])
        menu.addSeparator()
        menu.addActions([self.act_array, self.act_detach, self.act_omit, self.act_explode])
        menu = bar.addMenu(tr("Vložit"))
        group = ""
        for key, shape in SHAPES.items():
            if group and shape.group != group:
                menu.addSeparator()
            group = shape.group
            menu.addAction(self.shape_actions[key])
        menu.addSeparator()
        menu.addActions([self.act_catalog, self.act_draw, self.act_line])
        menu = bar.addMenu(tr("Tvar"))
        menu.addActions([*self.ops.values(), self.act_split])
        menu.addSeparator()
        menu.addActions([self.act_nodes, self.act_hole, self.act_to_catalog])
        menu = bar.addMenu(tr("Zobrazení"))
        menu.addActions([self.act_fit, self.act_grid, self.act_grid_step, self.act_snap, self.act_marks])
        menu.addSeparator()
        self._choices(menu.addMenu(tr("Motiv")), "theme", {k: tr(v) for k, v in THEMES.items()}, "grey")
        self._choices(menu.addMenu("Jazyk / Language"), "language", {"en": "English", "cs": "Čeština"},
                      DEFAULT)
        bar.addMenu(tr("Nápověda")).addActions([self.act_manual, self.act_about])

        top = QToolBar(tr("Hlavní lišta"), objectName="top", movable=False)
        top.setIconSize(QSize(20, 20))
        for group_ in ([self.act_new, self.act_open, self.act_save], [self.act_undo, self.act_redo],
                       [self.act_catalog, self.act_import, self.act_fem],
                       [self.act_duplicate, self.act_array], [*self.ops.values()],
                       [self.act_fit, self.act_grid, self.act_snap, self.act_marks]):
            top.addActions(group_)
            top.addSeparator()
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, top)
        side = QToolBar(tr("Tvary"), objectName="shapes", movable=False)
        side.setIconSize(QSize(26, 26))
        group = ""
        for key, shape in SHAPES.items():
            if group and shape.group != group:
                side.addSeparator()
            group = shape.group
            side.addAction(self.shape_actions[key])
        side.addSeparator()
        side.addActions([self.act_draw, self.act_line])
        self.addToolBar(Qt.ToolBarArea.LeftToolBarArea, side)

    def _choices(self, menu, key: str, options: dict[str, str], default: str) -> None:
        group = QActionGroup(menu)
        for value, label in options.items():
            action = menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(self.settings.text(key, default) == value)
            action.triggered.connect(lambda _=False, value=value: self.set_look(key, value))
            group.addAction(action)

    def set_look(self, key: str, value: str) -> None:
        """Změna motivu nebo jazyka; okno se přestaví se stejným průřezem."""
        self.settings.set(key, value)
        self.finish_editing()
        self.canvas.set_tool()
        set_language(self.settings.text("language", DEFAULT))
        self._apply_theme()
        self._remember_layout()
        self._build()

    def context_menu(self) -> QMenu:
        """Nabídka pravého tlačítka podle toho, co je vybrané."""
        menu = QMenu(self)
        menu.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        if not self.session.selection:
            menu.addActions([self.act_paste, self.act_all, self.act_fit])
            return menu
        menu.addActions([self.act_duplicate, self.act_copy, self.act_delete])
        menu.addSeparator()
        menu.addActions([self.act_turn, self.act_mirror, self.act_free])
        array = [a for a in (self.act_array, self.act_detach, self.act_omit, self.act_explode) if a.isEnabled()]
        if array:
            menu.addSeparator()
            menu.addActions(array)
        shape = [a for a in (*self.ops.values(), self.act_split, self.act_nodes, self.act_hole) if a.isEnabled()]
        if shape:
            menu.addSeparator()
            menu.addActions(shape)
        return menu

    def show_menu(self, where: QPoint) -> None:
        self.context_menu().popup(where)

    # ── stav ────────────────────────────────────────────────────────────────

    def show_message(self, text: str) -> None:
        if text:
            self.statusBar().showMessage(text, 9000)
        else:
            self.statusBar().clearMessage()

    def _show_position(self, p) -> None:
        self.position.setText(f"y {p[0]:.3f}   z {p[1]:.3f} mm" if p else "")

    def _on_tool(self) -> None:
        self.act_undo.setEnabled(self.session.history.can_undo or self.canvas.tool.can_undo)
        self.hint.setText(self.canvas.tool.hint or tr(
            "Díl přitáhnete myší k jinému · prostřední tlačítko posouvá · kolečko přibližuje · F zobrazí vše"))

    def _on_changed(self) -> None:
        s, h = self.session, self.session.history
        name = s.path.name if s.path else tr("bez názvu")
        self.setWindowTitle(f"{name}[*] – SECTIONER")
        self.setWindowModified(h.is_dirty)
        self.act_undo.setEnabled(h.can_undo or self.canvas.tool.can_undo)
        self.act_redo.setEnabled(h.can_redo)
        self.act_undo.setText(tr("Zpět: {what}", what=h.undo_label) if h.can_undo else tr("Zpět"))
        self.act_redo.setText(tr("Znovu: {what}", what=h.redo_label) if h.can_redo else tr("Znovu"))
        lines = [why if key.startswith("param:") else f"{s.document.label(key)}: {why}"
                 for key, why in s.resolved.errors.items()]
        self.errors.setText(tr("Zadání má chybu, výsledky nejsou k dispozici.") + "\n" + "\n".join(lines[:6]))
        self.errors.setVisible(bool(lines))
        self._on_selection()

    def _on_selection(self) -> None:
        doc, chosen = self.session.document, self.session.selection
        roots = self._operands()
        one = doc.parts.get(chosen[0]) if len(chosen) == 1 else None
        for action in self.ops.values():
            action.setEnabled(len(roots) >= 2)
        self.act_split.setEnabled(any(i in doc.operations for i in chosen))
        for action in (self.act_copy, self.act_cut, self.act_duplicate, self.act_delete, self.act_turn,
                       self.act_mirror, self.act_free):
            action.setEnabled(bool(chosen))
        self.act_free.setChecked(self._all_free())
        built = bool(one and one.id in self.session.resolved.parts)
        in_row = bool(built and one.array)
        piece = in_row and piece_id(one.id, self.session.piece) in self.session.resolved.copies
        self.act_array.setEnabled(built and not in_row)
        self.act_explode.setEnabled(in_row)
        self.act_detach.setEnabled(piece)
        self.act_omit.setEnabled(piece)
        self.act_nodes.setEnabled(built and one.outline is not None)
        self.act_hole.setEnabled(built and one.kind == OUTLINE)
        self.act_to_catalog.setEnabled(built and one.kind in SHAPES)
        self._on_tool()

    def finish_editing(self) -> bool:
        """Potvrdí rozepsané hodnoty; False, když některou model nepřijal."""
        self.parts.tree.finish_editing()
        good = self.parts.card.finish_editing()
        for field in self.parts.findChildren(CommitField):
            field.submit()                       # pole nahrazené mezitím novým už nic nezapíše
        return good and not any(f.is_rejected for f in self.parts.findChildren(CommitField) if not f.is_retired)

    def _ready(self) -> bool:
        """Před vším, co z průřezu něco odnáší: rozepsané hodnoty musí být v modelu."""
        self.canvas.set_tool()
        good = self.finish_editing()
        if not good:
            self.show_message(tr("Nejdřív opravte označené pole, nebo ho klávesou Esc vraťte."))
        return good

    def undo(self) -> None:
        if self.canvas.tool.can_undo:
            self.canvas.tool.undo()
        else:
            self.session.undo()

    def _home(self):
        """Nástroj výběru; rozdělaná práce jiného nástroje se zruší."""
        self.canvas.set_tool()
        return self.canvas.tool

    def _toggle(self, name: str, on: bool) -> None:
        self.settings.set(name, on)
        setattr(self.canvas, name, on)
        self.canvas.update()

    def _set_joined(self, on: bool) -> None:
        self.settings.set("joined_export", on)
        self.session.joined_export = on

    def ask_grid(self) -> None:
        value, ok = QInputDialog.getDouble(self, tr("Krok mřížky"), tr("Krok v mm, 0 = podle přiblížení:"),
                                           self.canvas.fixed_grid, 0, 10_000, 3)
        if ok:
            self.settings.set("grid", f"{value:g}")
            self.canvas.fixed_grid = value
            self.canvas.update()

    # ── vkládání a operace ──────────────────────────────────────────────────

    def insert_shape(self, kind: str) -> None:
        dims = {d.key: f"{d.default:g}" for d in SHAPES[kind].dims if d.default is not None}
        self._insert(Part("", self.session.document.new_name(tr(SHAPES[kind].label)), kind, dims))

    def _insert(self, part: Part) -> None:
        self.canvas.set_tool()
        doc = self.session.document
        part.id = doc.new_id()
        if doc.parts:
            self.canvas.set_tool(InsertTool(self.canvas, part))
            self.canvas.setFocus()
            return
        part.placement = Placement()
        if not self.session.change(tr("Vložení dílu"), lambda d: d.parts.__setitem__(part.id, part)):
            self.session.select([part.id])
            self.canvas.fit()
            self._focus_dims(part.id)

    def _focus_dims(self, part_id: str) -> None:
        fields = list(self.parts.card.dims.values())
        if self.parts.card.part_id == part_id and fields:
            fields[0].edit.setFocus()
            fields[0].edit.selectAll()

    def _operands(self) -> list[str]:
        """Vybrané položky pro operaci; za díl uvnitř operace celá operace."""
        doc = self.session.document
        owner = {i: o.id for o in doc.operations.values() for i in (o.target, *o.tools)}
        out: list[str] = []
        for item in self.session.selection:
            seen = {item}
            while item in owner and owner[item] not in seen:
                item = owner[item]
                seen.add(item)
            if item not in out:
                out.append(item)
        return out

    def combine(self, kind: str) -> None:
        """První vybraný je cíl, ostatní jsou nástroje."""
        items = self._operands()
        if len(items) < 2:
            return
        doc = self.session.document
        op = Operation(doc.new_id("o"), doc.new_name(tr(OPERATIONS[kind])), kind, items[0], items[1:])
        if not self.session.change(tr(OPERATIONS[kind]), lambda d: d.operations.__setitem__(op.id, op)):
            self.session.select([op.id])

    def split_operation(self) -> None:
        chosen = [i for i in self.session.selection if i in self.session.document.operations]

        def fn(d: Document) -> None:
            for item in chosen:
                if item in d.operations:
                    delete_operation(d, item)
        self.session.change(tr("Rozpad operace"), fn)

    def _all_free(self) -> bool:
        doc = self.session.document
        return bool(self.session.selection) and all(
            (doc.parts.get(i) or doc.operations[i]).free for i in self.session.selection)

    def toggle_free(self) -> None:
        """Odváže vybrané objekty od ostatních, nebo jim volný pohyb zase vypne."""
        self.canvas.set_tool()
        chosen, on = list(self.session.selection), not self._all_free()

        def fn(d: Document) -> None:
            for item in chosen:
                set_free(d, resolve(d), item, on)
        self.session.change(tr("Volný pohyb"), fn)
        self.act_free.setChecked(self._all_free())

    def draw_hole(self) -> None:
        self.canvas.draw_outline(self.session.selection[0])

    def edit_nodes(self) -> None:
        self.canvas.edit_outline(self.session.selection[0])
        self.canvas.setFocus()

    def open_catalog(self) -> None:
        items, warnings = load_catalog(catalog_dir())
        dialog = CatalogDialog(items, self.colors, self)
        if warnings:
            self.show_message(" ".join(warnings))
        if dialog.exec() and dialog.chosen:
            self.insert_item(dialog.chosen)

    def insert_item(self, item: CatalogItem) -> None:
        used = {p.name for p in self.session.document.parts.values()}
        name = item.code if item.code not in used else self.session.document.new_name(item.code)
        self._insert(Part("", name, item.kind, item.dims_mm()))

    def save_to_catalog(self) -> None:
        if not self._ready():
            return
        part = self.session.document.parts[self.session.selection[0]]
        built = self.session.resolved.parts.get(part.id)
        if built is None:
            return
        name, ok = QInputDialog.getText(self, tr("Uložit profil do katalogu"), tr("Označení:"), text=part.name)
        if not ok or not name.strip():
            return
        from ..model.expr import evaluate
        dims = {k: evaluate(v, self.session.resolved.values) for k, v in part.dims.items() if v.strip()}
        try:
            save_user_item(catalog_dir(), CatalogItem("", name.strip(), part.kind, dims))
        except (OSError, ValueError) as e:
            self._complain(tr("Profil nejde uložit."), str(e))
            return
        self.show_message(tr("Profil „{name}“ je v katalogu.", name=name.strip()))

    # ── schránka ────────────────────────────────────────────────────────────

    def _field_has_focus(self, method: str) -> bool:
        """Zkratky pro schránku patří textovému poli, když se v něm píše."""
        w = QApplication.focusWidget()
        if w is None or w is self.canvas or not hasattr(w, method) or not self.isAncestorOf(w):
            return False
        getattr(w, method)()
        return True

    def _copied(self) -> str:
        """Vybrané díly jako text; díl s chybou nejde zkopírovat celý, proto se odmítne."""
        if not self._ready():
            return ""
        s = self.session
        bad = [s.document.label(i) for i in s.selected_parts if i not in s.resolved.parts]
        if bad:
            self.show_message(tr("Díly s chybou nejde kopírovat: {names}.", names=", ".join(bad)))
        return copy_parts(s.document, s.resolved, s.selected_parts) if s.selected_parts and not bad else ""

    def _copy_selection(self) -> bool:
        text = self._copied()
        if text:
            QApplication.clipboard().setText(text)      # QMimeData z Pythonu ve schránce shodí ukončení programu
        return bool(text)

    def copy(self) -> None:
        if not self._field_has_focus("copy"):
            self._copy_selection()

    def cut(self) -> None:
        if not self._field_has_focus("cut") and self._copy_selection():
            self._home().delete_selected()

    def paste(self) -> None:
        if self._field_has_focus("paste"):
            return
        self._paste_text(QApplication.clipboard().text(), tr("Vložení dílu"))

    def duplicate(self) -> None:
        text = self._copied()
        if text:
            self._paste_text(text, tr("Zdvojení"))

    def _paste_text(self, text: str, label: str) -> None:
        added: list[str] = []
        step = self.canvas.grid_step * 2

        def fn(d: Document) -> None:
            added[:] = paste_parts(d, text)
            for pid in added:                    # kopie se posune, aby nezakryla předlohu
                p = d.parts[pid].placement
                if p.kind == "origin":
                    p.d1, p.d2 = _plus(p.d1, step), _plus(p.d2, -step)
        if not self.session.change(label, fn):
            asm = self.session.resolved.assembly
            self.session.select(asm.outer(pid) for pid in added)

    def select_all(self) -> None:
        if not self._field_has_focus("selectAll"):
            self.canvas.set_tool()
            self.session.select(map(part_of, self.session.resolved.assembly.top))

    # ── soubory ─────────────────────────────────────────────────────────────

    def _complain(self, title: str, why: str) -> None:
        QMessageBox.warning(self, "SECTIONER", f"{title}\n\n{why}")

    def may_discard(self) -> bool:
        """Zeptá se na neuložené změny; False znamená nic nedělat."""
        self.canvas.set_tool()
        if self.finish_editing() and not self.session.history.is_dirty:
            return True
        box = QMessageBox(QMessageBox.Icon.Question, "SECTIONER", tr("Uložit změny v průřezu?"), parent=self)
        save = box.addButton(tr("Uložit"), QMessageBox.ButtonRole.AcceptRole)
        drop = box.addButton(tr("Zahodit"), QMessageBox.ButtonRole.DestructiveRole)
        box.addButton(tr("Zrušit"), QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is save:
            return self.save()
        return box.clickedButton() is drop

    def new(self) -> None:
        if self.may_discard():
            self.session.reset()
            self.canvas.fit()

    def _folder(self) -> str:
        return str(self.session.path.parent) if self.session.path else self.settings.text("folder")

    def open_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr("Otevřít průřez"), self._folder(),
                                              tr("Průřez SECTIONER") + " (*.sect)")
        if path:
            self.open_path(Path(path))

    def open_path(self, path: Path) -> bool:
        if not self.may_discard():
            return False
        path = path.absolute()
        try:
            self.session.open(path)
        except (OSError, ValueError) as e:
            self._complain(tr("Soubor {name} nejde otevřít.", name=path.name), str(e))
            return False
        self._remember(path)
        self.canvas.fit()
        return True

    def open_example(self, path: Path) -> bool:
        """Příklad se otevře jako nový neuložený průřez, takže zůstane pro příště beze změny."""
        if not self.may_discard():
            return False
        if path.suffix != ".sect":
            self.session.reset()
            return self.open_any(path)
        self.session.reset(load_example(path))
        self.canvas.fit()
        return True

    def import_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr("Importovat STEP nebo IGES"), self._cad_folder(),
                                              tr("Soubory z CADu") + " (*.stp *.step *.igs *.iges)")
        if path and self.import_cad(Path(path)):
            self.settings.set("cad_folder", str(Path(path).parent))

    def _cad_folder(self) -> str:
        return self.settings.text("cad_folder") or self._folder()

    def import_cad(self, path: Path) -> bool:
        """Přidá do průřezu tvary z CADu. Co už v průřezu je, zůstane."""
        dialog = self._import(lambda: CadDialog(read_cad(path), self.session.document,
                                                self.session.resolved.values, self.colors, self))
        return dialog is not None and self._add_imported(tr("Import z CADu"), dialog)

    def fem_dialog(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, tr("Řez modelem z Nastranu nebo Abaqusu"),
                                              self.settings.text("fem_folder") or self._folder(),
                                              tr("Vstupy řešičů") + " (*.bdf *.nas *.dat *.inp)")
        if path and self.import_fem(Path(path)):
            self.settings.set("fem_folder", str(Path(path).parent))

    def import_fem(self, path: Path) -> bool:
        """Přidá do průřezu řez konečněprvkovým modelem."""
        dialog = self._import(lambda: FemDialog(read_fem(path), self.session.resolved.values, self.colors,
                                                self.settings.text("fem_units", "mm"), self))
        if dialog is None:
            return False
        self.settings.set("fem_units", dialog.units.currentData())
        return self._add_imported(tr("Řez modelem"), dialog)

    def _import(self, make: Callable[[], _Dialog]) -> _Dialog | None:
        """Přečte soubor a ukáže jeho dialog; ``None``, když se nepovedl nebo ho uživatel zrušil."""
        if not self._ready():
            return None
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            dialog = make()
        except (CadError, FemError) as e:
            QApplication.restoreOverrideCursor()
            self._complain(tr("Import se nepovedl."), str(e))
            return None
        QApplication.restoreOverrideCursor()
        return dialog if dialog.exec() else None

    def _add_imported(self, label: str, dialog: CadDialog | FemDialog) -> bool:
        added: list[str] = []
        error = self.session.change(label, lambda d: added.extend(dialog.add_to(d)))
        if error:
            self._complain(tr("Import se nepovedl."), error)
            return False
        self.session.select(added)
        self.canvas.fit()
        return True

    def _from_catia(self, path: Path) -> None:
        self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.raise_()
        self.activateWindow()
        QApplication.alert(self)                 # Windows nedovolí vždy vyskočit před CATII
        self.import_cad(path)

    def save_macro(self) -> None:
        path = self._ask_path(tr("Uložit makro pro CATIA V5"), Path(self._folder()) / MACRO.name,
                              "CATScript (*.CATScript)", ".catscript")
        if path is None:
            return
        try:
            path.write_bytes(MACRO.read_bytes())
        except OSError as e:
            self._complain(tr("Soubor {name} nejde uložit.", name=path.name), str(e))
            return
        self.show_message(tr("Uloženo. V CATII ho spusťte přes Tools › Macro › Macros."))

    def open_any(self, path: Path) -> bool:
        """Průřez otevře, řez z CADu nebo ze sítě přidá do otevřeného průřezu."""
        kind = path.suffix.lower()
        if kind in FEM_SUFFIXES:
            return self.import_fem(path)
        return self.import_cad(path) if kind in SUFFIXES else self.open_path(path)

    def _remember(self, path: Path) -> None:
        self.settings.add_recent(str(path))
        self.settings.set("folder", str(path.parent))

    def _fill_recent(self) -> None:
        self.recent.clear()
        for path in self.settings.recent():
            self.recent.addAction(path, lambda path=path: self.open_path(Path(path)))
        self.recent.setEnabled(True)

    def save(self) -> bool:
        return self._save_to(self.session.path) if self.session.path else self.save_as()

    def save_as(self) -> bool:
        start = self.session.path or Path(self._folder()) / f"{tr('průřez')}.sect"
        path = self._ask_path(tr("Uložit průřez"), start, tr("Průřez SECTIONER") + " (*.sect)", ".sect")
        return path is not None and self._save_to(path)

    def _ask_path(self, title: str, start: Path, kinds: str, suffix: str) -> Path | None:
        """Soubor k zápisu. Na přepsání se dialog ptá sám, kromě jména s doplněnou příponou."""
        name, _ = QFileDialog.getSaveFileName(self, title, str(start), kinds)
        if not name:
            return None
        if name.lower().endswith(suffix):
            return Path(name)
        path = Path(name + suffix)
        if path.exists() and QMessageBox.question(
                self, "SECTIONER", tr("Soubor {name} už existuje. Přepsat?", name=path.name)
        ) != QMessageBox.StandardButton.Yes:
            return None
        return path

    def _save_to(self, path: Path) -> bool:
        if not self._ready():
            return False
        try:
            complete = self.session.save(path)
        except OSError as e:
            self._complain(tr("Soubor {name} nejde uložit.", name=path.name), str(e))
            return False
        self._remember(path)
        self.show_message(tr("Uloženo.") if complete else tr(
            "Uloženo. Pro BEAMER v souboru chybí obrys, protože průřez je prázdný nebo má chybu."))
        return True

    def export_beamer(self) -> None:
        if not self._ready():
            return
        if self.session.properties is None:
            self._complain(tr("Průřez nejde uložit pro BEAMER."), tr("Je prázdný nebo má chybu v zadání."))
            return
        name = self.session.path.stem if self.session.path else tr("průřez")
        path = self._ask_path(tr("Uložit pro BEAMER"), Path(self._folder()) / f"{name}.json", "JSON (*.json)",
                              ".json")
        if path is None:
            return
        if self.session.path and path.resolve() == self.session.path.resolve():
            self._complain(tr("Soubor {name} nejde uložit.", name=path.name),
                           tr("Je v něm otevřený průřez, vyberte jiné jméno."))
            return
        try:
            save_beamer(path, path.stem, self.session.resolved, self.session.joined_export)
        except OSError as e:
            self._complain(tr("Soubor {name} nejde uložit.", name=path.name), str(e))
            return
        self.show_message(tr("Uloženo."))

    def show_manual(self) -> None:
        """Manuál vedle okna programu; znovu otevřený jen vystoupí dopředu."""
        if self._manual is None or not self._manual.isVisible():
            self._manual = ManualWindow(self)
            self._manual.show()
        self._manual.raise_()
        self._manual.activateWindow()

    def about(self) -> None:
        text = f"<b>SECTIONER {__version__}</b><p>" + tr(
            "Průřezové charakteristiky složených průřezů.") + "</p><p>" + tr(
            "Výsledky před použitím ověřte nezávislým výpočtem.") + "</p>"
        licenses = Path(__file__).parent.parent.parent / "THIRD_PARTY_LICENSES.txt"
        if licenses.exists():
            text += f'<p><a href="{licenses.as_uri()}">{tr("Licence použitých knihoven")}</a></p>'
        QMessageBox.about(self, "SECTIONER", text)

    # ── události okna ───────────────────────────────────────────────────────

    def keyPressEvent(self, e) -> None:
        if e.key() == Qt.Key.Key_F and not e.modifiers():
            self.canvas.fit()
            return
        super().keyPressEvent(e)

    def dragEnterEvent(self, e) -> None:
        urls = e.mimeData().urls()
        if len(urls) == 1 and Path(urls[0].toLocalFile()).suffix.lower() in (".sect", *SUFFIXES, *FEM_SUFFIXES):
            e.acceptProposedAction()

    def dropEvent(self, e) -> None:
        path = Path(e.mimeData().urls()[0].toLocalFile())
        QTimer.singleShot(0, self, lambda: self.open_any(path))      # dialog nesmí blokovat Průzkumníka

    def _remember_layout(self) -> None:
        self.settings.set_raw("geometry", self.saveGeometry())
        self.settings.set_raw("split", self.split.saveState())

    def closeEvent(self, e: QCloseEvent) -> None:
        if not self.may_discard():
            e.ignore()
            return
        self._remember_layout()
        self.session.close()
        e.accept()


def _plus(text: str, step: float) -> str:
    from ..model.expr import format_number, is_plain_number
    if is_plain_number(text):
        return format_number(float(text.replace(",", ".")) + step)
    return f"{text}{step:+g}"


