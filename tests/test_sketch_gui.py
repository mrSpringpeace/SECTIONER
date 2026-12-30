"""Kóty a vazby při úpravě uzlů: výběr, kreslení, zápis hodnot a panel."""
import pytest
from builders import at_screen, click, doc, drag_mouse, outline_part
from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest

from sectioner.gui.canvas import Canvas
from sectioner.gui.sketch_box import SketchBox
from sectioner.model.nodes import find_rules

KEY, CTRL = Qt.Key, Qt.KeyboardModifier.ControlModifier
PLATE = "0 0\n50 0\n50 20\n0 20\n"


@pytest.fixture
def canvas(session):
    c = Canvas(session)
    c.resize(800, 600)
    c.show()
    c.offset, c.scale = QPointF(150, 400), 8.0
    session.change("", lambda d: d.parts.update(doc(outline_part("p1", PLATE)).parts))
    session.select(["p1"])
    c.edit_outline("p1")
    c.grab()
    yield c
    c.close()


def rules(session):
    return [(r.kind, r.a, r.b, r.value) for r in session.document.parts["p1"].outline.rules]


def center(canvas, rule):
    return canvas.tool._arrange().box(rule).center().toPoint()


def find(session):
    session.change("", lambda d: find_rules(d, session.resolved, "p1"))


def test_selection_of_nodes_and_edges(session, canvas):
    click(canvas, (0, 0))
    assert session.picked == ["n1"]
    QTest.mouseClick(canvas, Qt.MouseButton.LeftButton, CTRL, at_screen(canvas, (30, 0)))
    QTest.mouseClick(canvas, Qt.MouseButton.LeftButton, CTRL, at_screen(canvas, (50, 10)))
    assert session.picked == ["n1", "e1", "e2"]
    QTest.mouseClick(canvas, Qt.MouseButton.LeftButton, CTRL, at_screen(canvas, (0, 0)))
    assert session.picked == ["e1", "e2"]
    click(canvas, (25, 10))
    assert session.picked == []
    click(canvas, (25, 60))
    assert session.sketching is None


def test_dimension_by_key_and_typed_value(session, canvas):
    find(session)
    click(canvas, (30, 0))
    QTest.keyClick(canvas, KEY.Key_D)
    entry = canvas.tool._entry
    assert entry.text() == "50" and entry.selectedText() == "50"
    QTest.keyClicks(entry, "0")
    QTest.keyClick(entry, KEY.Key_Return)
    assert canvas.tool._entry is entry and entry.property("invalid")
    entry.selectAll()
    QTest.keyClicks(entry, "2*35")
    QTest.keyClick(entry, KEY.Key_Return)
    assert canvas.tool._entry is None and rules(session)[-1] == ("length", "n1", "n2", "2*35")
    assert session.properties.A == pytest.approx(1400)
    session.undo()
    assert session.properties.A == pytest.approx(1000)


def test_label_is_selected_edited_and_deleted(session, canvas):
    click(canvas, (30, 0))
    QTest.keyClick(canvas, KEY.Key_D)
    QTest.keyClick(canvas.tool._entry, KEY.Key_Escape)
    rule = session.rule
    assert rule and rules(session) == [("length", "n1", "n2", "50")]
    session.pick([])
    QTest.mouseClick(canvas, Qt.MouseButton.LeftButton, pos=center(canvas, rule))
    assert session.rule == rule and session.picked == []
    QTest.mouseDClick(canvas, Qt.MouseButton.LeftButton, pos=center(canvas, rule))
    QTest.keyClicks(canvas.tool._entry, "60")
    click(canvas, (25, 10))                       # klik jinam hodnotu zapíše
    assert canvas.tool._entry is None and rules(session)[0][3] == "60"
    QTest.mouseClick(canvas, Qt.MouseButton.LeftButton, pos=center(canvas, rule))
    QTest.keyClick(canvas, KEY.Key_Delete)
    assert rules(session) == [] and session.rule is None
    assert len(session.document.parts["p1"].outline.loops[0]) == 4


