import math

import pytest
from builders import at_screen, click, doc, drag_mouse, outline_part, part
from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest

from sectioner.gui.canvas import Canvas
from sectioner.gui.outline_editor import NodeTool

KEY = Qt.Key


@pytest.fixture
def canvas(session):
    c = Canvas(session)
    c.resize(800, 600)
    c.fixed_grid = 5.0
    c.show()
    c.offset = QPointF(-200, 100)
    yield c
    c.close()


def test_rectangle_from_clicks(session, canvas):
    canvas.draw_outline()
    for p in ((0.2, 0.1), (49.8, 0.3), (50, 30), (0, 30)):
        click(canvas, p)
    click(canvas, (0.1, 0.1))
    assert session.properties.A == pytest.approx(1500) and not isinstance(canvas.tool, NodeTool)
    assert len(session.selection) == 1
    session.undo()
    assert not session.document.parts


def test_arc_backspace_and_enter(session, canvas):
    canvas.draw_outline()
    for p in ((0, 0), (20, 0), (40, 20)):
        click(canvas, p)
    QTest.keyClick(canvas, KEY.Key_Backspace)
    QTest.keyClick(canvas, KEY.Key_A)
    click(canvas, (30, 10))
    click(canvas, (20, 20))
    click(canvas, (0, 20))
    assert not canvas.grab().isNull()
    QTest.keyClick(canvas, KEY.Key_Return)
    assert session.properties.A == pytest.approx(400 + math.pi * 50)


def test_typed_offsets(session, canvas):
    canvas.draw_outline()
    click(canvas, (0, 0))
    for dy, dz in (("50", "0"), ("0", "30"), ("-50", "0")):
        QTest.keyClicks(canvas, dy[0])
        fields = canvas.tool._entry.fields
        QTest.keyClicks(fields["d1"], dy[1:])
        QTest.keyClick(fields["d1"], KEY.Key_Tab)
        QTest.keyClicks(fields["d2"], dz)
        QTest.keyClick(fields["d2"], KEY.Key_Return)
    QTest.keyClick(canvas, KEY.Key_Return)
    assert session.properties.A == pytest.approx(1500)


def test_escape_and_too_few_points(session, canvas):
    said = []
    canvas.message.connect(said.append)
    canvas.draw_outline()
    click(canvas, (0, 0))
    click(canvas, (10, 0))
    QTest.keyClick(canvas, KEY.Key_Return)
    assert said and not session.document.parts
    QTest.keyClick(canvas, KEY.Key_Escape)
    assert canvas.tool is canvas._home and not session.history.can_undo


def test_self_crossing_outline_is_refused(session, canvas):
    canvas.draw_outline()
    for p in ((0, 0), (50, 30), (50, 0), (0, 40)):
        click(canvas, p)
    QTest.keyClick(canvas, KEY.Key_Return)
    assert not session.document.parts and len(canvas.tool.points) == 4


def test_snaps_to_other_parts(session, canvas):
    session.reset(doc(part("r", "rect", b=13, h=7)))
    canvas.draw_outline()
    click(canvas, (6.8, 3.2))
    assert canvas.tool.points[0][0] == pytest.approx((6.5, 3.5))


def test_hole(session, canvas):
    session.reset(doc(outline_part("o", "0 0\n60 0\n60 40\n0 40", angle="30")))
    before = session.properties.A
    canvas.snap_enabled = False
    session.select(["o"])
    canvas.draw_outline("o")
    tf = session.resolved.parts["o"].transform
    for p in ((20, 10), (30, 10), (30, 20)):
        canvas.tool.add(tf.apply(p))
    canvas.tool.finish()
    assert session.properties.A == pytest.approx(before - 50, rel=1e-5)
    assert len(session.document.parts["o"].outline.loops) == 2


@pytest.fixture
def editing(session, canvas):
    session.reset(doc(outline_part("o", "0 0\nb 0\n60 40\n0 40"), b=60))
    session.select(["o"])
    canvas.edit_outline("o")
    return canvas


def test_dragging_a_node(session, editing):
    drag_mouse(editing, (60, 40), (70, 50))
    n = session.document.parts["o"].outline.loops[0][2]
    assert (n.y, n.z) == ("70", "50") and isinstance(editing.tool, NodeTool)
    session.undo()
    assert not session.history.can_undo


def test_node_given_by_an_expression_keeps_it(session, editing):
    drag_mouse(editing, (60, 0), (75, -10))
    n = session.document.parts["o"].outline.loops[0][1]
    assert (n.y, n.z) == ("b", "-10")


def test_insert_and_delete_node(session, editing):
    QTest.mouseDClick(editing, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                      at_screen(editing, (30, 40)))
    assert len(session.document.parts["o"].outline.loops[0]) == 5 and session.properties.A == pytest.approx(2400)
    QTest.keyClick(editing, KEY.Key_Delete)
    assert len(session.document.parts["o"].outline.loops[0]) == 4


def test_bending_the_edge_after_a_node(session, editing):
    click(editing, (60, 40))
    QTest.keyClick(editing, KEY.Key_A)
    assert session.properties.A > 2400
    assert not editing.grab().isNull()
    QTest.keyClick(editing, KEY.Key_Escape)
    assert editing.tool is editing._home


def test_double_click_starts_editing(session, editing):
    editing.set_tool()
    QTest.mouseDClick(editing, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                      at_screen(editing, (30, 20)))
    assert isinstance(editing.tool, NodeTool)
    session.undo()
    session.select([])
    assert editing.tool is editing._home
