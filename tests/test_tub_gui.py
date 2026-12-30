"""Čára s tloušťkou a řada v okně."""
import math

import pytest
from builders import at, at_screen, click, doc, drag_mouse, line_part, on_edge, part
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from sectioner.gui.main_window import MainWindow
from sectioner.gui.outline_editor import DrawTool, NodeTool
from sectioner.gui.results_panel import ResultsPanel
from sectioner.model.document import LINE, OUTLINE, Array, GeomRef

KEY = Qt.Key
SKIN = "-60 0\narc 60 0 r 60"


@pytest.fixture
def window(session):
    w = MainWindow(session)
    w.resize(1300, 900)
    w.show()
    QTest.qWait(1)
    w.act_grid.setChecked(False)
    yield w
    w.session.reset()
    w.close()
    w.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def load(window, *parts, scale=4.0, offset=(0, 0)):
    window.session.reset(doc(*parts))
    window.canvas.scale, window.canvas.offset = scale, QPointF(*offset)
    return window.session


def row(window, **array):
    """Půlkruhový potah s řadou žeber na vnitřní straně."""
    s = load(window, line_part("a", SKIN, 2, "right"),
             part("s", "rect", on_edge("a", "left", "bottom.mid", 20, 0, datum="a"), "Žebro 1", b=4, h=12),
             offset=(0, -120))
    found = Array(**array or {"count": "5", "end": "20"})
    window.session.change("", lambda d: setattr(d.parts["s"], "array", found))
    return s


def write(field, text):
    field.edit.setFocus()
    field.edit.selectAll()
    QTest.keyClicks(field.edit, text)
    QTest.keyClick(field.edit, KEY.Key_Return)


def middle(session, item):
    return session.resolved.bodies[item].points["centroid"]


# ── čára ────────────────────────────────────────────────────────────────────

def draw(window, *points, end="enter"):
    window.act_line.trigger()
    assert isinstance(window.canvas.tool, DrawTool)
    for p in points:
        click(window.canvas, p)
    if end == "enter":
        QTest.keyClick(window.canvas, KEY.Key_Return)
    else:
        click(window.canvas, points[0])


def test_enter_leaves_the_line_open_and_asks_for_thickness(window):
    load(window)
    draw(window, (0, 0), (40, 0), (40, 30))
    p = next(iter(window.session.document.parts.values()))
    assert (p.kind, p.outline.closed, p.name) == (LINE, False, "Čára 1")
    assert window.parts.card.dims["t"].edit.text() == "1"
    write(window.parts.card.dims["t"], "2")
    assert window.session.properties.A == pytest.approx(140)


def test_click_on_the_first_node_closes_the_line(window):
    load(window)
    draw(window, (0, 0), (40, 0), (40, 30), end="first")
    p = next(iter(window.session.document.parts.values()))
    assert p.outline.closed and window.parts.card.closed.isChecked()
    assert window.session.properties.A == pytest.approx(120, rel=0.01)      # ostré rohy jsou zkosené
    window.parts.card.closed.click()
    assert not window.session.document.parts[p.id].outline.closed
    assert window.session.properties.A == pytest.approx(70)


def test_two_nodes_make_a_line_but_one_does_not(window):
    load(window)
    draw(window, (0, 0))
    assert not window.session.document.parts and "dva uzly" in window.statusBar().currentMessage()
    window.canvas.set_tool()
    draw(window, (0, 0), (30, 0))
    assert window.session.properties.A == pytest.approx(30)


def test_line_card(window):
    s = load(window, line_part("a", "0 0\n50 0\n50 40", 2))
    s.select(["a"])
    card = window.parts.card
    card.side.setCurrentIndex(card.side.findData("left"))
    card.side.activated.emit(card.side.currentIndex())
    assert s.document.parts["a"].side == "left" and s.properties.y_right + s.properties.cy == pytest.approx(50)
    card.text.setPlainText("0 0\n50 0\n50 40\n0 40\n0 0")
    assert card.apply_text() and s.document.parts["a"].outline.closed
    assert not window.act_to_catalog.isEnabled() and not window.act_hole.isEnabled()
    card.convert_button.click()
    assert s.document.parts["a"].kind == OUTLINE and s.properties.A == pytest.approx(180 * 2 - 16)


def test_nodes_of_a_line(window):
    s = load(window, line_part("a", "0 0\n50 0\n50 40", 6))
    s.select(["a"])
    window.act_nodes.trigger()
    assert isinstance(window.canvas.tool, NodeTool)
    drag_mouse(window.canvas, (0, 0), (-20, 0))
    assert s.resolved.parts["a"].points["n1"] == pytest.approx((-20, 0))
    QTest.mouseDClick(window.canvas, Qt.MouseButton.LeftButton, pos=at_screen(window.canvas, (20, 2)))
    assert len(s.document.parts["a"].outline.loops[0]) == 4
    assert s.resolved.parts["a"].points[window.canvas.tool.chosen] == pytest.approx((20, 0), abs=0.3)


# ── řada ────────────────────────────────────────────────────────────────────

def test_array_is_started_from_the_card_and_edited(window):
    s = row(window)
    s.change("", lambda d: setattr(d.parts["s"], "array", None))
    s.select(["s"])
    before = middle(s, "s")
    window.act_array.trigger()
    assert len(s.resolved.copies) == 4 and middle(s, "s") == pytest.approx(before)
    box = window.parts.card.array
    write(box.fields["count"], "7")
    assert len(s.resolved.copies) == 6 and "7×" in window.parts.tree.items["s"].text(1)
    write(box.fields["count"], "-1")
    assert box.fields["count"].edit.is_rejected and len(s.resolved.copies) == 6


