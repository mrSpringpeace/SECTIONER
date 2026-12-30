"""Výsledek operace jako jeden objekt, volný pohyb, zdvojení a nabídka – v okně."""
import pytest
from builders import at, at_screen, click, doc, drag_mouse, on_edge, outline_part, part
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from sectioner.gui.main_window import MainWindow
from sectioner.gui.outline_editor import NodeTool
from sectioner.model.document import Operation

KEY, LEFT, RIGHT = Qt.Key, Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton
NONE = Qt.KeyboardModifier.NoModifier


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


def load(window, *parts, ops=(("o1", "a", "b"),), **parameters):
    d = doc(*parts, **parameters)
    for oid, *items in ops:
        d.operations[oid] = Operation(oid, oid, "union", items[0], items[1:])
    window.session.reset(d)
    window.canvas.scale, window.canvas.offset = 6.0, QPointF(0, 0)
    window.act_grid.setChecked(False)
    return window.session


def bracket(window, place=None, **parameters):
    """Sjednocené a + b a samostatný díl c."""
    return load(window, part("a", "rect", b=40, h=6), part("b", "rect", place or at(10, 13), b=6, h=20),
                part("c", "rect", at(-40, 30), b=20, h=6), **parameters)


def centres(session):
    return {i: p.points["centroid"] for i, p in session.resolved.parts.items()}


def assert_shift(session, before, ids, dy, dz, tol=1e-6):
    after = centres(session)
    for i, (y, z) in before.items():
        expected = (y + dy, z + dz) if i in ids else (y, z)
        assert after[i] == pytest.approx(expected, abs=tol), i


def write(field, text):
    field.edit.setFocus()
    field.edit.selectAll()
    QTest.keyClicks(field.edit, text)
    QTest.keyClick(field.edit, KEY.Key_Return)


def double(canvas, p):
    click(canvas, p)
    QTest.mouseDClick(canvas, LEFT, NONE, at_screen(canvas, p))
    QTest.mouseRelease(canvas, LEFT, NONE, at_screen(canvas, p))


def test_click_takes_the_whole_and_double_click_enters_it(window):
    session, canvas = bracket(window), window.canvas
    click(canvas, (-10, 0))
    assert session.selection == ["o1"] and window.hint.text().startswith("Tažení posune celek")
    double(canvas, (-10, 0))
    assert session.selection == ["a"]
    click(canvas, (10, 18))
    assert session.selection == ["b"]
    click(canvas, (-40, 30))
    assert session.selection == ["c"]
    click(canvas, (10, 18))
    assert session.selection == ["o1"]
    QTest.mouseClick(canvas, LEFT, Qt.KeyboardModifier.ControlModifier, at_screen(canvas, (-40, 30)))
    assert session.selection == ["o1", "c"]
    QTest.mouseClick(canvas, LEFT, Qt.KeyboardModifier.ControlModifier, at_screen(canvas, (-10, 0)))
    assert session.selection == ["c"]


def test_second_double_click_edits_an_outline_inside(window):
    load(window, outline_part("a", "0 0\n20 0\n20 10\n0 10"), part("b", "rect", at(20, 5), b=6, h=6))
    double(window.canvas, (5, 5))
    assert window.session.selection == ["a"] and not isinstance(window.canvas.tool, NodeTool)
    double(window.canvas, (5, 5))
    assert isinstance(window.canvas.tool, NodeTool)


@pytest.mark.parametrize("grab", [(-10, 0), (10, 18)])
@pytest.mark.parametrize("place", [at(10, 13), on_edge("a", "top", "bottom.mid", 10)])
def test_dragging_moves_the_whole_once(window, grab, place):
    session = bracket(window, place)
    before = centres(session)
    drag_mouse(window.canvas, grab, (grab[0] + 15, grab[1] - 25))
    assert session.selection == ["o1"]
    dy, dz = (centres(session)["a"][k] - before["a"][k] for k in (0, 1))
    assert (dy, dz) == pytest.approx((15, -25), abs=0.5)
    assert_shift(session, before, "ab", dy, dz)
    session.undo()
    assert_shift(session, before, "", 0, 0)
    assert not session.history.can_undo


def snap_to_c(window):
    """Přitáhne celek vrškem dílu b pod díl c."""
    drag_mouse(window.canvas, (10, 18), (-40, 18 + 3.7), steps=6)


def test_whole_is_anchored_only_by_a_part_that_carries_it(window):
    session = bracket(window)
    before = centres(session)
    snap_to_c(window)
    assert session.resolved.parts["b"].points["top.mid"] == pytest.approx((-40, 27))
    assert_shift(session, before, "ab", -50, 4)
    assert {session.document.parts[i].placement.kind for i in "ab"} == {"origin"}
    session = bracket(window, on_edge("a", "top", "bottom.mid", 10))
    before = centres(session)
    drag_mouse(window.canvas, (-10, 0), (-30, 36.3), steps=6)
    a = session.document.parts["a"].placement
    assert a.kind == "edge" and a.target.part == "c"
    b = centres(session)["b"][1] - centres(session)["a"][1]
    assert b == pytest.approx(13) and session.resolved.parts["a"].points["bottom.mid"][1] == pytest.approx(33)


