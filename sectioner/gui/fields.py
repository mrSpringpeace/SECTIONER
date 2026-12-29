"""Vstupní pole, která přijímají výrazy."""
from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent, QKeySequence
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QWidget

from ..model.expr import ExprError, evaluate, format_number, is_plain_number


def mark_invalid(field: QWidget, message: str | None) -> None:
    """Orámuje pole a vysvětlí chybu v bublině; ``None`` označení zruší."""
    field.setProperty("invalid", bool(message))
    field.setToolTip(message or "")
    field.style().unpolish(field)
    field.style().polish(field)


class CommitField(QLineEdit):
    """Změnu potvrdí Enter nebo opuštění pole. Odmítnutý text zůstane označený k opravě."""

    def __init__(self, commit: Callable[[str], str | None], parent: QWidget | None = None):
        super().__init__(parent)
        self._commit = commit
        self._shown = ""                     # hodnota v modelu
        self._rejected = False
        self._busy = False
        self.is_retired = False
        self.editingFinished.connect(self.submit)

    @property
    def is_pending(self) -> bool:
        """V poli je něco jiného než v modelu."""
        return self.text().strip() != self._shown.strip()

    @property
    def is_rejected(self) -> bool:
        """V poli je text, který model nepřijal."""
        return self._rejected and self.is_pending

    def show_text(self, text: str) -> None:
        """Ukáže hodnotu z modelu. Rozepsaný text nechá být, dokud se hodnota pod ním nezmění."""
        if text != self._shown or not (self.is_pending or self._busy):
            self._force(text)

    def _force(self, text: str) -> None:
        self._shown, self._rejected = text, False
        if self.text() != text:
            self.setText(text)
            self.setCursorPosition(0)
        mark_invalid(self, None)

    def revert(self) -> None:
        self._force(self._shown)

    def submit(self) -> None:
        if self._busy or self.is_retired:
            return
        if not self.is_pending:
            if self._rejected:
                self.revert()
            return
        self._busy = True                    # model během změny pole sám překresluje
        try:
            error = self._commit(self.text().strip())
        finally:
            self._busy = False
        if error:
            self._rejected = True
            mark_invalid(self, error)
        elif self.is_pending:
            self.revert()                    # model hodnotu upravil na tu, kterou už měl

    def retire(self) -> None:
        """Pole nahrazené jiným už nesmí nic zapsat, ani když při mizení ztratí kurzor."""
        self.is_retired = True
        self.blockSignals(True)

    def event(self, e: QEvent) -> bool:
        """Zpět a Znovu patří poli jen při psaní, jinak celému průřezu."""
        if e.type() == QEvent.Type.ShortcutOverride and not self.is_pending and (
                e.matches(QKeySequence.StandardKey.Undo)
                or e.matches(QKeySequence.StandardKey.Redo) and not self.isRedoAvailable()):
            e.ignore()
            return False
        return super().event(e)

    def keyPressEvent(self, e: QKeyEvent) -> None:
        if e.key() == Qt.Key.Key_Escape:
            self.revert()
            self.selectAll()
            return
        super().keyPressEvent(e)


class ExprField(QWidget):
    """Pole s výrazem; vedle něj je vidět vypočtená hodnota."""

    def __init__(self, commit: Callable[[str], str | None], parent: QWidget | None = None):
        super().__init__(parent)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        self.edit = CommitField(commit)
        self.edit.setMinimumWidth(70)
        self.value = QLabel(objectName="value")
        self.value.hide()
        row.addWidget(self.edit, 1)
        row.addWidget(self.value)
        self.setFocusProxy(self.edit)

    def show_text(self, text: str, values: dict[str, float]) -> None:
        self.edit.show_text(text)
        result = ""
        if text.strip() and not is_plain_number(text):
            try:
                result = f"= {format_number(round(evaluate(text, values), 6))}"
            except ExprError as e:
                if not self.edit.is_pending:
                    mark_invalid(self.edit, str(e))
        self.value.setText(result)
        self.value.setVisible(bool(result))