def test_click_on_a_piece_chooses_it_for_exceptions(window):
    s = row(window)
    click(window.canvas, middle(s, "s#3"))
    box = window.parts.card.array
    assert s.selection == ["s"] and s.piece == 3 and box.piece.currentData() == 3
    before = middle(s, "s#3")
    write(box.shift, "6")
    assert 4 < math.dist(before, middle(s, "s#3")) < 6
    write(box.shift, "0")
    assert middle(s, "s#3") == pytest.approx(before)
    window.act_omit.trigger()
    assert "s#3" not in s.resolved.copies and box.omit.isChecked() and not window.act_detach.isEnabled()
    box.omit.click()
    assert "s#3" in s.resolved.copies


def test_detached_piece_can_get_another_shape(window):
    s = row(window)
    click(window.canvas, middle(s, "s#4"))
    where = middle(s, "s#4")
    assert window.act_detach in window.context_menu().actions()
    window.act_detach.trigger()
    new = s.selection[0]
    assert new != "s" and middle(s, new) == pytest.approx(where) and "s#4" not in s.resolved.copies
    write(window.parts.card.dims["h"], "20")
    assert s.resolved.copies["s#3"].shape.moments.A == pytest.approx(48)
    s.select(["s"])
    window.act_explode.trigger()
    assert len(s.selection) == 4 and len(s.document.parts) == 6 and not s.resolved.copies


@pytest.mark.parametrize("item", ["s", "s#2"])
def test_dragged_piece_moves_the_array_along_the_skin(window, item):
    s = row(window, count="3", pitch="40")
    before = {i: middle(s, i) for i in ("s", "s#2", "s#3")}
    r, a = math.hypot(*before[item]), math.atan2(before[item][1], before[item][0])
    drag_mouse(window.canvas, before[item],
               (r * math.cos(a + 0.2), r * math.sin(a + 0.2)))
    p = s.document.parts["s"].placement
    assert p.target == GeomRef("a", "left") and p.datum == "a" and p.d2 == "0"
    assert float(p.d1) == pytest.approx(32, abs=1)
    assert middle(s, item) == pytest.approx((r * math.cos(a + 0.2), r * math.sin(a + 0.2)), abs=1)


def test_array_can_be_torn_off_only_by_a_clear_move(window):
    s = row(window, count="3", pitch="30")
    drag_mouse(window.canvas, middle(s, "s"), (0, 40))
    assert s.document.parts["s"].placement.d2 != "0" or s.document.parts["s"].placement.kind == "origin"


def test_part_is_anchored_to_a_piece_by_pointing(window):
    s = row(window)
    s.change("", lambda d: d.parts.__setitem__("t", part("t", "rect", at(0, 30), b=6, h=2)))
    s.select(["t"])
    from sectioner.gui.tools import PickTool
    card = window.parts.card
    window.canvas.set_tool(PickTool(window.canvas, "t", False, card._set_target))
    click(window.canvas, s.resolved.copies["s#3"].points["top.a"])
    p = s.document.parts["t"].placement
    assert p.target.part == "s" and p.target.instance == "3"
    assert card.host.currentText() == "Žebro 1 #3"
    card.target.setCurrentIndex(card.target.findData("e:top"))
    card.target.activated.emit(card.target.currentIndex())
    assert s.document.parts["t"].placement.target == GeomRef("s", "top", "3")


def test_band_needs_every_piece_and_select_all_names_parts(window):
    s = row(window)
    c = window.canvas
    y, z = middle(s, "s")
    drag_mouse(c, (y - 12, z + 12), (y + 14, z - 12))
    assert s.selection == []
    drag_mouse(c, (-80, 20), (80, -80))
    assert s.selection == ["a", "s"]
    s.select([])
    window.act_all.trigger()
    assert s.selection == ["a", "s"]


def test_warnings_of_a_row_are_one_line(window):
    s = row(window)
    s.change("", lambda d: setattr(d.parts["s"].placement, "d2", "0.05"))
    panel: ResultsPanel = window.results
    assert len(panel._warned) == 1 and "(5×)" in panel._warned[0][0]
    panel.accept_contact(panel._warned[0][1])
    assert panel._warned == []
    s.change("", lambda d: setattr(d.parts["s"], "array", Array("9", "50")))
    assert any("nevešlo" in text for text, *_ in panel._warned)


def test_turned_over_and_duplicated(window):
    s = row(window)
    s.select(["a", "s"])
    window.act_duplicate.trigger()
    assert len(s.document.parts) == 4 and len(s.resolved.copies) == 8
    s.select(["s"])
    window.act_duplicate.trigger()                    # bez potahu se kopírují jednotlivé kusy
    assert len(s.document.parts) == 9
    window.canvas.grab()
    window.set_look("language", "en")
    assert window.parts.card is not None
    window.set_look("language", "cs")


def test_array_box_is_in_sight_after_a_click_on_a_piece(window):
    s = row(window)
    click(window.canvas, middle(s, "s#3"))
    QTest.qWait(50)
    box, area = window.parts.card.array, window.parts._area.viewport()
    top = box.mapTo(area, box.rect().topLeft()).y()
    assert 0 <= top < area.height()
