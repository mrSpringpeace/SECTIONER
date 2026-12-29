"""Přijímací zkouška: podélník se třemi příložkami, sestavený jen kotvami a pak i myší."""
import math
from pathlib import Path

import pytest
from builders import at_screen, doc, on_edge, part
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from sectioner.calc.area import section_properties
from sectioner.io.sect import load_sect
from sectioner.model.document import Placement
from sectioner.model.resolve import resolve

EXAMPLE = Path(__file__).parent.parent / "examples" / "stringer.sect"


def stringer():
    return doc(part("p1", "ext_l", Placement(ref="heel"), name="Podélník", h=40, b=40, tw=4, tf=4, r1=4),
               part("p2", "rect", on_edge("p1", "web_out", "bottom.mid"), name="Příložka 1", b=30, h="t1"),
               part("p3", "rect", on_edge("p2", "top", "bottom.mid"), name="Příložka 2", b=25, h=2),
               part("p4", "bent_l", on_edge("p3", "top", "flange_out.mid"), name="Příložka 3",
                    h=20, b=20, t=1.5, r=3), t1=3)


# ── nezávislý výpočet: součet obdélníků a čtvrtkruhů ────────────────────────

def box(y0, z0, y1, z1, sign=1):
    b, h = y1 - y0, z1 - z0
    return (sign * b * h, (y0 + y1) / 2, (z0 + z1) / 2, sign * b * h**3 / 12, sign * h * b**3 / 12, 0.0)


def quarter(y, z, r, sy, sz, sign=1):
    """Čtvrtkruh se středem kružnice (y, z), který leží v kvadrantu (sy, sz)."""
    e, own = 4 * r / (3 * math.pi), r**4 * (math.pi / 16 - 4 / (9 * math.pi))
    return (sign * math.pi * r * r / 4, y + sy * e, z + sz * e, sign * own, sign * own,
            sign * sy * sz * r**4 * (1 / 8 - 4 / (9 * math.pi)))


def by_hand(t1=3.0):
    y = -t1 - 2                                     # plocha, na které leží třetí příložka
    heel = 20 - (4.5 + 20) / 2                      # střed rovné části pásnice je v polovině podélníku
    pieces = [
        box(0, 0, 4, 40), box(4, 0, 40, 4),
        box(4, 4, 8, 8), quarter(8, 8, 4, -1, -1, sign=-1),                  # kout r 4
        box(0, 36, 4, 40, sign=-1), quarter(0, 36, 4, 1, 1),                 # zaoblené konce r 4
        box(36, 0, 40, 4, sign=-1), quarter(36, 0, 4, 1, 1),
        box(-t1, 5, 0, 35), box(-t1 - 2, 7.5, -t1, 32.5),
        box(y - 1.5, heel + 4.5, y, heel + 20), box(y - 20, heel, y - 4.5, heel + 1.5),
        quarter(y - 4.5, heel + 4.5, 4.5, 1, -1), quarter(y - 4.5, heel + 4.5, 3, 1, -1, sign=-1),
    ]
    A = sum(p[0] for p in pieces)
    cy, cz = (sum(p[0] * p[k] for p in pieces) / A for k in (1, 2))
    return {
        "A": A, "cy": cy, "cz": cz,
        "Iy": sum(p[3] + p[0] * (p[2] - cz)**2 for p in pieces),
        "Iz": sum(p[4] + p[0] * (p[1] - cy)**2 for p in pieces),
        "Iyz": sum(p[5] + p[0] * (p[1] - cy) * (p[2] - cz) for p in pieces)}


def check(properties, t1=3.0):
    for key, value in by_hand(t1).items():
        assert getattr(properties, key) == pytest.approx(value, rel=1e-6), key


def test_built_from_anchors_only():
    d = stringer()
    r = resolve(d)
    assert r.errors == {} and [c.kind for c in r.assembly.contacts] == ["touch"] * 3
    check(section_properties(r))
    d.parameters["t1"] = "5"
    moved = resolve(d)
    check(section_properties(moved), 5.0)
    for pid in ("p3", "p4"):
        (y0, z0), (y1, z1) = r.parts[pid].points["centroid"], moved.parts[pid].points["centroid"]
        assert (y1 - y0, z1 - z0) == pytest.approx((-2, 0), abs=1e-9)


def test_example_file():
    d = load_sect(EXAMPLE)
    assert d.parts == stringer().parts
    check(section_properties(resolve(d)))


def test_the_same_with_a_mouse(session, tmp_path):
    from sectioner.gui.main_window import MainWindow
    window = MainWindow(session)
    window.resize(1300, 850)
    window.show()
    canvas, card = window.canvas, window.parts.card

    def dims(**values):
        for key, value in values.items():
            edit = card.dims[key].edit
            edit.setFocus()
            edit.selectAll()
            QTest.keyClicks(edit, str(value))
            QTest.keyClick(edit, Qt.Key.Key_Return)
            assert not edit.property("invalid"), edit.toolTip()

    def drop(kind, turns, where):
        window.insert_shape(kind)
        for _ in range(turns):
            QTest.keyClick(canvas, Qt.Key.Key_R)
        QTest.mouseMove(canvas, at_screen(canvas, (where[0] - 4, where[1])))
        QTest.mouseMove(canvas, at_screen(canvas, where))
        QTest.mouseClick(canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                         at_screen(canvas, where))
        return session.selection[0]

    window.insert_shape("ext_l")
    dims(h=40, b=40, tw=4, tf=4, r1=4)
    canvas.fit()
    canvas.scale, canvas.offset = 12.0, canvas.offset * 0
    face = session.resolved.parts["p1"].points["web_out.mid"]

    for i, (b, h) in enumerate(((30, 3), (25, 2))):
        wall = face[0] - 3 * i
        drop("rect", 1, (wall - 1.8, face[1] + 0.2))
        dims(b=b, h=h)
    # příložka 3: ohnutá strana dolů, pásnice k příložce 2
    d = session.document
    probe = drop("bent_l", 1, (face[0] - 5 - 6.6, face[1] - 4))
    assert probe == "p4" and d is not session.document
    dims(h=20, b=20, t=1.5, r=3)
    assert [c.kind for c in session.resolved.assembly.contacts] == ["touch"] * 3
    hosts = [session.document.parts[p].placement.target.part for p in ("p2", "p3", "p4")]
    assert hosts == ["p1", "p2", "p3"]
    # střed pásnice proti středu příložky přes seznamy v kartě dílu
    for box, key in ((card.ref, "flange_out.mid"), (card.datum, "mid")):
        box.setCurrentIndex(box.findData(key))
        box.activated.emit(box.currentIndex())
    for field in (card.d1, card.d2):
        field.edit.selectAll()
        QTest.keyClicks(field.edit, "0")
        QTest.keyClick(field.edit, Qt.Key.Key_Return)

    path = tmp_path / "podélník.sect"
    assert window._save_to(path)
    session.reset()
    assert window.open_path(path)
    found, right = session.properties, by_hand()
    for key in ("A", "Iy", "Iz", "Iyz"):
        assert getattr(found, key) == pytest.approx(right[key], rel=1e-6), key
    window.close()
    window.deleteLater()
