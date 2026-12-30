import json
import math

import pytest
from builders import at, at_screen, click, doc, on_edge, outline_part, part
from PySide6.QtCore import QEvent, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QInputDialog, QMessageBox

from sectioner.gui.main_window import EXAMPLE_DIR, EXAMPLES, MainWindow
from sectioner.io.catalog import load_catalog
from sectioner.model.document import GeomRef

KEY = Qt.Key


@pytest.fixture
def window(session):
    w = MainWindow(session)
    w.resize(1300, 800)
    w.show()
    QTest.qWait(1)
    yield w
    w.session.reset()
    w.close()
    w.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def two(session):
    session.reset(doc(part("a", "rect", b=60, h=4),
                      part("s", "rect", on_edge("a", "top", "bottom.mid"), b=30, h=3)))


def test_first_shape_goes_to_the_origin_the_next_follows_the_cursor(session, window):
    window.insert_shape("rect")
    pid, = session.document.parts
    assert session.resolved.parts[pid].points["centroid"] == (0, 0) and session.selection == [pid]
    assert QApplication.focusWidget() in (window.parts.card.dims["b"].edit, None)
    window.insert_shape("circle")
    assert list(session.document.parts) == [pid]
    canvas = window.canvas
    QTest.mouseMove(canvas, at_screen(canvas, (0, 12)))
    QTest.mouseMove(canvas, at_screen(canvas, (1, 14)))
    assert len(session.document.parts) == 2 and not canvas.grab().isNull()
    click(canvas, (1, 14))
    assert len(session.document.parts) == 2 and canvas.tool is canvas._home
    session.undo()
    assert list(session.document.parts) == [pid]


def test_inserted_strap_sticks_to_an_edge(session, window):
    session.reset(doc(part("a", "rect", b=60, h=4)))
    window.canvas.fit()
    window.insert_shape("rect")
    canvas = window.canvas
    QTest.mouseMove(canvas, at_screen(canvas, (0, 6)))
    click(canvas, (0.3, 3.7))
    new = next(p for p in session.document.parts.values() if p.id != "a")
    assert new.placement.kind == "edge" and new.placement.target == GeomRef("a", "top")


def test_insertion_can_be_turned_and_cancelled(session, window):
    session.reset(doc(part("a", "circle", d=5)))
    window.canvas.fit()
    window.insert_shape("rect")
    QTest.mouseMove(window.canvas, at_screen(window.canvas, (2, 1)))
    QTest.keyClick(window.canvas, KEY.Key_R)
    assert session.document.parts["p1"].placement.angle == "90"
    QTest.keyClick(window.canvas, KEY.Key_Escape)
    assert list(session.document.parts) == ["a"] and window.canvas.tool is window.canvas._home
    window.insert_shape("rect")
    window.insert_shape("tube")
    QTest.keyClick(window.canvas, KEY.Key_Return)
    assert session.document.parts["p1"].kind == "tube"


@pytest.mark.parametrize("kind, area", [("union", 60 * 10), ("difference", 600 - math.pi * 9),
                                        ("intersection", math.pi * 9)])
def test_operations(session, window, kind, area):
    session.reset(doc(part("a", "rect", b=60, h=10), part("h", "circle", d=6)))
    session.select(["a", "h"])
    window.ops[kind].trigger()
    assert session.properties.A == pytest.approx(area, rel=2e-5)
    op, = session.document.operations.values()
    assert session.selection == [op.id] and (op.target, op.tools) == ("a", ["h"])
    assert not window.canvas.grab().isNull()
    window.act_split.trigger()
    assert not session.document.operations and len(session.document.parts) == 2
    session.undo()
    session.undo()
    assert not session.history.can_undo


def test_part_inside_an_operation_stands_for_it(session, window):
    session.reset(doc(part("a", "rect", b=60, h=10), part("h", "circle", d=6),
                      part("k", "circle", at(10, 0), d=6)))
    session.select(["a", "h"])
    window.combine("difference")
    session.select(["a", "k"])
    window.combine("difference")
    assert session.properties.A == pytest.approx(600 - 18 * math.pi, rel=2e-5)


def test_copy_paste_keeps_mutual_anchors(session, window):
    two(session)
    session.select(["a", "s"])
    window.canvas.setFocus()
    window.copy()
    window.paste()
    doc_ = session.document
    copies = [p for p in doc_.parts.values() if p.id not in ("a", "s")]
    assert len(copies) == 2 and session.selection == [p.id for p in copies]
    assert copies[1].placement.target.part == copies[0].id
    window.act_duplicate.trigger()
    assert len(session.document.parts) == 6
    session.undo()
    session.undo()
    assert len(session.document.parts) == 2


def test_paste_of_something_else_is_refused(session, window):
    two(session)
    QApplication.clipboard().setText("ahoj")
    window.canvas.setFocus()
    window.paste()
    assert len(session.document.parts) == 2 and window.statusBar().currentMessage()


def test_save_open_and_recent(session, window, tmp_path, monkeypatch):
    two(session)
    target = tmp_path / "řez"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(target), ""))
    session.change("x", lambda d: d.parts["a"].dims.__setitem__("h", "5"))
    assert window.isWindowModified()
    window.act_save.trigger()
    path = tmp_path / "řez.sect"
    assert path.exists() and not window.isWindowModified() and window.windowTitle().startswith("řez.sect")
    saved = session.document
    window.new()
    assert not session.document.parts
    assert window.open_path(path) and session.document == saved
    window._fill_recent()
    assert [a.text() for a in window.recent.actions()] == [str(path)]


