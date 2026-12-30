"""Složka, kam makro z CATIE odkládá vybrané křivky. Otevřený program si soubor sám vyzvedne."""
from __future__ import annotations

import os
import time
from contextlib import suppress
from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QObject, QTimer, Signal
from PySide6.QtWidgets import QApplication

from ..io.cad import SUFFIXES
from .settings import config_dir

MACRO = Path(__file__).parent.parent / "data" / "SECTIONER.CATScript"
FRESH = 15 * 60        # starší soubor po spuštění programu už nikdo nečeká [s]


def inbox_dir() -> Path:
    return config_dir() / "catia"


class Inbox(QObject):
    """Ohlásí každý nový soubor jednou. Když běží víc oken, vezme si ho jen jedno."""
    received = Signal(Path)

    def __init__(self, parent: QObject | None = None):
        super().__init__(parent)
        self._watcher = QFileSystemWatcher(self)
        self._timer = QTimer(self, singleShot=True, interval=300)
        self._timer.timeout.connect(self.look)
        self._watcher.directoryChanged.connect(lambda _: self._timer.start())
        try:
            inbox_dir().mkdir(parents=True, exist_ok=True)
        except OSError:
            return                               # bez složky jen nepůjde předávání z CATIE
        self._watcher.addPath(str(inbox_dir()))
        self._timer.start()

    def _waiting(self) -> list[Path]:
        try:
            files = [p for p in inbox_dir().glob("catia-*") if p.suffix.lower() in SUFFIXES]
            return sorted((p for p in files if time.time() - p.stat().st_mtime < FRESH),
                          key=lambda p: p.stat().st_mtime)
        except OSError:                          # soubor si mezitím vzalo jiné okno
            return []

    def look(self) -> None:
        files = self._waiting()
        if not files:
            return
        if QApplication.activeModalWidget() or QApplication.activePopupWidget():
            self._timer.start(1000)              # počká, až uživatel zavře dialog
            return
        taken = files[-1].with_name(f"taken-{os.getpid()}-{files[-1].name}")
        try:
            files[-1].rename(taken)              # přejmenování se povede jen jednomu oknu
        except OSError:
            return
        try:
            self.received.emit(taken)
        finally:
            for done in (taken, *files[:-1]):    # dřívější nevyzvednutý výběr nahradil ten poslední
                with suppress(OSError):
                    done.unlink()