def test_arrows_turning_and_mirroring_keep_the_shape(window):
    session = bracket(window)
    session.select(["o1"])
    before, area = centres(session), session.properties.A
    window.canvas.setFocus()
    step = window.canvas.grid_step
    QTest.keyClick(window.canvas, KEY.Key_Right)
    assert_shift(session, before, "ab", step, 0)
    session.undo()
    for _ in range(4):
        QTest.keyClick(window.canvas, KEY.Key_R)
        assert session.properties.A == pytest.approx(area)
    assert_shift(session, before, "", 0, 0, tol=1e-4)
    QTest.keyClick(window.canvas, KEY.Key_M)
    assert session.properties.A == pytest.approx(area)
    after = centres(session)
    assert after["b"][0] - after["a"][0] == pytest.approx(-10) and after["b"][1] == pytest.approx(13)
    assert after["c"] == before["c"]


def test_turning_an_anchored_whole_keeps_the_contact(window):
    session = load(window, part("c", "rect", b=60, h=4),
                   part("a", "rect", on_edge("c", "top", "bottom.mid"), b=20, h=6),
                   part("b", "rect", on_edge("a", "top", "bottom.mid"), b=6, h=10))
    session.select(["o1"])
    window.canvas.tool.turn_selected()
    assert session.resolved.parts["a"].points["bottom.mid"] == pytest.approx((0, 2))
    assert session.document.parts["a"].placement.kind == "edge"


def test_band_takes_the_whole_only_when_it_is_all_inside(window):
    session = bracket(window)
    drag_mouse(window.canvas, (30, 30), (-30, 8))
    assert session.selection == []
    drag_mouse(window.canvas, (30, 40), (-60, -10))
    assert session.selection == ["c", "o1"]


def test_nested_operations_move_together(window):
    session = load(window, part("a", "rect", b=40, h=6), part("b", "rect", at(10, 13), b=6, h=20),
                   part("d", "rect", at(-10, 13), b=6, h=20), ops=[("o1", "a", "b"), ("o2", "o1", "d")])
    before = centres(session)
    click(window.canvas, (-15, 0))
    assert session.selection == ["o2"]
    window.canvas.tool.nudge(3, 4)
    assert_shift(session, before, "abd", 3, 4)


def test_expression_refuses_the_move_and_names_the_part(window):
    session = bracket(window, at("5*t", 13), t=2)
    before = centres(session)
    for grab in ((-10, 0), (10, 18)):
        drag_mouse(window.canvas, grab, (grab[0] + 15, grab[1]))
        assert_shift(session, before, "", 0, 0)
        assert not session.is_previewing and "„b“" in window.statusBar().currentMessage()
        window.show_message("")
    window.canvas.tool.nudge(0, 5)
    assert_shift(session, before, "ab", 0, 5)
    assert session.document.parts["b"].placement.d1 == "5*t"


# ── panel ───────────────────────────────────────────────────────────────────

def test_position_fields(window):
    session, card = bracket(window, t=4), window.parts.operation
    assert not card.isVisible()
    session.select(["o1"])
    assert card.isVisible() and not window.parts.card.isVisible()
    p = session.resolved.assembly.geometry("o1").centroid
    assert float(card.y.edit.text()) == pytest.approx(p.x, abs=1e-6)
    before = centres(session)
    write(card.y, "2*t+1")
    write(card.z, "-3")
    c = session.resolved.assembly.geometry("o1").centroid
    assert (c.x, c.y) == pytest.approx((9, -3), abs=1e-5) and card.y.edit.text() == "9"
    after = centres(session)
    assert after["b"][0] - after["a"][0] == pytest.approx(before["b"][0] - before["a"][0])
    assert after["c"] == before["c"]
    card._set_ref("a/corner_bl")
    write(card.y, "0")
    write(card.z, "1,5")
    assert session.resolved.parts["a"].points["corner_bl"] == pytest.approx((0, 1.5))
    write(card.angle, "90")
    assert session.resolved.parts["a"].points["corner_bl"] == pytest.approx((0, 1.5))
    assert session.document.parts["b"].placement.angle == "90" and card.angle.edit.text() == "90"
    session.select(["c"])
    assert not card.isVisible() and window.parts.card.isVisible()


