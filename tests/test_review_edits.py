# ruff: noqa: F811
"""Rozepsané hodnoty a poškozené průřezy: nálezy druhé kontroly oken."""
import json

import pytest
from builders import at_screen, click, doc, drag_mouse, on_point, outline_part, part
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox
from test_review_gui import CTRL, KEY, plain, rect, window, write  # noqa: F401

from sectioner.gui.fields import CommitField
from sectioner.io.clip import copy_parts, paste_parts
from sectioner.io.sect import load_sect
from sectioner.model.document import CustomPoint, Operation, Placement
from sectioner.model.resolve import resolve

SQUARE = "0 0\n20 0\n20 20\n0 20"


def dim(window, key):
    return window.parts.card.dims[key].edit


def test_saving_one_field_leaves_the_others_alone(session, window, tmp_path):
    plain(window, rect(), t=" 2 ")
    session.select(["a"])
    write(dim(window, "b"), "25", enter=False)
    assert window._save_to(tmp_path / "a.sect")
    saved = load_sect(tmp_path / "a.sect")
    assert saved.parts["a"].dims["b"] == "25" and session.document.parameters["t"] == " 2 "


def test_two_unfinished_fields_are_both_saved(session, window, tmp_path):
    plain(window, rect())
    session.select(["a"])
    dim(window, "b").setText("25")
    dim(window, "h").setText("15")
    assert window._save_to(tmp_path / "a.sect")
    assert load_sect(tmp_path / "a.sect").parts["a"].dims == {"b": "25", "h": "15"}


def test_parameter_rename_keeps_outline_edits(session, window, tmp_path):
    plain(window, outline_part("o", "0 0\n20 0\n20 20\n0 20"), t=20)
    session.change("x", lambda d: setattr(d.parts["o"].outline.loops[0][1], "y", "t"))
    session.select(["o"])
    text = window.parts.card.text
    text.setPlainText(text.toPlainText().replace("20 20", "20 30").replace("0 20", "0 30"))
    window.parts.parameters.names["t"].setText("x")
    assert window._save_to(tmp_path / "a.sect")
    assert session.document.parts["o"].outline.loops[0][1].y == "x" and session.properties.A == pytest.approx(600)


@pytest.mark.parametrize("action", ["act_cut", "act_copy", "act_duplicate"])
def test_unfinished_outline_goes_along(session, window, action):
    plain(window, outline_part("o", SQUARE))
    session.select(["o"])
    window.parts.card.text.setPlainText(SQUARE.replace("20 0\n20", "30 0\n30"))
    window.canvas.setFocus()
    getattr(window, action).trigger()
    if action != "act_duplicate":
        window.paste()
    new = session.document.parts[session.selection[0]]
    assert session.resolved.parts[new.id].polygon.area == pytest.approx(600)
    if action == "act_cut":
        session.undo()
        session.undo()
        assert session.properties.A == pytest.approx(600)


def test_leaving_the_outline_text_applies_it(session, window):
    plain(window, outline_part("o", SQUARE))
    session.select(["o"])
    text = window.parts.card.text
    QTest.qWait(1)
    text.setFocus()
    text.setPlainText(SQUARE.replace("20 0\n20", "30 0\n30"))
    window.canvas.setFocus()
    assert session.properties.A == pytest.approx(600)


def test_rejected_value_survives_other_changes(session, window, tmp_path):
    plain(window, rect())
    session.select(["a"])
    field = dim(window, "b")
    write(field, "q")
    write(dim(window, "h"), "15", enter=False)
    assert not window._save_to(tmp_path / "a.sect")
    assert field.text() == "q" and field.property("invalid") and session.document.parts["a"].dims["h"] == "15"
    session.change("x", lambda d: d.parameters.__setitem__("q", "40"))
    assert window._save_to(tmp_path / "a.sect") and session.document.parts["a"].dims["b"] == "q"


def test_rejected_value_survives_the_end_of_insertion(session, window, tmp_path):
    plain(window, rect())
    session.select(["a"])
    window.insert_shape("circle")
    for y in (5, 0):
        QTest.mouseMove(window.canvas, at_screen(window.canvas, (y, 9)))
    dim(window, "b").setText("q")
    assert not window._save_to(tmp_path / "a.sect") and dim(window, "b").text() == "q"


@pytest.mark.parametrize("action", ["beamer", "act_duplicate", "act_copy", "act_cut", "act_to_catalog"])
def test_nothing_is_taken_from_a_part_with_a_rejected_value(
        session, window, tmp_path, monkeypatch, action):
    plain(window, rect())
    session.select(["a"])
    write(dim(window, "b"), "q")
    out = tmp_path / "x.json"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(out), ""))
    monkeypatch.setattr("sectioner.gui.main_window.QInputDialog.getText", lambda *a, **k: pytest.fail("ptá se"))
    window.canvas.setFocus()
    before = session.document
    window.export_beamer() if action == "beamer" else getattr(window, action).trigger()
    assert session.document == before and not out.exists() and dim(window, "b").text() == "q"
    assert window.statusBar().currentMessage()


