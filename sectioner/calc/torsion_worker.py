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
READY = "ready"


def _serve(pipe) -> None:
    try:
        pipe.send(READY)
        while True:
            joined, separate, lang = pipe.recv()
            set_language(lang)
            pipe.send(compute_torsion([shapely.from_wkb(b) for b in joined],
                                      [shapely.from_wkb(b) for b in separate]))
    except (EOFError, OSError, KeyboardInterrupt):
        return


class TorsionWorker:
    """Počítá vždy jen poslední zadaný průřez.

    Zadání se posílá, až proces ohlásí, že čeká. Odeslání tak nikdy nezdrží volajícího.
    """

    def __init__(self, limit: float = 60.0, patience: float = 3.0):
        self.limit = limit          # nejdelší dovolený výpočet [s]
        self.patience = patience    # jak dlouho smí dobíhat výpočet, na který už nikdo nečeká [s]
        self.process: Any = None
        self._pipe: Any = None
        self._ready = False         # proces čeká na zadání
        self._running: Job | None = None
        self._waiting: Job | None = None
        self._since = 0.0

    def submit(self, key: Any, joined: Sequence[Polygon], separate: Sequence[Polygon]) -> None:
        bodies = [[shapely.to_wkb(p) for p in group] for group in (joined, separate)]
        self._waiting = (key, bodies[0], bodies[1], language())
        if self.process is not None and self._running is None and not self.process.is_alive():
            self._stop()
        self._pump()

    @property
    def busy(self) -> bool:
        return self._running is not None or self._waiting is not None

    def cancel(self) -> None:
        """Zapomene zadání; rozběhnutý výpočet doběhne naprázdno."""
        self._waiting = None
        if self._running:
            self._running = (None, *self._running[1:])

    def _launch(self) -> None:
        context = multiprocessing.get_context("spawn")
        self._pipe, other = context.Pipe()
        self.process = context.Process(target=_serve, args=(other,), daemon=True)
        self.process.start()
        other.close()
        self._ready, self._since = False, time.monotonic()

    def _pump(self) -> None:
        """Odešle čekající zadání, když je komu; jinak spustí proces."""
        if self._waiting is None or self._running is not None:
            return
        if self.process is None:
            self._launch()
        elif self._ready:
            job, self._waiting = self._waiting, None
            self._running, self._ready, self._since = job, False, time.monotonic()
            self._pipe.send(job[1:])

    def _stop(self) -> None:
        if self.process is not None:
            self.process.terminate()
            self.process.join(2)
            self._pipe.close()
        self.process = self._pipe = None
        self._ready = False

    def _drop(self, reason: str) -> tuple[Any, TorsionResult] | None:
        """Ukončí proces a místo výsledku vrátí důvod; novější zadání se pošle znovu."""
        self._stop()
        job, self._running = self._running, None
        if job is None:                      # proces se ani nerozběhl
            job, self._waiting = self._waiting, None
        if self._waiting is not None:
            self._pump()
            return None
        return None if job is None or job[0] is None else (job[0], failed(reason))

    def poll(self) -> tuple[Any, TorsionResult] | None:
        """Vrátí hotový výsledek posledního zadání, jinak None. Volá se opakovaně."""
        if not self.busy or self.process is None:
            return None
        elapsed = time.monotonic() - self._since
        try:
            self._pump()
            if self._pipe.poll():
                message = self._pipe.recv()
                self._ready = True
                done, self._running = self._running, None
                self._pump()
                if message == READY or done is None or done[0] is None or self._waiting or self._running:
                    return None
                return done[0], message
            if not self.process.is_alive():
                raise EOFError
        except (EOFError, OSError):
            return self._drop(tr("Výpočet krutu neočekávaně skončil."))
        if elapsed > self.limit:
            return self._drop(tr("Výpočet krutu trval příliš dlouho."))
        stale = self._running and (self._waiting or self._running[0] is None)
        if stale and elapsed > self.patience:
            return self._drop("")
        return None

    def close(self) -> None:
        self._waiting = self._running = None
        self._stop()