def test_wrong_text_is_marked_and_does_not_leak_to_another_operation(window):
    session = load(window, *(part(i, "rect", at(20 * k, 0), b=10, h=6) for k, i in enumerate("abcd")),
                   ops=[("o1", "a", "b"), ("o2", "c", "d")])
    session.select(["o1"])
    card, before = window.parts.operation, session.document
    write(card.y, "2*")
    assert session.document is before and card.y.edit.property("invalid") and not window.finish_editing()
    session.select(["o2"])
    assert float(card.y.edit.text()) == pytest.approx(50, abs=1e-5) and window.finish_editing()
    assert session.document is before


def test_reference_point_is_picked_on_the_canvas(window):
    session = bracket(window)
    session.select(["o1"])
    card = window.parts.operation
    card.pick_requested.emit("o1", True, lambda ref, _e: card._set_ref(f"{ref.part}/{ref.name}"))
    click(window.canvas, (13, 23))
    assert card.ref.currentData() == "b/corner_tr" and not window.canvas.grab().isNull()
    assert (card.y.edit.text(), card.z.edit.text()) == ("13", "23")


def test_broken_operation_can_be_shown(window):
    session = bracket(window)
    session.select(["o1"])
    d = session.history.copy()
    d.operations["o1"].kind = "intersection"
    d.parts["b"].placement = at(100, 100)
    session.reset(d)
    session.select(["o1"])
    assert "o1" in session.resolved.errors and not window.parts.operation.y.isEnabled()
    click(window.canvas, (-10, 0))
    session.select([])
    click(window.canvas, (-10, 0))
    assert session.selection == ["a"]


def test_panels_survive_a_change_of_look(window):
    session = bracket(window)
    session.select(["o1"])
    window.set_look("theme", "dark")
    QTest.qWait(1)
    window.canvas.tool.nudge(1, 0)
    session.select(["c"])
    assert window.parts.card.isVisible() and not window.parts.operation.isVisible()


# ── volný pohyb, zdvojení, nabídka ──────────────────────────────────────────

def test_free_part_moves_alone(window):
    session = load(window, part("a", "rect", b=40, h=6),
                   part("b", "rect", on_edge("a", "top", "bottom.mid"), b=30, h=4),
                   part("c", "rect", on_edge("b", "top", "bottom.mid"), b=20, h=4), ops=[])
    session.select(["b"])
    before = centres(session)
    window.parts.card.free.click()
    assert session.document.parts["b"].free and window.parts.card.free.isChecked() and window.act_free.isChecked()
    assert_shift(session, before, "", 0, 0)
    drag_mouse(window.canvas, (-12, 5), (-12.4, 5.9))
    now = centres(session)
    assert now["b"] != pytest.approx(before["b"]) and session.document.parts["b"].placement.kind == "origin"
    assert_shift(session, {i: before[i] for i in "ac"}, "", 0, 0)
    window.act_free.trigger()
    assert not session.document.parts["b"].free and not window.act_free.isChecked()
    session.undo()
    assert window.act_free.isChecked() and window.parts.card.free.isChecked()


def test_free_whole(window):
    session = bracket(window)
    session.select(["o1"])
    window.parts.operation.free.click()
    assert session.document.operations["o1"].free and window.act_free.isChecked()
    snap_to_c(window)
    assert session.resolved.parts["b"].points["top.mid"][1] != pytest.approx(27, abs=1e-6)
    session.select(["c"])
    assert not window.act_free.isChecked()
    session.select(["o1", "c"])
    window.act_free.trigger()
    assert session.document.operations["o1"].free and session.document.parts["c"].free


def test_duplicate_of_a_whole_is_a_whole(window):
    session = bracket(window)
    session.select(["o1"])
    before = centres(session)
    window.act_duplicate.trigger()
    new, = session.selection
    assert new in session.document.operations and new != "o1" and len(session.document.parts) == 5
    assert {i: centres(session)[i] for i in "abc"} == before
    window.canvas.tool.nudge(0, -30)
    assert {i: centres(session)[i] for i in "abc"} == before


def test_right_button_selects_and_offers_actions(window, monkeypatch):
    session, shown = bracket(window), []
    monkeypatch.setattr(window, "show_menu", lambda p: shown.append(window.context_menu().actions()))
    window.canvas.menu_requested.disconnect()
    window.canvas.menu_requested.connect(lambda p: window.show_menu(p))
    for spot, chosen in (((-10, 0), ["o1"]), ((-40, 30), ["c"]), ((60, -50), [])):
        QTest.mouseClick(window.canvas, RIGHT, NONE, at_screen(window.canvas, spot))
        assert session.selection == chosen
    assert all(a in shown[0] for a in (window.act_duplicate, window.act_free, window.act_split))
    assert window.act_split not in shown[1] and window.act_paste in shown[2]
    window.insert_shape("angle")
    QTest.mouseClick(window.canvas, RIGHT, NONE, at_screen(window.canvas, (0, 40)))
    assert len(shown) == 3 and window.canvas.tool is window.canvas._home
