"""Otevřený průřez: jediné místo, přes které okna mění model."""
from __future__ import annotations

from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QTimer, Signal

from ..calc.area import SectionProperties, section_properties
from ..calc.torsion import TorsionResult, torsion_solids
from ..calc.torsion_worker import TorsionWorker
from ..io.sect import load_sect, save_sect
from ..model.document import Document, ModelError
from ..model.history import History
from ..model.nodes import settle_outlines
from ..model.resolve import Resolved, resolve


class Session(QObject):
    changed = Signal()             # model nebo jeho náhled při tažení
    torsion_changed = Signal()
    selection_changed = Signal()
    refused = Signal(str)          # odmítnutá změna a důvod
    picked_changed = Signal()      # výběr uzlů, hran nebo vazby při úpravě obrysu
    rule_edit = Signal(str)        # kóta, jejíž hodnota se má přepsat
    interrupted = Signal()         # model se mění jinudy, rozdělané tažení má skončit

    def __init__(self, worker: Any = None, parent: QObject | None = None):
        super().__init__(parent)
        self.path: Path | None = None
        self.joined_export = True
        self.selection: list[str] = []        # díly a operace v pořadí výběru
        self.piece = 0                        # kus vybrané řady, na který se kliklo; 0 = žádný další
        self.sketching: str | None = None     # díl, jehož uzly se právě upravují
        self.picked: list[str] = []           # vybrané uzly, hrany a středy oblouků
        self.rule: str | None = None          # vybraná kóta nebo vazba
        self.torsion: TorsionResult | None = None
        self._worker = worker if worker is not None else TorsionWorker()
        self._ticket = 0
        self._start = QTimer(self, singleShot=True, interval=150)
        self._start.timeout.connect(self._submit)
        self._poll = QTimer(self, interval=40)
        self._poll.timeout.connect(self._collect)
        self.history = History(Document())
        self._show(self.history.document, resolve(self.history.document))

    # ── stav ────────────────────────────────────────────────────────────────

    @property
    def document(self) -> Document:
        """Zobrazený stav. Jen ke čtení, měnit jde přes :meth:`change`."""
        return self._document

    @property
    def is_previewing(self) -> bool:
        return self._document is not self.history.document

    def _show(self, doc: Document, resolved: Resolved) -> None:
        self._document, self.resolved = doc, resolved
        self.properties: SectionProperties | None = section_properties(
            resolved, full=not self.is_previewing)
        self.torsion = None
        self._ticket += 1
        if self.is_previewing or self.properties is None:
            self._start.stop()
            self._worker.cancel()
        else:
            self._start.start()
        known = [i for i in self.selection if i in doc.parts or i in doc.operations]
        gone = len(known) != len(self.selection)
        self.selection = known
        self.changed.emit()
        if gone:
            self.selection_changed.emit()

    def select(self, items: Iterable[str], piece: int = 0) -> None:
        items = list(dict.fromkeys(items))
        if (items, piece) != (self.selection, self.piece):
            self.selection, self.piece = items, piece
            self.selection_changed.emit()

    def pick(self, refs: Iterable[str], rule: str | None = None) -> None:
        """Vybere prvky upravovaného obrysu, nebo jednu jeho vazbu."""
        now = list(dict.fromkeys(refs))
        if (now, rule) != (self.picked, self.rule):
            self.picked, self.rule = now, rule
            self.picked_changed.emit()

    def sketch(self, part_id: str | None) -> None:
        """Začátek a konec úpravy uzlů."""
        self.sketching, self.picked, self.rule = part_id, [], None
        self.picked_changed.emit()

    @property
    def selected_parts(self) -> list[str]:
        """Vybrané díly; za operaci její díly."""
        return [i for i in self._with_operands() if i in self.document.parts]

    @property
    def selected_operations(self) -> list[str]:
        return [i for i in self._with_operands() if i in self.document.operations]

    def _with_operands(self) -> list[str]:
        """Výběr a všechno pod vybranými operacemi, v pořadí; i u poškozených odkazů skončí."""
        seen: dict[str, None] = {}
        queue = list(self.selection)
        while queue:
            item = queue.pop(0)
            if item not in seen:
                seen[item] = None
                op = self.document.operations.get(item)
                queue[:0] = (op.target, *op.tools) if op else ()
        return list(seen)

    # ── změny ───────────────────────────────────────────────────────────────

    def _tried(self, fn: Callable[[Document], Any]) -> tuple[Document, Resolved, str | None]:
        doc = self.history.copy()
        try:
            fn(doc)
        except (ModelError, ValueError) as e:
            return doc, self.resolved, str(e)
        resolved = resolve(doc)
        before = self._settled().errors
        settle_outlines(doc, resolved)
        fresh = [f"{doc.label(k)}: {v}" if not k.startswith("param:") else v
                 for k, v in resolved.errors.items() if k not in before]
        return doc, resolved, fresh[0] if fresh else None

    def _settled(self) -> Resolved:
        """Vyhodnocený platný stav, i když je zrovna vidět náhled."""
        return self._base if self.is_previewing else self.resolved

    def change(self, label: str, fn: Callable[[Document], Any], merge: str | None = None) -> str | None:
        """Provede úpravu jako jeden krok zpět. Když by přibyla chyba, model nechá být a vrátí důvod."""
        self.settle()
        doc, resolved, error = self._tried(fn)
        if error is not None:
            self.refused.emit(error)
            return error
        if doc != self.history.document:
            self.history.push(label, doc, merge)
            self._show(doc, resolved)
        return None

    def preview(self, fn: Callable[[Document], Any]) -> str | None:
        """Ukáže úpravu bez zápisu do historie, třeba během tažení."""
        base = self._settled()
        doc, resolved, error = self._tried(fn)
        if error is None:
            self._base = base
            self._show(doc, resolved)
        return error

    def commit_preview(self, label: str) -> None:
        if self.is_previewing:
            if self._document != self.history.document:
                self.history.push(label, self._document)
                self._show(self._document, self.resolved)
            else:
                self.cancel_preview()

    def cancel_preview(self) -> None:
        if self.is_previewing:
            self._show(self.history.document, self._base)

    def settle(self) -> None:
        """Ukončí rozdělané tažení nebo vkládání, takže zobrazený stav je ten platný."""
        self.interrupted.emit()
        self.cancel_preview()

    def undo(self) -> None:
        self.settle()
        if self.history.undo():
            self._show(self.history.document, resolve(self.history.document))

    def redo(self) -> None:
        self.settle()
        if self.history.redo():
            self._show(self.history.document, resolve(self.history.document))

    # ── soubory ─────────────────────────────────────────────────────────────

    def reset(self, doc: Document | None = None, path: Path | None = None) -> None:
        self.settle()
        self.history = History(doc or Document())
        self.path = path
        self.selection, self.piece = [], 0
        self._show(self.history.document, resolve(self.history.document))
        self.selection_changed.emit()

    def open(self, path: Path) -> None:
        """Načte soubor; chyby čtení nechá projít volajícímu a otevřený průřez zůstane."""
        self.reset(load_sect(path), path)

    def save(self, path: Path) -> bool:
        """Uloží průřez. Vrátí False, když kvůli chybě v zadání chybí obrys pro BEAMER."""
        self.settle()
        complete = save_sect(path, self.document, self.resolved, self.joined_export)
        self.path = path
        self.history.mark_saved()
        self.changed.emit()
        return complete

    # ── krut ────────────────────────────────────────────────────────────────

    def _submit(self) -> None:
        self._worker.submit(self._ticket, *torsion_solids(self.resolved))
        self._poll.start()

    def _collect(self) -> None:
        done = self._worker.poll()
        if done and done[0] == self._ticket:
            self.torsion = done[1]
            self._poll.stop()
            self.torsion_changed.emit()

    def close(self) -> None:
        self._start.stop()
        self._poll.stop()
        self._worker.close()
