import pytest
from builders import at, doc, on_edge, part
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from sectioner.calc.torsion import TorsionResult
from sectioner.gui import theme
from sectioner.gui.parts_panel import PartsPanel
from sectioner.gui.results_panel import ResultsPanel, number
from sectioner.io.text import parse_outline
from sectioner.model.document import CustomPoint, GeomRef


@pytest.fixture
def panel(session):
    session.reset(doc(part("a", "rect", b=60, h=4, name="Pás"), part("s", "rect", at(3, 9), b=30, h=3), t=2))
    p = PartsPanel(session, lambda: theme.tokens("grey"))
    p.resize(320, 900)
    p.show()
    session.select(["a"])
    yield p
    p.close()


@pytest.fixture
def results(session):
    session.reset(doc(part("a", "rect", b=60, h=4)))
    r = ResultsPanel(session)
    yield r
    r.close()


def type_in(field, text):
    edit = getattr(field, "edit", field)
    edit.setFocus()
    edit.selectAll()
    QTest.keyClicks(edit, text)
    QTest.keyClick(edit, Qt.Key.Key_Return)
    return edit


def pick(box, key):
    i = box.findData(key)
    assert i >= 0, [box.itemData(k) for k in range(box.count())]
    box.setCurrentIndex(i)
    box.activated.emit(i)


def test_expression_in_a_field_is_one_step(session, panel):
    field = panel.card.dims["h"]
    type_in(field, "2*t+1")
    assert session.properties.A == pytest.approx(60 * 5 + 90)
    assert field.value.text() == "= 5" and session.history.undo_label
    session.undo()
    assert not session.history.can_undo and panel.card.dims["h"].edit.text() == "4"


@pytest.mark.parametrize("text", ["2*", "0", "neznamy", "-3", ""])
def test_refused_text_stays_marked(session, panel, text):
    before = session.document
    edit = panel.card.dims["h"].edit
    edit.selectAll()
    edit.insert(text) if text else edit.clear()
    QTest.keyClick(edit, Qt.Key.Key_Return)
    assert session.document is before and edit.property("invalid") and edit.toolTip() and edit.text() == text
    QTest.keyClick(edit, Qt.Key.Key_Escape)
    assert edit.text() == "4" and not edit.property("invalid")


def test_changing_reference_and_host_does_not_move_the_part(session, panel):
    session.select(["s"])
    before = session.resolved.parts["s"].points["corner_tr"]
    card = panel.card
    pick(card.ref, "corner_bl")
    pick(card.host, "a")
    assert session.document.parts["s"].placement.kind == "point"
    pick(card.target, "e:top")
    pick(card.datum, "a")
    pick(card.ref, "right.mid")
    assert session.resolved.parts["s"].points["corner_tr"] == pytest.approx(before)
    p = session.document.parts["s"].placement
    assert (p.kind, p.target, p.datum, p.ref) == ("edge", GeomRef("a", "top"), "a", "right.mid")
    type_in(card.d2, "0")
    assert session.resolved.parts["s"].points["right.mid"][1] == pytest.approx(2)
    pick(card.host, "")
    assert session.document.parts["s"].placement.kind == "origin"


def test_a_part_cannot_hang_on_its_own_dependent(session, panel):
    session.change("x", lambda d: setattr(d.parts["s"], "placement", on_edge("a", "top", "bottom.mid")))
    session.select(["a"])
    assert panel.card.host.findData("s") < 0


def test_mirror_and_relative_angle(session, panel):
    session.change("x", lambda d: setattr(d.parts["s"], "placement", on_edge("a", "right", "bottom.mid")))
    session.select(["s"])
    before = session.resolved.parts["s"].points["corner_tl"]
    panel.card.relative.click()
    assert not session.document.parts["s"].placement.relative_angle
    assert session.resolved.parts["s"].points["corner_tl"] == pytest.approx(before)
    assert float(session.document.parts["s"].placement.angle) == pytest.approx(-90)


def test_custom_points(session, panel):
    card = panel.card
    card.add_point()
    name = session.document.parts["a"].points[0].name
    type_in(card.point_fields[name, "dy"], "12")
    type_in(card.point_fields[name, "name"], "nyt")
    assert session.resolved.parts["a"].points["nyt"] == pytest.approx((12, 0))
    pick(card.ref, "nyt")
    before = session.resolved.parts["a"].points["corner_bl"]
    session.change("x", lambda d: d.parts["a"].points.append(CustomPoint("dal", "nyt", "1", "1")))
    card.delete_point("nyt")
    assert session.document.parts["a"].placement.ref == "centroid"
    assert session.resolved.parts["a"].points["corner_bl"] == pytest.approx(before)
    assert session.resolved.parts["a"].points["dal"] == pytest.approx((13, 1))