def test_broken_file_keeps_the_open_section(session, window, tmp_path, monkeypatch):
    two(session)
    said = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: said.append(a))
    bad = tmp_path / "x.sect"
    bad.write_text("{}", encoding="utf-8")
    assert not window.open_path(bad) and not window.open_path(tmp_path / "není.sect")
    assert len(said) == 2 and len(session.document.parts) == 2


def test_file_with_errors_shows_them(session, window):
    session.reset(doc(part("a", "rect", b="q", h=4)))
    assert window.errors.isVisibleTo(window) and "a:" in window.errors.text()
    session.change("x", lambda d: d.parts["a"].dims.__setitem__("b", "3"))
    assert not window.errors.isVisibleTo(window)


@pytest.mark.parametrize("answer, closed", [(0, True), (1, True), (2, False)])
def test_closing_with_changes_asks(session, window, tmp_path, monkeypatch, answer, closed):
    two(session)
    session.path = tmp_path / "a.sect"
    session.change("x", lambda d: d.parts["a"].dims.__setitem__("h", "5"))
    monkeypatch.setattr(QMessageBox, "exec", lambda self: 0)
    monkeypatch.setattr(QMessageBox, "clickedButton", lambda self: [
        b for b in self.buttons() if self.buttonRole(b) == (QMessageBox.ButtonRole.AcceptRole,
                                                            QMessageBox.ButtonRole.DestructiveRole,
                                                            QMessageBox.ButtonRole.RejectRole)[answer]][0])
    assert window.close() is closed
    assert session.path.exists() is (answer == 0)


def test_beamer_export(session, window, tmp_path, monkeypatch):
    two(session)
    path = tmp_path / "x.json"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(path), ""))
    window.act_beamer.trigger()
    assert len(json.loads(path.read_text(encoding="utf-8"))["section"]["bodies"]) == 1
    window.act_joined.setChecked(False)
    window.act_beamer.trigger()
    assert len(json.loads(path.read_text(encoding="utf-8"))["section"]["bodies"]) == 2


def test_catalogue_dialog_filters(window):
    from sectioner.gui.catalog_dialog import CatalogDialog
    items, _ = load_catalog(None)
    d = CatalogDialog(items, window.colors, window)
    d.search.setText("10137 1005")
    assert d.chosen.code == "AND10137-1005" and d.insert.isEnabled()
    assert not d.preview.grab().isNull()
    d.search.setText("nic takového")
    assert d.chosen is None and not d.insert.isEnabled()
    d.search.clear()
    d.standard.setCurrentIndex(d.standard.findData("AND10138"))
    assert d.chosen.standard == "AND10138"
    window.insert_item(d.chosen)
    assert window.session.document.parts["p1"].name == d.chosen.code


def test_own_profile_goes_to_the_catalogue(session, window, monkeypatch):
    from sectioner.gui.settings import catalog_dir
    session.reset(doc(part("a", "bent_l", h="10*t", b=20, t="t", r=3), t=2))
    session.select(["a"])
    monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: ("Můj L", True))
    window.act_to_catalog.trigger()
    own = [i for i in load_catalog(catalog_dir())[0] if i.code == "Můj L"]
    assert own and own[0].dims_mm()["h"] == "20"


@pytest.mark.parametrize("theme", ["dark", "light", "grey"])
def test_changing_look_keeps_everything(session, window, theme):
    two(session)
    session.select(["s"])
    before, scale = session.document, window.canvas.scale
    window.set_look("theme", theme)
    window.set_look("language", "en")
    QTest.qWait(10)
    assert session.document is before and session.selection == ["s"] and window.canvas.scale == scale
    assert not window.grab().isNull() and window.parts.card.part_id == "s"
    window.set_look("language", "cs")
    session.change("x", lambda d: d.parts["a"].dims.__setitem__("h", "5"))
    assert window.act_undo.isEnabled()


def test_edit_actions_follow_the_selection(session, window):
    session.reset(doc(outline_part("o", "0 0\n60 0\n60 40"), part("b", "rect", b=1, h=1)))
    session.select([])
    assert not window.act_nodes.isEnabled() and not window.act_delete.isEnabled()
    session.select(["o"])
    assert window.act_nodes.isEnabled() and not window.act_to_catalog.isEnabled()
    window.act_nodes.trigger()
    assert window.canvas.tool is not window.canvas._home
    window.act_delete.trigger()
    assert list(session.document.parts) == ["b"]
    window.canvas.setFocus()
    window.select_all()
    assert session.selection == ["b"]


def test_example_opens_as_an_unsaved_copy(session, window):
    assert window.open_example(EXAMPLE_DIR / "stringer.sect")
    assert session.path is None and len(session.document.parts) == 4 and not session.history.is_dirty
    assert set(EXAMPLES) == {p.name for p in EXAMPLE_DIR.iterdir()}


def test_program_starts_in_english_with_english_examples(session, monkeypatch, tmp_path):
    monkeypatch.setenv("SECTIONER_CONFIG", str(tmp_path / "fresh"))
    w = MainWindow(session)
    assert w.menuBar().actions()[0].text() == "File" and w.act_open.text() == "Open…"
    w.open_example(EXAMPLE_DIR / "stringer.sect")
    assert [p.name for p in session.document.parts.values()] == ["Stringer", "Strap 1", "Strap 2", "Strap 3"]
    w.open_example(EXAMPLE_DIR / "fuselage_tub.sect")
    assert all(p.name.isascii() for p in session.document.parts.values())
    session.reset()
    w.close()
    w.deleteLater()
