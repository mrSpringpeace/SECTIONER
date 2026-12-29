"""Chyby nalezené při kontrole oken; každá má svůj test."""
import json
import subprocess
import sys
from pathlib import Path

import pytest
from builders import at, at_screen, click, doc, drag_mouse, on_edge, outline_part, part
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QLineEdit, QMessageBox

from sectioner.gui.main_window import MainWindow
from sectioner.io.clip import copy_parts, paste_parts
from sectioner.io.sect import load_sect
from sectioner.model.document import Document, GeomRef, Operation, Part, Placement
from sectioner.model.resolve import resolve

KEY, CTRL = Qt.Key, Qt.KeyboardModifier.ControlModifier
LEFT, NONE = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier


@pytest.fixture
def window(session, monkeypatch):
    raised = []
    monkeypatch.setattr(sys, "excepthook", lambda *a: raised.append(a))
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: None)
    w = MainWindow(session)
    w.resize(1360, 860)
    w.show()
    w.activateWindow()
    QTest.qWait(1)
    yield w
    w.session.reset()
    w.close()
    w.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert raised == []


def plain(window, *parts, **parameters):
    window.session.reset(doc(*parts, **parameters))
    window.canvas.snap_enabled = window.canvas.grid_enabled = False
    window.canvas.fit()


def rect(pid="a", place=None, b=20, h=10):
    return part(pid, "rect", place, b=b, h=h)


def hold(canvas, start, *ends):
    a = QPointF(at_screen(canvas, start))
    canvas.mousePressEvent(QMouseEvent(QEvent.Type.MouseButtonPress, a, a, LEFT, LEFT, NONE))
    for end in ends:
        b = QPointF(at_screen(canvas, end))
        canvas.mouseMoveEvent(QMouseEvent(QEvent.Type.MouseMove, b, b, Qt.MouseButton.NoButton, LEFT, NONE))
    return lambda: canvas.mouseReleaseEvent(QMouseEvent(QEvent.Type.MouseButtonRelease, b, b, LEFT,
                                                        Qt.MouseButton.NoButton, NONE))


def write(field, text, enter=True):
    field.setFocus()
    field.selectAll()
    QTest.keyClicks(field, text)
    if enter:
        QTest.keyClick(field, KEY.Key_Return)


def test_custom_axis_follows_parameters(session, window):
    plain(window, rect(), t=2)
    results = window.results
    results.axis_fields["y"].show_text("0")
    write(results.axis_fields["y"], "t")
    session.change("x", lambda d: d.parameters.__setitem__("t", "10"))
    assert results.value("own_Iz") == "26666.7"
    session.change("x", lambda d: d.parameters.pop("t"))
    assert results.value("own_Iz") == "–" and results.axis_fields["y"].property("invalid")


def test_dragging_an_anchored_member_moves_the_selection_once(session, window):
    plain(window, rect(), rect("s", on_edge("a", "top", "bottom.mid"), 12, 2))
    session.select(["a", "s"])
    drag_mouse(window.canvas, (0, 6), (10, 6))
    a, s = (session.resolved.parts[i].points["centroid"] for i in "as")
    assert a[0] == pytest.approx(10, abs=0.2) and s[0] == pytest.approx(a[0]) and s[1] - a[1] == pytest.approx(6)
    assert session.document.parts["s"].placement.d1 == "0"


@pytest.mark.parametrize("order", [("t", "b"), ("b", "t")])
def test_paste_keeps_dimensions_with_colliding_parameters(order):
    ours = {"t": "5", "b": "2*t"}
    source = doc(rect(b="b", h=2), **{k: ours[k] for k in order})
    target = doc(t=10, b="2*t")
    ids = paste_parts(target, copy_parts(source, resolve(source), ["a"]))
    r = resolve(target)
    assert r.errors == {} and r.parts[ids[0]].polygon.area == pytest.approx(20)
    assert target.parameters["t"] == "10" and target.parameters["b"] == "2*t"
    again = paste_parts(target, copy_parts(source, resolve(source), ["a"]))
    assert resolve(target).parts[again[0]].polygon.area == pytest.approx(20)


