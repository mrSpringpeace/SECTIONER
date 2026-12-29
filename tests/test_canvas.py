import math

import pytest
from builders import at, doc, on_edge, part
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtTest import QTest

from sectioner.gui.canvas import Canvas
from sectioner.gui.tools import PickTool

LEFT = Qt.MouseButton.LeftButton
NONE = Qt.KeyboardModifier.NoModifier


@pytest.fixture
def canvas(session):
    c = Canvas(session)
    c.resize(800, 600)
    c.show()
    yield c
    c.close()


def at_world(canvas, p) -> QPoint:
    return canvas.to_screen(p).toPoint()


def pull(canvas, start, end, modifiers=NONE, release=True):
    a, b = at_world(canvas, start), at_world(canvas, end)
    QTest.mousePress(canvas, LEFT, NONE, a)
    for i in (1, 2, 3):
        QTest.mouseMove(canvas, a + (b - a) * i / 3)
    if modifiers != NONE:                       # QTest neumí pohyb s klávesou
        canvas.tool._drag_to(QPointF(b), modifiers)
    if release:
        QTest.mouseRelease(canvas, LEFT, modifiers, b)


def stringer(session, canvas):
    session.reset(doc(part("a", "rect", b=60, h=4), part("s", "rect", at(0, 25), b=30, h=3)))
    canvas.scale, canvas.offset = 8.0, QPointF(0, 80)
    return session


def test_conversion_and_zoom_keep_the_point_under_the_cursor(canvas):
    for p in ((0, 0), (12.3, -45.6)):
        assert canvas.to_world(canvas.to_screen(p)) == pytest.approx(p, abs=1e-9)
    q = QPointF(123, 456)
    before = canvas.to_world(q)
    canvas.zoom_at(q, 1.7)
    assert canvas.to_world(q) == pytest.approx(before, abs=1e-9)
    for _ in range(300):
        canvas.zoom_at(q, 0.5)
    assert canvas.scale > 0 and not canvas.grab().isNull()


def test_empty_section_paints_and_fits(canvas):
    canvas.fit()
    assert not canvas.grab().isNull()


def test_fit_shows_everything(session, canvas):
    session.reset(doc(part("a", "circle", at(1000, 500), d=400)))
    canvas.fit()
    for p in ((800, 500), (1200, 500), (1000, 300), (1000, 700)):
        assert canvas.rect().contains(at_world(canvas, p))


def test_click_selects_the_smallest_part_and_empty_space_clears(session, canvas):
    session.reset(doc(part("a", "rect", b=60, h=40), part("h", "circle", d=10)))
    canvas.fit()
    QTest.mouseClick(canvas, LEFT, NONE, at_world(canvas, (1, 1)))
    assert session.selection == ["h"]
    QTest.mouseClick(canvas, LEFT, Qt.KeyboardModifier.ControlModifier, at_world(canvas, (20, 15)))
    assert session.selection == ["h", "a"]
    QTest.mouseClick(canvas, LEFT, NONE, QPoint(3, 3))
    assert session.selection == []


def test_band_selects_whole_parts(session, canvas):
    stringer(session, canvas)
    pull(canvas, (-25, 32), (25, 18))
    assert session.selection == ["s"]


def test_dragged_strap_is_anchored_and_follows(session, canvas):
    stringer(session, canvas)
    pull(canvas, (5, 25), (5.2, 3.8))
    p = session.document.parts["s"].placement
    assert p.kind == "edge" and p.target.name == "top"
    assert session.resolved.parts["s"].points["bottom.mid"] == pytest.approx((0, 2))
    session.change("x", lambda d: d.parts["a"].dims.__setitem__("h", "10"))
    assert session.resolved.parts["s"].points["bottom.mid"] == pytest.approx((0, 5))
    session.undo()
    session.undo()
    assert session.document.parts["s"].placement.kind == "origin" and not session.history.can_undo


def test_escape_leaves_no_trace(session, canvas):
    stringer(session, canvas)
    before = session.document
    pull(canvas, (5, 25), (9, 12), release=False)
    assert session.document != before
    QTest.keyClick(canvas, Qt.Key.Key_Escape)
    assert session.document is before and not session.history.can_undo
    QTest.mouseRelease(canvas, LEFT, NONE, at_world(canvas, (9, 12)))
    assert session.document is before


def test_alt_and_shift(session, canvas):
    stringer(session, canvas)
    pull(canvas, (5, 25), (5.2, 3.8), Qt.KeyboardModifier.AltModifier)
    assert session.document.parts["s"].placement.kind == "origin"
    stringer(session, canvas)
    pull(canvas, (5, 25), (17, 23), Qt.KeyboardModifier.ShiftModifier)
    y, z = session.resolved.parts["s"].points["centroid"]
    assert z == pytest.approx(25) and y > 9


