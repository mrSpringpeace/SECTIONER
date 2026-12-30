"""Dialog řezu modelem a jeho napojení na okno."""
import pytest
from builders import doc, part
from femfiles import Barrel, sum_of
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFileDialog

from sectioner.calc.area import section_properties
from sectioner.gui import main_window, theme
from sectioner.gui.fem_dialog import FemDialog
from sectioner.io.femfile import read_fem
from sectioner.model.document import Document
from sectioner.model.resolve import resolve

ON, OFF = Qt.CheckState.Checked, Qt.CheckState.Unchecked


@pytest.fixture
def window(session):
    w = main_window.MainWindow(session)
    w.show()
    yield w
    session.history.mark_saved()
    w.close()


@pytest.fixture
def model(tmp_path):
    path = tmp_path / "trup.bdf"
    path.write_text(Barrel().nastran(), encoding="utf-8")
    return path


@pytest.fixture
def dialog(app, model):
    d = FemDialog(read_fem(model), {"x": 330.0}, theme.tokens("grey"))
    d.show()
    yield d
    d.close()


def area(d):
    target = Document()
    d.add_to(target)
    return section_properties(resolve(target))


def rows(d):
    return [d.list.item(i) for i in range(d.list.count())]


def test_starts_in_the_middle_and_says_it_is_on_nodes(dialog):
    d = dialog
    assert d.position.text() == "500" and "uzly" in d.notice.text() and d.insert.isEnabled()
    assert [r.text().split("\n")[0] for r in rows(d)] == ["Skin (PSHELL 101)", "PSHELL 102", "PBARL 104 I"]
    assert "1000 × 2000 × 2000" in d.size.text() and not d.missed.isVisible()


def test_typed_position_takes_expressions_and_moves_the_slider(dialog):
    d = dialog
    d.position.setText("x + 20")
    d.recut()
    assert d.slider.value() == 350 and d.notice.isHidden()
    d.position.setText("x +")
    d.recut()
    assert d.position.property("invalid") and not d.insert.isEnabled() and not d.found.walls
    d.slider.setValue(100)
    assert d.position.text() == "100" and not d.position.property("invalid")
    d._accept()                                     # čekající řez se dopočítá před vložením
    assert d.found.walls and not d._later.isActive()


def test_unchecked_property_is_left_out_even_after_a_move(dialog):
    d, b = dialog, Barrel()
    full = area(d).A
    rows(d)[1].setCheckState(OFF)
    skin_and_beams = area(d).A
    assert full - skin_and_beams == pytest.approx(sum_of([s for s in b.strips() if s[2] == b.WEB])[0], rel=1e-5)
    d.slider.setValue(300)
    d.recut()
    assert rows(d)[1].checkState() == OFF and area(d).A == pytest.approx(skin_and_beams, rel=1e-5)
    d.preview.clicked.emit(rows(d)[1].data(Qt.ItemDataRole.UserRole))
    assert rows(d)[1].checkState() == ON and d.list.currentRow() == 1
    for r in rows(d):
        r.setCheckState(OFF)
    assert not d.insert.isEnabled()


def test_units_axes_and_placing(dialog):
    d = dialog
    first = area(d)
    d.units.setCurrentIndex(d.units.findData("m"))
    assert area(d).A == pytest.approx(first.A * 1e6, rel=1e-6)
    d.units.setCurrentIndex(0)
    d.placing.turn.click()
    assert area(d).cy == pytest.approx(-first.cz, abs=1e-3)
    d.placing.to_origin.setChecked(True)
    p = area(d)
    assert p.cy == pytest.approx(1000 - first.cz, abs=1e-3) and p.cz == pytest.approx(1000, abs=1e-3)
    d.axis.setCurrentIndex(3)
    assert d.normal.isVisible()
    for text, fine in (("1; 0; 0", True), ("0; 0; 0", False), ("1; 0", False), ("1; 0; 0,2", True)):
        d.normal.setText(text)
        d.normal.editingFinished.emit()
        assert d.insert.isEnabled() == fine and bool(d.normal.property("invalid")) != fine
    assert "kolmé" in d.notice.text()


def test_plane_outside_the_model_and_missed_elements(app, tmp_path):
    path = tmp_path / "a.nas"
    more = "PBAR,201,1,350.\nCBAR,60001,201,1000,2000,0.,0.,1.\nCQUADX4,7,1,1,2,3,4\nENDDATA"
    path.write_text(Barrel().nastran().replace("ENDDATA", more), encoding="utf-8")
    d = FemDialog(read_fem(path), {}, theme.tokens("grey"))
    d.show()
    d.position.setText("100")
    d.recut()
    said = [d.missed.item(i).text() for i in range(d.missed.count())]
    assert len(said) == 2 and "350" in said[0] and "CQUADX4" in said[1] and d.missed.isVisible()
    d.position.setText("5000")
    d.recut()
    assert not d.insert.isEnabled() and "neprotíná" in d.notice.text()
    d.grab()
    d.close()


def test_click_in_the_preview_finds_the_property(dialog):
    d = dialog
    w = next(w for w in d.found.walls)
    a, b = (d.preview.to_screen(d.found.nodes[k]) for k in (w.a, w.b))
    assert d.preview.at((a + b) / 2) == w.prop
    bar = d.found.bars[0]
    assert d.preview.at(d.preview.to_screen(bar.transform.apply(bar.shape.moments.centroid))) == bar.prop
    assert d.preview.at(d.preview.to_screen((0, 0))) == -1


def test_insert_is_one_step_and_remembers_the_units(session, window, model, monkeypatch):
    session.change("", lambda d: d.parts.__setitem__("p1", part("p1", "rect", b=5, h=5)))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a: (str(model), ""))
    monkeypatch.setattr(FemDialog, "exec", lambda self: not self.units.setCurrentIndex(1))
    window.act_fem.trigger()
    assert len(session.document.parts) == 4 and session.selection == ["p2", "p3", "p4"]
    assert window.settings.text("fem_units") == "m" and window.settings.text("fem_folder") == str(model.parent)
    session.undo()
    assert list(session.document.parts) == ["p1"] and not session.document.parameters


def test_cancelled_and_broken_file_change_nothing(session, window, model, tmp_path, monkeypatch):
    said = []
    monkeypatch.setattr(window, "_complain", lambda *a: said.append(a))
    (tmp_path / "bad.inp").write_text("*NODE\n1, x\n")
    assert not window.open_any(tmp_path / "bad.inp") and "„x“" in said[0][1]
    monkeypatch.setattr(FemDialog, "exec", lambda self: False)
    assert not window.open_any(model) and session.document == doc()