@pytest.mark.parametrize("action", ["language", "beamer"])
def test_unfinished_entry_never_becomes_the_section(session, window, tmp_path, monkeypatch, action):
    plain(window, rect())
    release = hold(window.canvas, (-3, 1), (2, 1))
    QTest.keyClick(window.canvas, KEY.Key_7)
    release()
    assert session.is_previewing
    if action == "language":
        window.set_look("language", "en")
        window.set_look("language", "cs")
    else:
        out = tmp_path / "x.json"
        monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(out), ""))
        window.export_beamer()
        assert "7" not in {str(round(v)) for v in _numbers(json.loads(out.read_text(encoding="utf-8")))}
    assert not session.is_previewing and session.properties.cy == pytest.approx(0)
    assert session.properties.perimeter == pytest.approx(60)


def _numbers(data):
    if isinstance(data, dict):
        data = list(data.values())
    if isinstance(data, list):
        return [n for x in data for n in _numbers(x)]
    return [data] if isinstance(data, int | float) else []


def test_beamer_export_never_replaces_the_section_file(session, window, tmp_path, monkeypatch):
    path = tmp_path / "old.sect"
    plain(window, rect())
    assert window._save_to(path)
    before = path.read_bytes()
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(path), ""))
    window.export_beamer()
    assert path.read_bytes() == before and (tmp_path / "old.sect.json").exists()
    odd = tmp_path / "odd.json"
    assert window._save_to(odd)
    before = odd.read_bytes()
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(odd), ""))
    window.export_beamer()
    assert odd.read_bytes() == before


def test_added_suffix_asks_before_overwriting(session, window, tmp_path, monkeypatch):
    plain(window, rect())
    path = tmp_path / "x.sect"
    path.write_text("jiný soubor", encoding="utf-8")
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(tmp_path / "x"), ""))
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.No)
    assert not window.save_as() and path.read_text(encoding="utf-8") == "jiný soubor"
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Yes)
    assert window.save_as() and load_sect(path).parts


@pytest.mark.parametrize("steps", [1, 5, 20])
def test_node_drag_does_not_depend_on_the_number_of_moves(session, window, steps):
    plain(window, rect())
    session.select(["a"])
    window.parts.card.convert()
    session.change("x", lambda d: setattr(d.parts["a"], "placement", Placement(ref="centroid")))
    window.act_nodes.trigger()
    window.canvas.scale, window.canvas.offset = 20.0, QPointF(0, 0)
    drag_mouse(window.canvas, (10, 5), (14, 5), steps=steps)
    assert session.properties.A == pytest.approx(220)
    corners = {tuple(round(v, 6) for v in p) for n, p in session.resolved.parts["a"].points.items()
               if n.startswith("n") and "." not in n}
    assert corners == {(-10, -5), (10, -5), (14, 5), (-10, 5)}


def test_invalid_node_position_is_given_up(session, window):
    plain(window, outline_part("o", "0 0\n20 0\n20 20\n0 20"))
    session.select(["o"])
    window.act_nodes.trigger()
    before = session.document
    hold(window.canvas, (20, 20), (24, 20), (10, -2))()
    assert session.document == before and not session.is_previewing and window.statusBar().currentMessage()


def test_enter_accepts_the_visible_place(session, window):
    plain(window, rect())
    window.insert_shape("circle")
    for y in (5, 0):
        QTest.mouseMove(window.canvas, at_screen(window.canvas, (y, 9)))
    shown = session.document.parts["p1"].placement
    assert shown.d2 != "0"
    QTest.keyClick(window.canvas, KEY.Key_Return)
    assert session.document.parts["p1"].placement == shown and not session.is_previewing


def test_part_being_inserted_is_not_in_the_list(session, window):
    plain(window, rect())
    window.insert_shape("circle")
    for y in (5, 0):
        QTest.mouseMove(window.canvas, at_screen(window.canvas, (y, 9)))
    assert "p1" in session.document.parts and list(window.parts.tree.items) == ["a"]
    window.canvas.setFocus()
    window.select_all()
    assert session.selection == ["a"]
    window.insert_shape("circle")
    click(window.canvas, (3, 9))
    assert len(window.parts.tree.items) == 2