def test_dragging_by_a_corner(session, canvas):
    stringer(session, canvas)
    session.select(["s"])
    pull(canvas, (-15, 23.5), (-29.8, 2.3))
    p = session.document.parts["s"].placement
    assert p.kind == "point" and p.ref == "corner_bl"
    assert session.resolved.parts["s"].points["corner_bl"] == pytest.approx((-30, 2))


def test_typed_distance(session, canvas):
    stringer(session, canvas)
    pull(canvas, (5, 25), (5.2, 3.8), release=False)
    QTest.keyClicks(canvas, "7")
    entry = canvas.tool._entry
    QTest.keyClicks(entry.fields["d1"], ",5")
    QTest.keyClick(entry.fields["d1"], Qt.Key.Key_Tab)
    QTest.keyClicks(entry.fields["d2"], "1")
    QTest.keyClick(entry.fields["d2"], Qt.Key.Key_Return)
    assert session.resolved.parts["s"].points["bottom.mid"] == pytest.approx((7.5, 3))
    assert session.document.parts["s"].placement.d1 == "7,5"
    session.undo()
    assert not session.history.can_undo


def test_typed_nonsense_is_not_committed(session, canvas):
    stringer(session, canvas)
    before = session.document
    pull(canvas, (5, 25), (5.2, 3.8), release=False)
    QTest.keyClicks(canvas, "7")
    field = canvas.tool._entry.fields["d1"]
    QTest.keyClicks(field, "+*")
    QTest.keyClick(field, Qt.Key.Key_Return)
    assert not session.history.can_undo and field.property("invalid")
    QTest.keyClick(field, Qt.Key.Key_Escape)
    assert session.document is before


def test_selected_parts_move_together(session, canvas):
    session.reset(doc(part("a", "rect", b=60, h=4),
                      part("s", "rect", on_edge("a", "top", "bottom.mid"), b=30, h=3),
                      part("x", "circle", at(0, 25), d=6)))
    canvas.scale, canvas.offset = 8.0, QPointF(0, 80)
    session.select(["a", "s", "x"])
    before = {k: p.points["centroid"] for k, p in session.resolved.parts.items()}
    pull(canvas, (-20, 0), (-10, 5))
    moves = {k: (p.points["centroid"][0] - before[k][0], p.points["centroid"][1] - before[k][1])
             for k, p in session.resolved.parts.items()}
    assert moves["a"] != (0, 0) and all(m == pytest.approx(moves["a"]) for m in moves.values())


def test_arrows_make_one_step(session, canvas):
    stringer(session, canvas)
    session.select(["s"])
    canvas.fixed_grid = 5.0
    for _ in range(3):
        QTest.keyClick(canvas, Qt.Key.Key_Right)
    QTest.keyClick(canvas, Qt.Key.Key_Up, Qt.KeyboardModifier.ShiftModifier)
    assert session.resolved.parts["s"].points["centroid"] == pytest.approx((15, 25.5))
    session.undo()
    assert session.resolved.parts["s"].points["centroid"] == pytest.approx((0, 25))


def test_delete_keeps_dependents(session, canvas):
    stringer(session, canvas)
    pull(canvas, (5, 25), (5.2, 3.8))
    session.select(["a"])
    QTest.keyClick(canvas, Qt.Key.Key_Delete)
    assert list(session.document.parts) == ["s"]
    assert session.resolved.parts["s"].points["bottom.mid"] == pytest.approx((0, 2))


def test_picking(session, canvas):
    stringer(session, canvas)
    got = []
    canvas.set_tool(PickTool(canvas, "s", False, lambda ref, edge: got.append((ref.part, ref.name, edge))))
    QTest.mouseClick(canvas, LEFT, NONE, at_world(canvas, (12, 2.1)))
    canvas.set_tool(PickTool(canvas, "s", True, lambda ref, edge: got.append((ref.part, ref.name, edge))))
    QTest.mouseClick(canvas, LEFT, NONE, at_world(canvas, (15, 26.5)))
    assert got == [("a", "top", True), ("s", "corner_tr", False)]


def test_marks_paint_for_every_state(session, canvas):
    session.reset(doc(part("a", "ext_l", h=30, b=20, tw=2, tf=2, r1=2), part("b", "rect", at(0, 40), b=5, h=5)))
    assert not canvas.grab().isNull()
    session.reset(doc(part("a", "circle", d=30)))
    assert not canvas.grab().isNull() and math.isfinite(canvas.scale)


def test_deleting_a_chain_keeps_the_rest_in_place(session, canvas):
    chain = [part("a", "rect", b=60, h=4)]
    for name, host in zip("bcde", "abcd", strict=True):
        chain.append(part(name, "rect", on_edge(host, "top", "bottom.mid", 1, 0), b=30, h=3))
    session.reset(doc(*chain))
    before = {i: session.resolved.parts[i].points["centroid"] for i in "ce"}
    session.select(["d", "a", "b"])
    canvas._home.delete_selected()
    assert list(session.document.parts) == ["c", "e"]
    for i, p in before.items():
        assert session.resolved.parts[i].points["centroid"] == pytest.approx(p, abs=1e-9)
