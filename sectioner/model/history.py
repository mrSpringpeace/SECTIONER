"""Historie změn. Drží celé kopie dokumentu, které jsou malé a nejde na nich nic pokazit."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass

from .document import Document


@dataclass
class _State:
    document: Document
    label: str = ""
    merge: str | None = None


class History:
    def __init__(self, document: Document, limit: int = 200):
        self._states = [_State(document)]
        self._at = 0
        self._limit = limit
        self._saved: Document | None = document

    @property
    def document(self) -> Document:
        """Platný stav. Nesmí se měnit přímo, úpravy patří do ``copy()`` a ``push()``."""
        return self._states[self._at].document

    def copy(self) -> Document:
        return deepcopy(self.document)

    def push(self, label: str, document: Document, merge: str | None = None) -> None:
        """Přidá nový stav. Změny se stejným ``merge`` hned po sobě tvoří jeden krok zpět."""
        del self._states[self._at + 1:]
        top = self._states[-1]
        if merge and top.merge == merge and self._at and top.document is not self._saved:
            top.document = document
            return
        self._states.append(_State(document, label, merge))
        del self._states[:-self._limit - 1]
        self._at = len(self._states) - 1

    @property
    def can_undo(self) -> bool:
        return self._at > 0

    @property
    def can_redo(self) -> bool:
        return self._at < len(self._states) - 1

    @property
    def undo_label(self) -> str:
        return self._states[self._at].label if self.can_undo else ""

    @property
    def redo_label(self) -> str:
        return self._states[self._at + 1].label if self.can_redo else ""

    def undo(self) -> str | None:
        """Vrátí se o krok a vrátí jeho popis, nebo None, když už není kam."""
        if not self.can_undo:
            return None
        label = self.undo_label
        self._at -= 1
        return label

    def redo(self) -> str | None:
        if not self.can_redo:
            return None
        self._at += 1
        return self.undo_label

    @property
    def is_dirty(self) -> bool:
        return self.document is not self._saved

    def mark_saved(self) -> None:
        self._saved = self.document
