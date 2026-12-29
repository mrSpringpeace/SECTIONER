"""Výpočet krutu v odděleném procesu, aby nezdržoval okna a dal se kdykoli ukončit."""
from __future__ import annotations

import multiprocessing
import time
from collections.abc import Sequence
from typing import Any

import shapely
from shapely.geometry import Polygon

from ..i18n import language, set_language, tr
from .torsion import TorsionResult, compute_torsion, failed

Job = tuple[Any, list[bytes], list[bytes], str]


def _serve(pipe) -> None:
    while True:
        try:
            joined, separate, lang = pipe.recv()
            set_language(lang)
            pipe.send(compute_torsion([shapely.from_wkb(b) for b in joined],
                                      [shapely.from_wkb(b) for b in separate]))
        except (EOFError, OSError, KeyboardInterrupt):
            return


class TorsionWorker:
    """Počítá vždy jen poslední zadaný průřez."""

    def __init__(self, limit: float = 60.0, patience: float = 3.0):
        self.limit = limit          # nejdelší dovolený výpočet [s]
        self.patience = patience    # jak dlouho smí dobíhat výpočet, na který už nikdo nečeká [s]
        self.process: Any = None
        self._pipe: Any = None
        self._running: Job | None = None
        self._waiting: Job | None = None
        self._since = 0.0

    def submit(self, key: Any, joined: Sequence[Polygon], separate: Sequence[Polygon]) -> None:
        bodies = [[shapely.to_wkb(p) for p in group] for group in (joined, separate)]
        self._waiting = (key, bodies[0], bodies[1], language())
        if self._running is None:
            self._start()

    @property
    def busy(self) -> bool:
        return self._running is not None or self._waiting is not None

    def cancel(self) -> None:
        """Zapomene zadání; rozběhnutý výpočet doběhne naprázdno."""
        self._waiting = None
        if self._running:
            self._running = (None, *self._running[1:])

    def _start(self) -> None:
        job, self._waiting = self._waiting, None
        if job is None:
            return
        if self.process is None or not self.process.is_alive():
            context = multiprocessing.get_context("spawn")
            self._pipe, other = context.Pipe()
            self.process = context.Process(target=_serve, args=(other,), daemon=True)
            self.process.start()
            other.close()
        self._pipe.send(job[1:])
        self._running, self._since = job, time.monotonic()

    def _stop(self) -> None:
        if self.process is not None:
            self.process.terminate()
            self.process.join(2)
            self._pipe.close()
        self.process = self._pipe = None

    def poll(self) -> tuple[Any, TorsionResult] | None:
        """Vrátí hotový výsledek posledního zadání, jinak None. Volá se opakovaně."""
        if self._running is None:
            return None
        key, result = self._running[0], None
        elapsed = time.monotonic() - self._since
        try:
            if self._pipe.poll():
                result = self._pipe.recv()
            elif not self.process.is_alive():
                raise EOFError
        except (EOFError, OSError):
            self._stop()
            result = failed(tr("Výpočet krutu neočekávaně skončil."))
        if result is None and elapsed > self.limit:
            self._stop()
            result = failed(tr("Výpočet krutu trval příliš dlouho."))
        if result is None and elapsed > self.patience and (self._waiting or key is None):
            self._stop()
            self._running = None
            self._start()
            return None
        if result is None:
            return None
        self._running = None
        if self._waiting is not None:
            self._start()
            return None
        return None if key is None else (key, result)

    def close(self) -> None:
        self._waiting = self._running = None
        self._stop()
