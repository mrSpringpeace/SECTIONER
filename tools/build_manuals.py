"""Sestaví anglické příručky v ``manuals``. Čísla a obrázky v nich pocházejí z běhu programu.

    python tools/build_manuals.py            # čísla, obrázky a příručky
    python tools/build_manuals.py --texts    # čísla a příručky, obrázky zůstanou
    python tools/build_manuals.py --typeset  # jen sazba z už připravených čísel a obrázků

Texty jsou v ``manuals/src`` v jazyce Typst. Názvy polí se berou z anglického slovníku programu a čísla
z průřezů v ``sections()``; název nebo číslo, které program nemá, sazbu zastaví. Mezivýsledky jsou
v ``build/manuals``. Sazba potřebuje ``pip install typst``, samotný program ne.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
SOURCES = ROOT / "manuals" / "src"
OUTPUT = ROOT / "manuals"
GENERATED = ROOT / "build" / "manuals"
DIGEST = SOURCES / "typeset.sha256"          # z jakých textů jsou uložená PDF
EXAMPLES = ROOT / "examples"
MANUALS = {
    "quick_guide": "SECTIONER_1_Quick_Guide.pdf",
    "user_guide": "SECTIONER_2_User_Guide.pdf",
    "worked_examples": "SECTIONER_3_Worked_Examples.pdf",
    "theory_manual": "SECTIONER_4_Theory_Manual.pdf",
}
CHANNEL = "0 5\narc 5 0 r 5\n45 0\narc 50 5 r 5\n50 30\n48 30\n" \
          "48 5\narc 45 2 r -3\n5 2\narc 2 5 r -3\n2 30\n0 30\n"


# ── průřezy, na které se příručky odvolávají ────────────────────────────────

def sections() -> dict[str, Callable[[], object]]:
    """Jméno průřezu a jak ho sestavit."""
    from sectioner.gui.main_window import load_example
    from sectioner.io.cad import read_cad
    from sectioner.io.femfile import read_fem
    from sectioner.io.text import parse_outline
    from sectioner.model.document import Document, GeomRef, Operation, Part, Placement
    from sectioner.model.femcut import cut, to_parts
    from sectioner.model.importing import problem, recognise, to_part
    from sectioner.model.nodes import add_rule, find_rules, set_rule_value, settle_outlines
    from sectioner.model.resolve import resolve

    def part(pid: str, kind: str, place: Placement | None = None, **dims: object) -> Part:
        return Part(pid, pid, kind, {k: str(v) for k, v in dims.items()}, place or Placement())

    def on(target: str, edge: str, ref: str, out: float = 0) -> Placement:
        return Placement(ref=ref, kind="edge", target=GeomRef(target, edge), d2=str(out), relative_angle=True)

    def doc(*parts: Part, **parameters: object) -> Document:
        return Document(parameters={k: str(v) for k, v in parameters.items()}, parts={p.id: p for p in parts})

    def line(text: str, t: float) -> Document:
        return doc(Part("a", "a", "line", {"t": str(t)}, Placement(ref="origin"),
                        outline=parse_outline(text, stroke=True)))

    def straps(t1: float, out: float = 0) -> Document:
        return doc(part("p1", "ext_l", Placement(ref="heel"), h=40, b=40, tw=4, tf=4, r1=4),
                   part("p2", "rect", on("p1", "web_out", "bottom.mid", out), b=30, h="t1"),
                   part("p3", "rect", on("p2", "top", "bottom.mid"), b=25, h=2), t1=t1)

    def holes() -> Document:
        d = doc(part("a", "rect", b=60, h=4), part("h1", "rect", Placement(d1="-20"), b=5, h=8),
                part("h2", "rect", Placement(d1="20"), b=5, h=8))
        d.operations["o"] = Operation("o", "o", "difference", "a", ["h1", "h2"])
        return d

    def shipped(name: str, **parameters: str) -> Document:
        d = load_example(EXAMPLES / name)
        assert parameters.keys() <= d.parameters.keys()
        d.parameters |= parameters
        return d

    def cell() -> Document:
        """Jen potah a podlaha vany."""
        d = shipped("fuselage_tub.sect")
        d.parts = {i: d.parts[i] for i in ("p1", "p2")}
        return d

    def folded(t: str) -> Document:
        """Ohýbaný profil U: nakreslený obrys, nalezené vazby a kóty s parametry."""
        channel = Part("p1", "Channel", "outline", placement=Placement(ref="origin"),
                       outline=parse_outline(CHANNEL))
        d = doc(channel, b=50, h=30, t=2, r=3)
        find_rules(d, resolve(d), "p1")
        sizes = (("dy", ["n12", "n5"], "b"), ("dz", ["n2", "n12"], "h"), ("dz", ["n3", "n5"], "h"))
        for kind, refs, value in sizes:
            add_rule(d, resolve(d), "p1", kind, refs, value)
        for rule in [r for r in d.parts["p1"].outline.rules if r.kind == "radius"]:
            set_rule_value(d, resolve(d), "p1", rule.id, "r" if rule.value == "3" else "r + t")
        d.parameters["t"] = t
        settle_outlines(d, resolve(d))
        return d

    def wing(gap: float) -> Document:
        d, cad = doc(), read_cad(EXAMPLES / "wing_section.stp")
        for found in recognise(*cad.sections(cad.planes[0]), gap):
            p = to_part(d, found, "1")
            if not problem(p, {}):               # dialog takový tvar sám odškrtne
                d.parts[p.id] = p
        return d

    def ring() -> Document:
        from sectioner.gui.fem_dialog import cut_plane
        d, found = doc(), cut(read_fem(EXAMPLES / "fuselage_section.bdf"), cut_plane((1, 0, 0), 250.0))
        to_parts(d, found, found.used)
        return d

    def skin() -> Document:
        d = ring()
        net = next(p for p in d.parts.values() if p.net)
        net.net.walls = [w for w in net.net.walls if w.t == "t101"]
        assert net.net.walls
        return doc(net, **d.parameters)

    return {
        "quick": lambda: straps(3), "quick_5": lambda: straps(5), "quick_gap": lambda: straps(3, 0.05),
        "plates": lambda: doc(part("a", "rect", b=60, h=2),
                              part("b", "rect", on("a", "top", "bottom.mid"), b=60, h=2)),
        "one_plate": lambda: doc(part("a", "rect", b=60, h=2)),
        "beam": lambda: doc(part("a", "rect", Placement(ref="bottom.mid"), b=60, h=4),
                            part("w", "rect", on("a", "top", "bottom.mid"), b=2, h=52),
                            part("t", "rect", on("w", "top", "bottom.mid"), b=40, h=4)),
        "angle": lambda: doc(part("a", "angle", Placement(ref="heel"), h=40, b=40, t=4)),
        "holes": holes,
        "channel": lambda: line("50 0\n0 0\n0 100\n50 100", 1),
        "box": lambda: line("0 0\n100 0\n100 60\n0 60\n0 0", 1),
        "slit": lambda: line("0 31\n0 0\n100 0\n100 60\n0 60\n0 32", 1),
        "half_circle": lambda: line("-600 0\narc 600 0 r 600", 1.2),
        "tube": lambda: doc(part("a", "tube", d=402, t=2)),
        "disc": lambda: doc(part("a", "circle", d=20)),
        "bar": lambda: doc(part("a", "rect", b=10, h=30)),
        "stringer": lambda: shipped("stringer.sect"), "stringer_5": lambda: shipped("stringer.sect", t1="5"),
        "tub": lambda: shipped("fuselage_tub.sect"), "tub_2": lambda: shipped("fuselage_tub.sect", t="2"),
        "tub_cell": cell,
        "folded": lambda: folded("2"), "folded_3": lambda: folded("3"),
        "wing": lambda: wing(0.0), "wing_core": lambda: wing(0.06), "ring": ring, "ring_skin": skin,
    }


def numbers(doc) -> dict[str, float]:
    """Výsledky průřezu pod klíči panelu výsledků; co program nespočetl, chybí."""
    from sectioner.calc.area import moments_about, section_properties
    from sectioner.calc.torsion import compute_torsion, torsion_solids
    from sectioner.model.resolve import resolve
    resolved = resolve(doc)
    p, t = section_properties(resolved), compute_torsion(*torsion_solids(resolved))
    assert p is not None, resolved.errors
    out = {k: v for k, v in (*vars(p).items(), *vars(t).items()) if isinstance(v, float)}
    about = moments_about(p, 0, 0)
    out |= {"parts": len(doc.parts), "midline": float(t.midline),
            "Iy0": about[0], "Iz0": about[1], "Iyz0": about[2]}
    for kind in ("touch", "gap", "overlap", "point"):
        out[f"{kind}s"] = sum(c.kind == kind for c in resolved.assembly.contacts)
    return {k: float(f"{v:.9g}") for k, v in out.items()}


def facts() -> dict[str, object]:
    from sectioner.i18n_en import EN
    from sectioner.model.sketch import KINDS
    assert set(KINDS.values()) <= EN.keys()
    return {"labels": sorted({v.rstrip("…") for v in EN.values()}),
            "runs": {name: numbers(make()) for name, make in sections().items()}}


def digest() -> str:
    """Otisk textů a verze programu, bez vlivu konců řádků."""
    from sectioner import __version__
    texts = [__version__, *(p.read_text(encoding="utf-8") for p in sorted(SOURCES.glob("*.typ")))]
    return hashlib.sha256("\0".join(texts).encode()).hexdigest()


# ── obrázky ─────────────────────────────────────────────────────────────────

def take_pictures() -> None:
    """Skutečná okna programu ve světlém motivu, kreslená mimo obrazovku."""
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    os.environ["SECTIONER_CONFIG"] = tempfile.mkdtemp()
    from PySide6.QtCore import QEvent, QPointF, QRect, Qt
    from PySide6.QtGui import QFontDatabase, QMouseEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QWidget

    from sectioner.gui.cad_dialog import CadDialog
    from sectioner.gui.catalog_dialog import CatalogDialog
    from sectioner.gui.fem_dialog import FemDialog
    from sectioner.gui.main_window import MainWindow
    from sectioner.gui.settings import catalog_dir
    from sectioner.io.cad import read_cad
    from sectioner.io.catalog import load_catalog
    from sectioner.io.femfile import read_fem

    app = QApplication([])
    app.setStyle("Fusion")
    for font in ("segoeui", "seguisb", "segoeuib", "seguisym", "consola"):
        QFontDatabase.addApplicationFont(str(Path(os.environ["SYSTEMROOT"], "Fonts", f"{font}.ttf")))
    app.setFont("Segoe UI")

    def settle(seconds: float = 0.25) -> None:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            app.processEvents()
            time.sleep(0.01)

    def save(widget: QWidget, name: str, area: QRect | None = None) -> None:
        picture = widget.grab(area) if area else widget.grab()
        assert picture.save(str(GENERATED / f"{name}.png")), name

    w = MainWindow()
    w.set_look("theme", "light")
    w.resize(1360, 820)
    w.show()
    session = w.session

    def solved() -> None:
        end = time.monotonic() + 60
        while session.torsion is None:
            assert time.monotonic() < end, "krut nedoběhl"
            settle(0.05)
        settle()

    def show(doc, *selected: str) -> None:
        session.reset(doc)
        w.canvas.fit()
        solved()
        session.select(list(selected))
        settle()

    def around(margin: int = 26) -> QRect:
        """Výřez plátna s průřezem."""
        p = session.properties
        a = w.canvas.to_screen((p.cy + p.y_left, p.cz + p.z_top)).toPoint()
        b = w.canvas.to_screen((p.cy + p.y_right, p.cz + p.z_bot)).toPoint()
        return QRect(a, b).adjusted(-margin, -margin, margin, margin).intersected(w.canvas.rect())

    # rychlý průvodce se opravdu proklikne
    def set_dims(**values: object) -> None:
        for key, value in values.items():
            edit = w.parts.card.dims[key].edit
            edit.setFocus()
            edit.selectAll()
            QTest.keyClicks(edit, str(value))
            QTest.keyClick(edit, Qt.Key.Key_Return)
            assert not edit.property("invalid"), key

    def drop(where: tuple[float, float]) -> None:
        w.insert_shape("rect")
        QTest.keyClick(w.canvas, Qt.Key.Key_R)
        for y in (where[0] - 4, where[0]):
            QTest.mouseMove(w.canvas, w.canvas.to_screen((y, where[1])).toPoint())
        QTest.mouseClick(w.canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                         w.canvas.to_screen(where).toPoint())

    session.reset()
    session.change("", lambda d: d.parameters.__setitem__("t1", "3"))
    w.insert_shape("ext_l")
    set_dims(h=40, b=40, tw=4, tf=4)
    set_dims(r1=4)
    w.canvas.fit()
    settle()
    face, middle = session.resolved.parts["p1"].points["web_out.mid"]
    drop((face - 1.8, middle + 0.2))
    set_dims(b=30, h="t1")
    drop((face - 3 - 1.8, middle + 0.2))
    set_dims(b=25, h=2)
    for pid, host in (("p2", "p1"), ("p3", "p2")):
        place = session.document.parts[pid].placement
        assert place.target and place.target.part == host, (pid, place)
        w.session.select([pid])
        settle(0.05)
        card = w.parts.card
        card.datum.setCurrentIndex(card.datum.findData("mid"))
        card.datum.activated.emit(card.datum.currentIndex())
        card.d1.edit.selectAll()
        QTest.keyClicks(card.d1.edit, "0")
        QTest.keyClick(card.d1.edit, Qt.Key.Key_Return)
    w.canvas.fit()
    solved()
    made, wanted = numbers(session.document), numbers(sections()["quick"]())
    for key in ("A", "Iy", "I1", "IT_joined", "IT_separate"):
        assert math.isclose(made[key], wanted[key], rel_tol=1e-6), key
    session.select(["p2"])
    settle()
    save(w, "window_quick")
    save(w.parts.card, "card_strap")
    session.change("", lambda d: setattr(d.parts["p2"].placement, "d2", "0.05"))
    solved()
    session.select([])
    settle()
    save(w, "window_gap")

    # řešené úlohy
    for name in ("beam", "angle", "holes", "channel", "slit", "stringer", "wing", "wing_core", "ring"):
        show(sections()[name]())
        save(w.canvas, f"section_{name}", around())
    show(sections()["tub"](), "p3")
    save(w, "window_tub")
    session.select([])
    settle()
    save(w.canvas, "section_tub", around())

    # profil řízený kótami
    show(sections()["folded"](), "p1")
    w.resize(1700, 1000)
    w.canvas.edit_outline("p1")
    w.canvas.fit()
    settle()
    a, b = (w.canvas.to_screen(p).toPoint() for p in ((0, 30), (50, 0)))
    save(w.canvas, "sketch", QRect(a, b).adjusted(-60, -45, 75, 60).intersected(w.canvas.rect()))
    w.canvas.set_tool()
    w.resize(1360, 820)

    # tažení s přichycením
    session.reset(sections()["quick"]())
    w.canvas.fit()
    session.select(["p3"])
    settle()
    start = session.resolved.parts["p3"].points["centroid"]

    def mouse(kind: QEvent.Type, p: tuple[float, float], button, buttons) -> None:
        q = QPointF(w.canvas.to_screen(p))
        event = QMouseEvent(kind, q, w.canvas.mapToGlobal(q), button, buttons, Qt.KeyboardModifier.NoModifier)
        {QEvent.Type.MouseButtonPress: w.canvas.mousePressEvent, QEvent.Type.MouseMove: w.canvas.mouseMoveEvent,
         QEvent.Type.MouseButtonRelease: w.canvas.mouseReleaseEvent}[kind](event)
    left, none = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton
    mouse(QEvent.Type.MouseButtonPress, start, left, left)
    for i in range(1, 6):
        mouse(QEvent.Type.MouseMove, (start[0], start[1] - i), none, left)
    settle()
    save(w.canvas, "dragging", around(60))
    mouse(QEvent.Type.MouseButtonRelease, (start[0], start[1] - 5), left, none)

    # dialogy
    for name, dialog, size in (
            ("catalogue", CatalogDialog(load_catalog(catalog_dir())[0], w.colors, w), (980, 560)),
            ("cad", CadDialog(read_cad(EXAMPLES / "wing_section.stp"), session.document, {}, w.colors, w),
             (1000, 520)),
            ("cut", FemDialog(read_fem(EXAMPLES / "fuselage_section.bdf"), {}, w.colors, "mm", w), (1000, 680))):
        dialog.resize(*size)
        dialog.show()
        settle()
        save(dialog, name)
        dialog.close()
    show(sections()["stringer"]())
    w.results.setFixedWidth(430)
    settle()
    save(w.results, "results")
    session.history.mark_saved()
    w.close()


# ── sazba ───────────────────────────────────────────────────────────────────

def typeset() -> None:
    import typst

    from sectioner import __version__
    for text, name in MANUALS.items():
        typst.compile(str(SOURCES / f"{text}.typ"), output=str(OUTPUT / name), root=str(ROOT),
                      sys_inputs={"version": __version__}, timestamp=datetime(2026, 12, 30, tzinfo=UTC))
        print(name)
    DIGEST.write_text(digest() + "\n", encoding="utf-8", newline="\n")


def main() -> None:
    GENERATED.mkdir(parents=True, exist_ok=True)
    if "--pictures" in sys.argv:
        take_pictures()
        return
    if "--typeset" not in sys.argv:
        if "--texts" not in sys.argv:
            subprocess.run([sys.executable, __file__, "--pictures"], cwd=ROOT, check=True)
        (GENERATED / "facts.json").write_text(json.dumps(facts(), ensure_ascii=False, indent=1), encoding="utf-8")
    if "--data" not in sys.argv:
        typeset()


if __name__ == "__main__":
    main()