def test_duplicate_point_name_is_refused(session, panel):
    panel.card.add_point()
    name = session.document.parts["a"].points[0].name
    edit = type_in(panel.card.point_fields[name, "name"], "centroid")
    assert edit.property("invalid") and session.document.parts["a"].points[0].name == name


def test_parameters(session, panel):
    params = panel.parameters
    type_in(params.fields["t"], "3")
    type_in(panel.card.dims["h"], "t")
    type_in(params.names["t"], "tl")
    assert session.document.parts["a"].dims["h"] == "tl" and session.properties.A == pytest.approx(180 + 90)
    params.delete("tl")
    assert "tl" in session.document.parameters
    params.add()
    assert len(session.document.parameters) == 2 and session.document.parameters["t"] == "1"
    params.delete("t")
    assert list(session.document.parameters) == ["tl"]


def test_tree_selection_and_renaming(session, panel):
    tree = panel.tree
    session.select(["s"])
    assert tree.items["s"].isSelected() and not tree.items["a"].isSelected()
    tree.clearSelection()
    tree.items["a"].setSelected(True)
    assert session.selection == ["a"]
    tree.items["a"].setText(0, "Potah")
    assert session.document.parts["a"].name == "Potah"
    tree.items["a"].setText(0, "  ")
    assert tree.items["a"].text(0) == "Potah"


def test_outline_text(session, panel):
    session.change("x", lambda d: (setattr(d.parts["a"], "kind", "outline"), d.parts["a"].dims.clear(), setattr(
        d.parts["a"], "outline", parse_outline("0 0\n60 0\n60 4\n0 4"))))
    card = panel.card
    card.text.setPlainText("0 0\n60 0\n60 10\n0 10")
    QTest.keyClick(card.text, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
    assert session.properties.A == pytest.approx(690)
    before = session.document
    for wrong in ("0 0\n60 0\nx 10\n0 1 0", "0 0\n60 10\n60 0\n0 10"):
        card.text.setPlainText(wrong)
        card.apply_text()
        assert session.document is before and not card.text_error.isHidden()
        assert card.text.toPlainText() == wrong
    card.text.setPlainText("0 0\n60 0\n60 10")
    card.apply_text()
    assert card.text_error.isHidden() and session.properties.A == pytest.approx(390)


def test_conversion_to_an_outline(session, panel):
    before = session.properties
    panel.card.convert()
    assert session.document.parts["a"].kind == "outline"
    assert session.properties.Iy == pytest.approx(before.Iy) and "60" not in panel.card.dims


def test_torsion_states(session, results):
    assert results.value("IT_joined") == "počítám…" and results.value("A") == "240"
    session.torsion = TorsionResult(IT_joined=1226.2, reasons={"Iw": "Moc členité."})
    session.torsion_changed.emit()
    assert results.value("IT_joined") == "1226.2" and results.value("Iw") == "nespočteno"
    assert results.rows["Iw"].toolTip(2) == "Moc členité."
    session.reset()
    assert results.value("IT_joined") == "–" == results.value("A")


def test_perimeter_is_left_out_while_dragging(session, results):
    session.preview(lambda d: d.parts["a"].dims.__setitem__("h", "5"))
    assert results.value("perimeter") == "…" and results.value("A") == "300"
    session.commit_preview("x")
    assert results.value("perimeter") == "130"


def test_custom_axis_and_copy(session, results):
    type_in(results.axis_fields["z"], "10")
    assert results.value("own_Iy") == number(320 + 240 * 100)
    edit = type_in(results.axis_fields["angle"], "9+")
    assert edit.property("invalid")
    text = results.table_text()
    assert "Iy\tmoment setrvačnosti\t320\tmm⁴" in text and "\t−" not in text


def test_warning_can_be_accepted(session, results):
    session.reset(doc(part("a", "rect", b=60, h=4), part("b", "rect", at(0, 4.05), b=60, h=4)))
    assert results.warnings.isVisibleTo(results)
    results.accept_contact(("a", "b"))
    assert not results.warnings.isVisibleTo(results)
    session.undo()
    assert results.warnings.isVisibleTo(results)


@pytest.mark.parametrize("value, text", [(0, "0"), (1e-12, "0"), (1234567.8, "1234568"), (-0.5, "−0.5"),
                                         (85243.21, "85243.2"), (0.00012345678, "0.000123457")])
def test_numbers(value, text):
    assert number(value) == text