def test_undo_forgets_the_hovered_and_chosen_node(session, window):
    plain(window, rect())
    session.select(["a"])
    window.parts.card.convert()
    QTest.mouseMove(window.canvas, at_screen(window.canvas, (-10, 5)))
    assert window.canvas.tool._hover
    session.undo()
    assert not window.canvas.grab().isNull()

    window.parts.card.convert()
    window.act_nodes.trigger()
    QTest.mouseDClick(window.canvas, LEFT, NONE, at_screen(window.canvas, (4, 5)))
    assert len(session.document.parts["a"].outline.loops[0]) == 5
    session.undo()
    assert window.canvas.tool.chosen is None
    QTest.keyClick(window.canvas, KEY.Key_A)
    QTest.keyClick(window.canvas, KEY.Key_Delete)


def test_picking_belongs_to_the_part_it_started_from(session, window):
    plain(window, rect("a"), rect("b", at(0, 30)), rect("d", at(0, -30)))
    session.select(["a"])
    card = window.parts.card
    card.pick_requested.emit("a", False, card._set_target)
    session.select(["b"])
    assert window.canvas.tool is window.canvas._home
    click(window.canvas, (0, -25))
    assert all(p.placement.kind == "origin" for p in session.document.parts.values())


def test_rejected_field_stops_saving(session, window, tmp_path):
    plain(window, rect())
    path = tmp_path / "a.sect"
    assert window._save_to(path)
    session.select(["a"])
    field = window.parts.card.dims["b"].edit
    write(field, "q", enter=False)
    assert not window.save()
    assert field.text() == "q" and field.property("invalid") and window.statusBar().currentMessage()
    write(field, "25", enter=False)
    assert window.save() and load_sect(path).parts["a"].dims["b"] == "25"


def test_pending_outline_text_is_saved(session, window, tmp_path):
    plain(window, outline_part("o", "0 0\n20 0\n20 20\n0 20"))
    session.select(["o"])
    text = window.parts.card.text
    text.setPlainText("0 0\n30 0\n30 20\n0 20")
    assert window._save_to(tmp_path / "a.sect") and session.properties.A == pytest.approx(600)
    text = window.parts.card.text
    text.setPlainText("0 0\n30")
    assert not window._save_to(tmp_path / "a.sect") and text.toPlainText() == "0 0\n30"
    QTest.keyClick(text, KEY.Key_Escape)
    assert window._save_to(tmp_path / "a.sect") and session.properties.A == pytest.approx(600)


def test_pending_rename_is_saved(session, window, tmp_path):
    plain(window, rect())
    tree = window.parts.tree
    tree.editItem(tree.items["a"], 0)
    editor = tree.viewport().findChild(QLineEdit)
    editor.setText("newname")
    assert window._save_to(tmp_path / "a.sect")
    assert load_sect(tmp_path / "a.sect").parts["a"].name == "newname" and not session.history.is_dirty


def test_shortcut_action_commits_the_field_it_leaves(session, window):
    plain(window, rect(), rect("b", at(0, 30)))
    session.select(["a"])
    write(window.parts.card.dims["b"].edit, "25", enter=False)
    window.act_duplicate.trigger()
    assert [p.dims["b"] for p in session.document.parts.values()] == ["25", "20", "25"]
    write(window.parts.card.dims["b"].edit, "33", enter=False)
    session.select(["b"])
    assert session.document.parts["b"].dims["b"] == "20"


@pytest.mark.parametrize("how", ["act_cut", "act_delete"])
def test_cut_and_delete_take_the_whole_operation(session, window, how):
    plain(window, rect(), part("c", "circle", d=5), rect("z", at(0, 30)))
    session.select(["a", "c"])
    window.combine("difference")
    window.canvas.setFocus()
    getattr(window, how).trigger()
    assert list(session.document.parts) == ["z"] and not session.document.operations
    if how == "act_cut":
        window.paste()
        assert len(session.document.parts) == 3 and len(session.document.operations) == 1


def test_cut_refuses_what_it_cannot_copy(session, window):
    plain(window, rect(), rect("bad", b="q"))
    session.select(["a", "bad"])
    window.canvas.setFocus()
    before = session.document
    window.act_cut.trigger()
    assert session.document == before and "bad" in window.statusBar().currentMessage()


