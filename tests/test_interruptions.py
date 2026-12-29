"""Zpět, menu a jiné zásahy uprostřed tažení, vkládání, kreslení a psaní."""
import pytest
from builders import at_screen, click, doc, outline_part, part
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from sectioner.gui.main_window import MainWindow

KEY, CTRL = Qt.Key, Qt.KeyboardModifier.ControlModifier


@pytest.fixture
def window(session):
    w = MainWindow(session)
    w.resize(1300, 800)
    w.show()
    w.activateWindow()
    QTest.qWait(1)
    yield w
    w.session.reset()
    w.close()
    w.deleteLater()
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


def hold(canvas, start, end):
    """Tažení bez puštění tlačítka."""
    left, none = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
    a, b = (QPointF(at_screen(canvas, p)) for p in (start, end))
    canvas.mousePressEvent(QMouseEvent(QEvent.Type.MouseButtonPress, a, a, left, left, none))
    for q in ((a + b) / 2, b):
        canvas.mouseMoveEvent(QMouseEvent(QEvent.Type.MouseMove, q, q, Qt.MouseButton.NoButton, left, none))
    return lambda: canvas.mouseReleaseEvent(QMouseEvent(QEvent.Type.MouseButtonRelease, b, b, left,
                                                        Qt.MouseButton.NoButton, none))


def plate(session, window):
    session.reset(doc(part("a", "rect", b=60, h=10), part("o", "circle", d=6)))
    session.change("x", lambda d: d.parts["a"].dims.__setitem__("h", "12"))
    session.select(["a"])
    window.canvas.fit()


def test_undo_during_a_drag_only_returns_the_part(session, window):
    plate(session, window)
    before = session.document
    release = hold(window.canvas, (-20, 2), (15, 30))
    assert session.is_previewing
    window.act_undo.trigger()
    release()
    assert session.document == before and not session.is_previewing and session.history.undo_label == "x"


@pytest.mark.parametrize("action", ["act_delete", "act_duplicate", "act_turn", "act_cut"])
def test_menu_during_a_drag_leaves_no_leftovers(session, window, action):
    plate(session, window)
    release = hold(window.canvas, (-20, 2), (15, 30))
    getattr(window, action).trigger()
    after = session.document
    release()
    QTest.mouseMove(window.canvas, at_screen(window.canvas, (3, 40)))
    assert session.document == after and not session.is_previewing
    session.undo()
    assert session.document.parts["a"].dims["h"] == "12"


def test_undo_during_insertion_cancels_just_the_insertion(session, window):
    plate(session, window)
    before = session.document
    window.insert_shape("rect")
    QTest.mouseMove(window.canvas, at_screen(window.canvas, (3, 20)))
    window.act_undo.trigger()
    assert session.document == before and window.canvas.tool is window.canvas._home


def test_change_in_a_panel_ends_the_insertion(session, window):
    plate(session, window)
    window.insert_shape("rect")
    QTest.mouseMove(window.canvas, at_screen(window.canvas, (3, 20)))
    session.change("t", lambda d: d.parameters.__setitem__("t", "2"))
    assert window.canvas.tool is window.canvas._home and list(session.document.parts) == ["a", "o"]


def test_undo_while_drawing_takes_back_a_node(session, window):
    plate(session, window)
    before = session.document
    window.act_draw.trigger()
    for p in ((-20, 20), (0, 20), (0, 28)):
        click(window.canvas, p)
    window.act_undo.trigger()
    assert len(window.canvas.tool.points) == 2 and session.document == before
    window.act_undo.trigger()
    window.act_undo.trigger()
    assert session.document == before and window.canvas.tool.points == []


def test_hole_loses_its_host(session, window):
    session.reset(doc(outline_part("k", "0 0\n60 0\n60 40\n0 40"), part("a", "rect", b=5, h=5)))
    window.canvas.fit()
    session.select(["k"])
    window.act_hole.trigger()
    for p in ((10, 10), (20, 10), (20, 20)):
        click(window.canvas, p)
    session.change("x", lambda d: d.parts.pop("k"))
    assert window.canvas.tool is window.canvas._home
    QTest.keyClick(window.canvas, KEY.Key_Return)


def test_undo_during_a_node_drag(session, window):
    session.reset(doc(outline_part("k", "0 0\n60 0\n60 40\n0 40")))
    window.canvas.fit()
    session.select(["k"])
    window.act_nodes.trigger()
    before = session.document
    release = hold(window.canvas, (60, 40), (70, 50))
    window.act_undo.trigger()
    release()
    assert session.document == before and not session.history.can_undo


def test_fit_by_letter_only_on_the_canvas(session, window):
    plate(session, window)
    scale = window.canvas.scale
    window.canvas.scale = scale * 3
    window.canvas.setFocus()
    QTest.keyClick(window.canvas, KEY.Key_F)
    assert window.canvas.scale == pytest.approx(scale)


def test_undo_from_a_committed_field(session, window):
    plate(session, window)
    field = window.parts.card.dims["h"].edit
    field.setFocus()
    field.selectAll()
    QTest.keyClicks(field, "15")
    QTest.keyClick(field, KEY.Key_Z, CTRL)
    assert session.document.parts["a"].dims["h"] == "12" and session.history.undo_label == "x"
    field.selectAll()
    QTest.keyClicks(field, "15")
    QTest.keyClick(field, KEY.Key_Return)
    assert session.document.parts["a"].dims["h"] == "15"
    QTest.keyClick(field, KEY.Key_Z, CTRL)
    assert session.document.parts["a"].dims["h"] == "12" and field.text() == "12"