def test_hole_ends_when_its_host_turns_back(session, window):
    plain(window, rect())
    session.select(["a"])
    window.parts.card.convert()
    window.act_hole.trigger()
    window.act_undo.trigger()
    assert window.canvas.tool is window.canvas._home
    for p in ((0, 0), (2, 0), (2, 2)):
        click(window.canvas, p)
    assert session.document.parts["a"].outline is None


@pytest.mark.parametrize("bad", ["outline", "field"])
def test_unfinished_nonsense_is_not_thrown_away_silently(session, window, monkeypatch, bad):
    plain(window, rect() if bad == "field" else outline_part("a", SQUARE))
    session.select(["a"])
    if bad == "field":
        write(dim(window, "b"), "q")
    else:
        window.parts.card.text.setPlainText("0 0\n30")
    asked = []
    monkeypatch.setattr(QMessageBox, "exec", lambda self: asked.append(self) or 0)
    monkeypatch.setattr(QMessageBox, "clickedButton", lambda self: None)
    window.new()
    assert asked and list(session.document.parts) == ["a"]


def test_redo_leaves_typing_alone(session, window):
    plain(window, rect())
    session.select(["a"])
    field = dim(window, "b")
    write(field, "22")
    session.undo()
    write(field, "33", enter=False)
    QTest.keyClick(field, KEY.Key_Y, CTRL)
    assert field.text() == "33" and session.history.can_redo
    window.act_redo.trigger()
    assert session.document.parts["a"].dims["b"] == "22" and not session.history.can_redo


def test_custom_axis_never_blocks_saving(session, window, tmp_path):
    plain(window, rect())
    axis = window.results.axis_fields["y"]
    write(axis, "q")
    assert axis.property("invalid") and window._save_to(tmp_path / "a.sect")
    session.change("x", lambda d: d.parameters.__setitem__("q", "10"))
    write(axis, "q")
    assert not axis.property("invalid") and window.results.value("own_Iz") == "26666.7"


@pytest.mark.parametrize("steps", [1, 20])
def test_dragged_node_does_not_snap_to_what_it_carries(session, window, steps):
    plain(window, outline_part("o", SQUARE), rect("r", on_point("o", "n3", "bottom.a"), 2, 2))
    session.select(["o"])
    window.act_nodes.trigger()
    window.canvas.snap_enabled = True
    window.canvas.scale, window.canvas.offset = 10.0, QPointF(-100, 100)
    drag_mouse(window.canvas, (20, 20), (25.5, 20), steps=steps)
    assert session.resolved.parts["o"].points["n3"] == pytest.approx((25.5, 20))


@pytest.mark.parametrize("target, tools", [("a", ["missing"]), ("missing", ["a"]), ("a", ["o"]), ("o", ["a"])])
def test_damaged_operation_can_be_deleted(session, window, target, tools):
    broken = doc(rect(), rect("b", Placement(d1="40")))
    broken.operations["o"] = Operation("o", "o", "union", target, tools)
    session.reset(broken)
    session.select(["a", "b"])
    window._operands()
    session.select(["o"])
    window.act_delete.trigger()
    assert list(session.document.parts) == ["b"] and not session.document.operations


def test_custom_point_of_a_damaged_part_can_be_deleted(session, window):
    session.reset(doc(part("a", "rect", Placement(ref="u"), points=[CustomPoint("u")], b="q", h=10),
                      rect("c", on_point("a", "u", "centroid"))))
    session.select(["a"])
    window.parts.card.delete_point("u")
    assert session.document.parts["a"].points == [] and session.document.parts["a"].placement.ref == "centroid"
    assert session.document.parts["c"].placement.kind == "origin" and "c" not in session.resolved.errors


@pytest.mark.parametrize("rising", [True, False])
def test_deep_parameter_chain_can_be_pasted(rising):
    order = range(1050) if rising else reversed(range(1050))
    source = doc(rect(b="v0"), **{**{f"v{i}": f"v{i + 1}" for i in order}, "v1050": "2"})
    target = doc()
    pid, = paste_parts(target, copy_parts(source, resolve(source), ["a"]))
    assert resolve(target).parts[pid].polygon.area == pytest.approx(20)


def test_field_reverts_with_escape(app):
    said = []
    field = CommitField(lambda text: said.append(text) or "ne")
    field.show_text("5")
    write(field, "6")
    field.show_text("5")
    assert field.text() == "6" and field.is_rejected
    QTest.keyClick(field, KEY.Key_Escape)
    assert field.text() == "5" and not field.is_rejected and not field.property("invalid")
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    assert json.dumps(said) and Qt


def test_operations_containing_each_other_do_not_crash(session, window):
    broken = doc(rect(), rect("b", Placement(d1="40")))
    broken.operations["o"] = Operation("o", "o", "union", "a", ["u"])
    broken.operations["u"] = Operation("u", "u", "union", "b", ["o"])
    session.reset(broken)
    session.select(["o"])
    window._operands()
    assert set(window.parts.tree.items) == {"a", "b", "o", "u"} and not window.grab().isNull()
    window.act_delete.trigger()
    assert not session.document.parts and not session.document.operations
