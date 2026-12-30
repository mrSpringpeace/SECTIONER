"""Kontrola sestaveného programu: ``SECTIONER.exe --check zpráva.txt``.

Projde místa, která se při sestavení nejsnáz rozbijí: data, manuál, výpočet krutu ve vlastním procesu a import.
"""
from __future__ import annotations

import os
import tempfile
import time
import traceback
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray
from PySide6.QtGui import QImageReader
from PySide6.QtWidgets import QApplication

from .. import __version__

MESH = """BEGIN BULK
GRID,1,,0.,0.,0.
GRID,2,,10.,0.,0.
GRID,3,,10.,50.,0.
GRID,4,,0.,50.,0.
CQUAD4,1,7,1,2,3,4
PSHELL,7,1,2.
MAT1,1,70000.,,.3
ENDDATA
"""


def _wait(app: QApplication, ready: Callable[[], bool], limit: float) -> bool:
    end = time.monotonic() + limit
    while not ready() and time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)
    return ready()


def _steps(app: QApplication) -> dict[str, Callable[[], object]]:
    from ..io.cad import read_cad
    from ..io.catalog import load_catalog
    from ..io.femfile import read_fem
    from ..model.document import Part, Placement
    from ..model.femcut import cut
    from .fem_dialog import cut_plane
    from .inbox import MACRO
    from .main_window import EXAMPLE_DIR, EXAMPLES, MainWindow
    from .manual import FOLDER, ManualWindow
    window = MainWindow()
    session = window.session

    def section() -> str:
        part = Part("p1", "a", "rect", {"b": "60", "h": "4"}, Placement())
        assert session.change("", lambda d: d.parts.__setitem__("p1", part)) is None
        assert abs(session.properties.A - 240) < 1e-9
        assert _wait(app, lambda: session.torsion is not None, 90), "no answer from the torsion process"
        assert abs(session.torsion.IT_joined / 1226.3 - 1) < 0.01, session.torsion
        return f"IT {session.torsion.IT_joined:.1f}"

    def step() -> str:
        from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
        from OCP.gp import gp_Pnt
        from OCP.STEPControl import STEPControl_StepModelType, STEPControl_Writer
        with tempfile.TemporaryDirectory() as folder:
            writer = STEPControl_Writer()
            corners = [(0, 0, 0), (0, 9, 0), (0, 9, 5)]
            for p, q in zip(corners, corners[1:] + corners[:1], strict=True):
                writer.Transfer(BRepBuilderAPI_MakeEdge(gp_Pnt(*p), gp_Pnt(*q)).Edge(),
                                STEPControl_StepModelType.STEPControl_AsIs)
            file = Path(folder) / "a.stp"
            writer.Write(str(file))
            cad = read_cad(file)
        assert len(cad.planes) == 1
        return "1 plane"

    def mesh() -> str:
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder) / "a.bdf"
            file.write_text(MESH, encoding="ascii")
            found = cut(read_fem(file), cut_plane((1.0, 0.0, 0.0), 5.0))
        assert len(found.walls) == 1
        return "1 wall"

    def look() -> str:
        assert not window.grab().isNull() and window.windowIcon().availableSizes()
        manual = ManualWindow(window)
        assert manual.contents.count() > 10 and not manual.grab().isNull()
        assert all(QImageReader(str(p)).canRead() for p in FOLDER.glob("*/*.png"))
        buffer = QBuffer(QByteArray(MACRO.read_bytes()))
        assert buffer.size() > 1000
        return f"{manual.contents.count()} chapters"

    def examples() -> str:
        for name in EXAMPLES:
            if name.endswith(".sect"):
                session.history.mark_saved()
                assert window.open_example(EXAMPLE_DIR / name) and session.properties, name
        assert read_cad(EXAMPLE_DIR / "wing_section.stp").planes
        assert read_fem(EXAMPLE_DIR / "fuselage_section.bdf").shells
        return f"{len(EXAMPLES)} files"

    def close() -> str:
        session.history.mark_saved()
        window.close()
        return "closed"
    return {
        "section and torsion": section, "STEP": step, "Nastran": mesh,
        "catalogue": lambda: f"{len(load_catalog()[0])} profiles",
        "window and manual": look, "examples": examples, "close": close}


def run(app: QApplication, report: Path) -> int:
    """Projde kroky s prázdným nastavením a zapíše zprávu; vrátí 0, když je všechno v pořádku."""
    lines, bad = [f"SECTIONER {__version__}"], 0
    folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    os.environ["SECTIONER_CONFIG"] = folder.name
    try:
        for name, step in _steps(app).items():
            start = time.perf_counter()
            try:
                lines.append(f"ok      {name}: {step()}  ({time.perf_counter() - start:.2f} s)")
            except Exception:
                bad += 1
                lines.append(f"FAILED  {name}\n{traceback.format_exc()}")
    except Exception:
        bad += 1
        lines.append(traceback.format_exc())
    folder.cleanup()
    report.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return 1 if bad else 0