def test_dragging_keeps_the_rules(session, canvas):
    find(session)
    canvas.snapping = False
    drag_mouse(canvas, (50, 20), (62, 32))
    points = session.resolved.parts["p1"].points
    assert points["n3"] == pytest.approx((62, 32), abs=0.2)
    assert points["n2"] == pytest.approx((points["n3"][0], 0), abs=1e-5)
    assert points["n4"] == pytest.approx((0, points["n3"][1]), abs=1e-5)


def test_marks_never_cover_each_other(session, canvas):
    find(session)
    for refs in (["e1"], ["e2"]):
        session.pick(refs)
        QTest.keyClick(canvas, KEY.Key_D)
        QTest.keyClick(canvas.tool._entry, KEY.Key_Escape)
    boxes = [label.box for label in canvas.tool._arrange().labels]
    assert len(boxes) == 6
    assert not any(a.intersects(b) for i, a in enumerate(boxes) for b in boxes[:i])
    assert not canvas.grab().isNull()


def test_moving_to_another_part_starts_over(session, canvas):
    session.change("", lambda d: d.parts.update(doc(outline_part("p2", "0 30\n50 30\n50 50\n")).parts))
    session.pick(["n1"])
    session.select(["p2"])
    canvas.edit_outline("p2")
    assert session.sketching == "p2" and session.picked == []
    canvas.set_tool()
    assert session.sketching is None


# ── panel ───────────────────────────────────────────────────────────────────

@pytest.fixture
def box(session, canvas):
    b = SketchBox(session, "p1")
    session.changed.connect(b.fill)
    yield b
    session.changed.disconnect(b.fill)
    b.close()


def enabled(box):
    return {k for k, b in box.buttons.items() if b.isEnabled()}


def test_buttons_follow_the_selection(session, box):
    assert enabled(box) == set()
    session.pick(["e1"])
    assert enabled(box) == {"dimension", "dy", "dz", "horizontal", "vertical"}
    session.pick(["e1", "e3"])
    assert enabled(box) == {"dimension", "parallel", "perpendicular", "equal"}
    session.pick(["e1", "n3"])
    assert enabled(box) == {"dimension", "on"}
    session.pick(["n3"])
    assert enabled(box) == {"fix"}
    session.pick(["n1", "n2", "n3"])
    assert enabled(box) == set()


def test_list_values_and_freedom(session, box):
    box.find.click()
    assert box.relations.count() == 4 and "2" in box.state.text()
    session.pick(["e1"])
    box.buttons["dimension"].click()
    session.pick(["e2"])
    box.buttons["dimension"].click()
    assert "plně určený" in box.state.text() and len(box.fields) == 2
    first = next(iter(box.fields.values())).edit
    first.setText("80")
    first.submit()
    assert session.properties.A == pytest.approx(1600)
    first.setText("-1")
    first.submit()
    assert first.is_rejected and session.properties.A == pytest.approx(1600)
    box.relations.setCurrentRow(1)
    assert session.rule == rules_ids(session)[1]
    box.remove.click()
    assert box.relations.count() == 3


def rules_ids(session):
    return [r.id for r in session.document.parts["p1"].outline.rules]


def test_box_is_quiet_outside_of_editing(session, canvas, box):
    canvas.set_tool()
    assert enabled(box) == set() and box.find.isEnabled() and "dvojklik" in box.state.text()


def test_conflicting_file_can_be_repaired(session, canvas, box):
    from sectioner.io.sect import dumps, loads
    find(session)
    session.pick(["e1"])
    box.buttons["dimension"].click()
    text = dumps(session.document, session.resolved)
    extra = '{"id": "x9", "kind": "length", "a": "n3", "b": "n4", "value": "10"}'
    head, sep, tail = text.partition('"rules": [')
    broken = loads(head + sep + extra + "," + tail)
    canvas.set_tool()
    session.reset(broken)
    assert "p1" in session.resolved.errors
    box.fill()
    assert "x9" in box.fields and enabled(box) == set()
    box.fields["x9"].edit.setText("50")
    box.fields["x9"].edit.submit()
    assert session.resolved.errors == {}
    box.delete("x9")
    assert "x9" not in box.fields and session.resolved.errors == {}
