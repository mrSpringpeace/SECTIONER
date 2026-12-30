"""Spouštěč programu SECTIONER.

    python main.py [soubor.sect | soubor.stp | soubor.igs | soubor.bdf | soubor.inp]
    python main.py --check zpráva.txt       ověří, že sestavený program má všechno, co potřebuje
"""
import multiprocessing
import sys
from pathlib import Path


def main() -> int:
    # Okna se načítají až tady: proces, který počítá krut, si tento soubor načte taky a nepotřebuje je.
    from PySide6.QtCore import QTimer
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication

    from sectioner.gui import crash, selfcheck
    from sectioner.gui.main_window import MainWindow
    app = QApplication(sys.argv)
    app.setApplicationName("SECTIONER")
    app.setStyle("Fusion")
    app.setWindowIcon(QIcon(str(Path(selfcheck.__file__).parent.parent / "data" / "icon.ico")))
    if sys.argv[1:2] == ["--check"]:
        return selfcheck.run(app, Path(sys.argv[2] if len(sys.argv) > 2 else "sectioner-check.txt"))
    crash.install()
    window = MainWindow()
    window.show()
    paths = [a for a in sys.argv[1:] if not a.startswith("-")]
    QTimer.singleShot(0, lambda: window.open_any(Path(paths[0])) if paths else window.canvas.fit())
    return app.exec()


if __name__ == "__main__":
    multiprocessing.freeze_support()             # v EXE tudy začíná i proces, který počítá krut
    sys.exit(main())
