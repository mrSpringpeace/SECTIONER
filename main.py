"""Spouštěč programu SECTIONER.

    python main.py [soubor.sect | soubor.stp | soubor.igs]
"""
import sys
from pathlib import Path


def main() -> int:
    # Okna se načítají až tady: proces, který počítá krut, si tento soubor načte taky a nepotřebuje je.
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication

    from sectioner.gui.main_window import MainWindow
    app = QApplication(sys.argv)
    app.setApplicationName("SECTIONER")
    app.setStyle("Fusion")
    window = MainWindow()
    window.show()
    paths = [a for a in sys.argv[1:] if not a.startswith("-")]
    QTimer.singleShot(0, lambda: window.open_any(Path(paths[0])) if paths else window.canvas.fit())
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
