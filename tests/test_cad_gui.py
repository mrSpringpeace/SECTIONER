import subprocess
import sys

import pytest
from builders import doc, part
from cadfiles import circle, line, polyline, write
from PySide6.QtCore import QEvent, QMimeData, QPointF, Qt, QUrl
from PySide6.QtGui import QMouseEvent, QWheelEvent
from PySide6.QtWidgets import QFileDialog

from sectioner.gui import main_window, theme
from sectioner.gui.cad_dialog import CadDialog
from sectioner.gui.inbox import MACRO, inbox_dir
from sectioner.io.cad import read_cad

SQUARE = [(500, 0, 0), (500, 60, 0), (500, 60, 40), (500, 0, 40)]
ON, OFF = Qt.CheckState.Checked, Qt.CheckState.Unchecked


@pytest.fixture
def window(session):
    w = main_window.MainWindow(session)
    w.show()
    yield w
    session.history.mark_saved()
    w.close()


@pytest.fixture
def dialog(app, tmp_path):
    made = []

    def make(items, document=None, **values):
        d = CadDialog(read_cad(write(tmp_path / "a.stp", items)), document or doc(), values, theme.tokens("grey"))
        d.show()
        made.append(d)
        return d
    yield make
    for d in made:
        d.close()


def answer(monkeypatch, change=None, accept=True):
    """Místo okna import rovnou potvrdí."""
    seen = []

    def run(self):
        seen.append(self)
        if change:
            change(self)
        return accept
    monkeypatch.setattr(CadDialog, "exec", run)
    return seen


def test_opencascade_is_loaded_only_when_needed():
    code = "import sys, sectioner.gui.main_window; sys.exit('OCP' in sys.modules)"
    assert subprocess.run([sys.executable, "-c", code], timeout=60).returncode == 0


def test_import_adds_parts_in_one_step(session, window, tmp_path, monkeypatch):
    session.change("", lambda d: d.parts.__setitem__("p1", part("p1", "rect", b=5, h=5)))
    file = write(tmp_path / "řez.igs", [*polyline(SQUARE), circle((500, 30, 20), (1, 0, 0), (0, 1, 0), 8),
                                        line((500, 100, 0), (500, 100, 30))])
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a: (str(file), ""))
    answer(monkeypatch, lambda d: d.t.setText("1.5"))
    window.act_import.trigger()
    assert len(session.document.parts) == 3 and session.selection == ["p2", "p3"]
    parts = session.resolved.parts
    assert parts["p2"].moments.A == pytest.approx(2400 - 201.0619, abs=1e-3)
    assert parts["p3"].moments.A == pytest.approx(45) and window.settings.text("cad_folder") == str(tmp_path)
    session.undo()
    assert list(session.document.parts) == ["p1"]


def test_cancelled_or_broken_import_changes_nothing(session, window, tmp_path, monkeypatch):
    said = []
    monkeypatch.setattr(window, "_complain", lambda *a: said.append(a))
    (tmp_path / "bad.stp").write_text("nonsense")
    assert not window.open_any(tmp_path / "bad.stp") and "bad.stp" in said[0][1]
    answer(monkeypatch, accept=False)
    assert not window.open_any(write(tmp_path / "a.stp", polyline(SQUARE)))
    assert not session.document.parts and not session.history.can_undo


def test_gap_is_offered_for_joining(dialog):
    d = dialog(polyline([(500, 0, 0.02), (500, 0, 40), (500, 60, 40), (500, 60, 0), (500, 0, 0)], closed=False))
    assert d.notice.isVisible() and "0.02" in d.notice.text() and d.t.isVisible()
    assert not d.grab().isNull()
    d.join.click()
    assert d.found[0].closed and not d.notice.isVisible() and not d.t.isVisible()
    assert "0.02" in d.list.item(0).text() and float(d.gap.text()) >= 0.02
    d.gap.setText("x")
    assert not d.insert.isEnabled()
    d.gap.setText("-1")
    assert not d.insert.isEnabled() and d.gap.toolTip()


def test_choosing_plane_and_shapes(dialog):
    other = [(900, y, z) for _, y, z in SQUARE[:3]]
    d = dialog([*polyline(SQUARE), circle((500, 100, 20), (1, 0, 0), (0, 1, 0), 5), *polyline(other)])
    assert d.planes.count() >= 2 and "X = 500" in d.planes.itemText(0) and d.outside.isVisible()
    assert len(d.chosen) == 2
    d.list.item(1).setCheckState(OFF)
    target = doc()
    assert d.add_to(target) == ["p1"] and len(target.parts) == 1
    d.list.item(0).setCheckState(OFF)
    assert not d.insert.isEnabled()
    d.planes.setCurrentIndex(1)
    assert "X = 900" in d.planes.currentText() and len(d.chosen) == 1 and d.insert.isEnabled()


