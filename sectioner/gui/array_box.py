"""Zadání řady v panelu dílu: počet, rozteč a výjimky jednotlivých kusů."""
from __future__ import annotations

from collections.abc import Callable

from PySide6.QtWidgets import QCheckBox, QComboBox, QGridLayout, QHBoxLayout, QLabel, QPushButton, QWidget

from ..i18n import tr
from ..model.array import change_piece, detach, explode
from ..model.document import Document, Piece
from .fields import ExprField
from .session import Session


class ArrayBox(QWidget):
    """Řádky řady jednoho dílu. Vybraný kus je společný s plátnem, drží ho ``Session.piece``."""

    def __init__(self, session: Session, part_id: str):
        super().__init__()
        self.session, self.part_id = session, part_id
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setColumnStretch(1, 1)
        self.on_edge = self._part.placement.kind == "edge"
        self.fields: dict[str, ExprField] = {}
        rows = [("count", tr("počet kusů"), tr("kolik se vejde") if self.on_edge else ""),
                ("pitch", tr("rozteč"), tr("rovnoměrně") if self.on_edge else "")]
        rows += [("end", tr("odsazení konce"), "")] if self.on_edge else [("direction", tr("směr °"), "")]
        for key, label, hint in rows:
            field = ExprField(lambda text, key=key: self._set(key, text))
            field.edit.setPlaceholderText(hint)
            self.fields[key] = field
            self._row(label, field)
        self.piece = QComboBox()
        self.piece.activated.connect(lambda _i: session.select([part_id], self.piece.currentData()))
        self._row(tr("kus"), self.piece)
        self.shift = ExprField(lambda text: self._set_piece(shift=text or "0"))
        self._row(tr("posun kusu"), self.shift)
        self.omit = QCheckBox(tr("vynechat kus"))
        self.omit.clicked.connect(lambda on: self._set_piece(omit=on))
        self._grid.addWidget(self.omit, self._grid.rowCount(), 0, 1, 2)
        buttons = QHBoxLayout()
        self.detach = QPushButton(tr("Osamostatnit kus"))
        self.detach.setToolTip(tr("Z kusu udělá samostatný díl na stejném místě."))
        self.detach.clicked.connect(self.detach_piece)
        self.explode = QPushButton(tr("Rozpadnout řadu"))
        self.explode.clicked.connect(self.explode_array)
        buttons.addWidget(self.detach)
        buttons.addWidget(self.explode)
        self._grid.addLayout(buttons, self._grid.rowCount(), 0, 1, 2)
        self.fill()

    def _row(self, label: str, widget: QWidget) -> None:
        row = self._grid.rowCount()
        self._grid.addWidget(QLabel(label), row, 0)
        self._grid.addWidget(widget, row, 1)

    @property
    def _part(self):
        return self.session.document.parts[self.part_id]

    @property
    def numbers(self) -> list[int]:
        """Kusy, kterým jde dát výjimku, i ty vynechané."""
        found = self.session.resolved.spreads.get(self.part_id)
        return sorted({*(found.offsets if found else ()), *map(int, self._part.array.pieces)})

    @property
    def chosen(self) -> int:
        """Kus vybraný na plátně nebo v seznamu; první, dokud se nevybere jiný."""
        numbers = self.numbers
        return self.session.piece if self.session.piece in numbers else numbers[0] if numbers else 0

    def fill(self) -> None:
        array, res = self._part.array, self.session.resolved
        for key, field in self.fields.items():
            field.show_text(getattr(array, key), res.values)
        if self.on_edge:
            host = res.body(self._part.placement.target)
            track = host and host.tracks.get(self._part.placement.target.name)
            self.fields["end"].setEnabled(not (track and track.closed))
        options = []
        for n in self.numbers:
            piece = array.pieces.get(str(n), Piece())
            options.append((tr("{n} – vynechaný", n=n) if piece.omit
                            else tr("{n} – posunutý", n=n) if piece != Piece() else str(n), n))
        if [(self.piece.itemText(i), self.piece.itemData(i)) for i in range(self.piece.count())] != options:
            self.piece.clear()
            for label, n in options:
                self.piece.addItem(label, n)
        n = self.chosen
        self.piece.setCurrentIndex(self.piece.findData(n))
        piece = array.pieces.get(str(n), Piece())
        self.shift.show_text(piece.shift, res.values)
        self.omit.setChecked(piece.omit)
        for widget in (self.piece, self.shift, self.omit):
            widget.setEnabled(bool(n))
        self.detach.setEnabled(bool(n) and not piece.omit)

    def _change(self, label: str, fn: Callable[[Document], object]) -> str | None:
        error = self.session.change(label, fn)
        if error:
            self.fill()
        return error

    def _set(self, key: str, text: str) -> str | None:
        text = text or ("" if key in ("count", "pitch") else "0")
        return self._change(tr("Řada"), lambda d: setattr(d.parts[self.part_id].array, key, text))

    def _set_piece(self, **changes) -> str | None:
        n = self.chosen
        if not n:
            return None
        return self._change(tr("Kus řady"), lambda d: change_piece(d.parts[self.part_id], n, **changes))

    def omit_piece(self) -> None:
        self._set_piece(omit=True)

    def detach_piece(self) -> None:
        n, res, new = self.chosen, self.session.resolved, []
        if n and not self._change(tr("Osamostatnění kusu"), lambda d: new.append(detach(d, res, self.part_id, n))):
            self.session.select(new)

    def explode_array(self) -> None:
        res, ids = self.session.resolved, []
        if not self._change(tr("Rozpad řady"), lambda d: ids.extend(explode(d, res, self.part_id))):
            self.session.select(ids)