@pytest.mark.parametrize("bad", [
    Part("x", "X", "ellipse"), Part("x", "X", "outline"),
    Part("x", "X", "rect", {"b": "2", "h": "5"}, Placement(kind="point", target=GeomRef("missing", "centroid")))])
def test_damaged_parts_stay_editable(session, window, bad):
    session.reset(Document(parts={"x": bad, "a": rect()}))
    session.select(["x"])
    assert "x" in window.parts.tree.items and window.parts.card.part_id == "x"
    assert not window.act_nodes.isEnabled() and not window.act_hole.isEnabled()
    window.parts.card.convert()
    window.act_turn.trigger()
    window.canvas._home.nudge(1, 0)
    window.act_delete.trigger()
    assert list(session.document.parts) == ["a"] and session.properties


@pytest.mark.parametrize("host", ["", "a"])
def test_broken_anchor_can_be_replaced(session, window, host):
    lost = part("x", "rect", Placement(kind="point", target=GeomRef("missing", "centroid")), b=2, h=5)
    session.reset(Document(parts={"a": rect(), "x": lost}))
    session.select(["x"])
    box = window.parts.card.host
    box.setCurrentIndex(box.findData(host))
    box.activated.emit(box.currentIndex())
    assert session.resolved.errors == {} and session.properties
    assert session.document.parts["x"].placement.kind == ("point" if host else "origin")


def test_redo_of_typing_comes_first(session, window):
    plain(window, rect())
    session.select(["a"])
    field = window.parts.card.dims["b"].edit
    write(field, "22")
    session.undo()
    write(field, "33", enter=False)
    for _ in range(5):
        if field.text() != "20":
            QTest.keyClick(field, KEY.Key_Z, CTRL)
    assert field.text() == "20" and session.history.can_redo
    QTest.keyClick(field, KEY.Key_Y, CTRL)
    assert session.document.parts["a"].dims["b"] == "20" and field.text() != "22"


@pytest.mark.parametrize("language", ["cs", "en"])
def test_card_fits_its_panel(session, window, language):
    window.set_look("language", language)
    for kind in ("ext_i", "bent_hat"):
        session.reset(doc(rect("h"), Part("a", "a", kind, _defaults(kind), on_edge("h", "top", "centroid"))))
        session.select(["a"])
        plain_width = window.parts.card.minimumSizeHint().width()
        window.parts.card.add_point()
        assert window.parts.card.minimumSizeHint().width() <= plain_width + 30      # rozdíl jen o křížek
    window.set_look("language", "cs")


def _defaults(kind):
    from sectioner.model.shapes import SHAPES
    return {d.key: f"{d.default:g}" for d in SHAPES[kind].dims if d.default is not None}


def test_paste_of_nothing_and_of_broken_text(session, window):
    plain(window, rect())
    QApplication.clipboard().clear()
    window.canvas.setFocus()
    window.paste()
    broken = doc(rect())
    broken.operations["o"] = Operation("o", "o", "union", "a", ["missing"])
    from sectioner.io.sect import dumps
    QApplication.clipboard().setText(dumps(broken, resolve(broken)))
    before = session.document
    window.paste()
    assert session.document == before and window.statusBar().currentMessage()


@pytest.mark.skipif(sys.platform != "win32", reason="spouštěč je pro Windows")
def test_launcher_keeps_the_working_folder(tmp_path):
    text = (Path(__file__).parent.parent / "SECTIONER.bat").read_text(encoding="utf-8")
    probe = tmp_path / "program" / "probe.bat"
    probe.parent.mkdir()
    probe.write_text("\n".join(
        line.replace("start ", "echo CD=%CD% ", 1) if line.startswith("start ") else line
        for line in text.splitlines() if "find_spec" not in line and "errorlevel" not in line), encoding="utf-8")
    where = tmp_path / "kde"
    where.mkdir()
    out = subprocess.run(["cmd", "/c", str(probe), "x.sect"], cwd=where, capture_output=True, text=True,
                         timeout=20).stdout
    assert f"CD={where}" in out and str(probe.parent / "main.py") in out and "x.sect" in out