def test_preview_click_zoom_and_pan(dialog):
    d = dialog(polyline(SQUARE))
    view, none = d.preview, Qt.KeyboardModifier.NoModifier

    def mouse(kind, q, handler):
        handler(QMouseEvent(kind, q, q, Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton, none))

    def press_release(a, b):
        mouse(QEvent.Type.MouseButtonPress, a, view.mousePressEvent)
        mouse(QEvent.Type.MouseMove, b, view.mouseMoveEvent)
        mouse(QEvent.Type.MouseButtonRelease, b, view.mouseReleaseEvent)
    spot = view.to_screen((30, 20))
    press_release(spot, spot)
    assert d.list.item(0).checkState() == OFF
    press_release(spot, spot + QPointF(40, 0))
    assert view.to_screen((30, 20)).x() == pytest.approx(spot.x() + 40)
    now = view.to_screen((30, 20))
    view.wheelEvent(QWheelEvent(now, now, now.toPoint(), now.toPoint() * 4, Qt.MouseButton.NoButton, none,
                                Qt.ScrollPhase.NoScrollPhase, False))
    assert view.to_screen((30, 20)) == now and not view.grab().isNull()


def test_turn_mirror_and_origin(dialog):
    d = dialog(polyline([(0, 100, 50), (0, 130, 50), (0, 130, 60)]))

    def corners():
        target = doc()
        d.add_to(target)
        return {(float(n.y), float(n.z)) for n in target.parts["p1"].outline.loops[0]}
    start = corners()
    buttons = {b.text(): b for b in d.findChildren(type(d.join))}
    buttons["Otočit o 90°"].click()
    assert corners() == {(-z, y) for y, z in start}
    buttons["Zrcadlit"].click()
    assert corners() == {(z, y) for y, z in start}
    d.placing.to_origin.setChecked(True)
    assert corners() == {(0, 0), (0, 30), (10, 30)}


def test_shape_that_cannot_be_built_is_left_out(dialog):
    bow = [(0, 0, 0), (0, 30, 20), (0, 30, 0), (0, 0, 20)]
    d = dialog([*polyline(bow), *polyline([(0, y + 100, z) for _, y, z in SQUARE])])
    states = [d.list.item(i).checkState() for i in range(2)]
    assert sorted(s == ON for s in states) == [False, True] and d.insert.isEnabled()
    d.list.item(states.index(OFF)).setCheckState(ON)
    assert not d.insert.isEnabled()


def test_thickness_takes_a_parameter(dialog):
    d = dialog([line((0, 0, 0), (0, 50, 0)), line((0, 50, 0), (0, 50, 30))], doc(t0=2), t0=2.0)
    d.t.setText("t0")
    target = doc(t0=2)
    d.add_to(target)
    assert target.parts["p1"].dims == {"t": "t0"} and d.insert.isEnabled()
    for bad in ("", "0", "nic"):
        d.t.setText(bad)
        assert not d.insert.isEnabled()


def test_dropped_cad_file(session, window, tmp_path, monkeypatch, app):
    answer(monkeypatch)
    file, data = write(tmp_path / "a.STP".lower(), polyline(SQUARE)), QMimeData()
    data.setUrls([QUrl.fromLocalFile(str(file))])

    class Event:
        taken = False

        def mimeData(self):
            return data

        def acceptProposedAction(self):
            self.taken = True
    e = Event()
    window.dragEnterEvent(e)
    window.dropEvent(e)
    app.processEvents()
    assert e.taken and len(session.document.parts) == 1


def test_file_from_catia_is_taken_once(session, window, monkeypatch):
    seen = answer(monkeypatch)
    write(inbox_dir() / "catia-1.igs", polyline(SQUARE))
    (inbox_dir() / "work.igs").write_text("rozepsaný soubor")
    window.inbox.look()
    window.inbox.look()
    assert len(seen) == 1 and len(session.document.parts) == 1
    assert [p.name for p in inbox_dir().iterdir()] == ["work.igs"]


def test_file_from_catia_waits_for_an_open_dialog(session, window, monkeypatch, app):
    from PySide6.QtWidgets import QDialog
    seen = answer(monkeypatch)
    blocking = QDialog(window)
    blocking.setModal(True)
    blocking.show()
    write(inbox_dir() / "catia-1.igs", polyline(SQUARE))
    window.inbox.look()
    assert not seen and (inbox_dir() / "catia-1.igs").exists()
    blocking.close()
    window.inbox.look()
    assert len(seen) == 1


def test_folder_is_watched(session, window, monkeypatch, app):
    from PySide6.QtTest import QTest
    seen = answer(monkeypatch)
    write(inbox_dir() / "work.igs", polyline(SQUARE)).rename(inbox_dir() / "catia-2.igs")
    for _ in range(50):
        QTest.qWait(50)
        if seen:
            break
    assert len(seen) == 1


def test_macro_can_be_saved(window, tmp_path, monkeypatch):
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(tmp_path / "m"), ""))
    window.act_macro.trigger()
    text = (tmp_path / "m.catscript").read_bytes()
    assert text == MACRO.read_bytes() and text.isascii() and b"Sub CATMain()" in text
