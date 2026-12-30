"""Společný základ panelů s vlastnostmi vybrané položky: řádky, seznamy a ukazovátka."""
from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QComboBox, QGridLayout, QLabel, QToolButton, QWidget

from ..model.document import GeomRef
from .icons import action_icon


class Card(QWidget):
    """Mřížka popisek – pole – tlačítko. Řádky se přidávají do ``_grid`` od řádku ``_row``."""
    pick_requested = Signal(str, bool, object)     # položka, vlastní bod?, co s ukázaným místem

    def __init__(self, colors: Callable[[], dict]):
        super().__init__()
        self._colors = colors
        self._grid: QGridLayout
        self._row = 0

    @property
    def item(self) -> str | None:
        """Díl nebo operace, které panel patří."""
        raise NotImplementedError

    def _title(self, text: str) -> QLabel:
        label = QLabel(text, objectName="groupTitle")
        self._grid.addWidget(label, self._row, 0, 1, 3)
        self._row += 1
        return label

    def _add(self, label: str, widget: QWidget, extra: QWidget | None = None) -> None:
        self._grid.addWidget(QLabel(label), self._row, 0)
        self._grid.addWidget(widget, self._row, 1, 1, 1 if extra else 2)
        if extra:
            self._grid.addWidget(extra, self._row, 2)
        self._row += 1

    def _add_wide(self, widget: QWidget) -> None:
        self._grid.addWidget(widget, self._row, 0, 1, 3)
        self._row += 1

    def _pick_button(self, own: bool, tip: str, done: Callable[[GeomRef, bool], None]) -> QToolButton:
        button = QToolButton()
        button.setIcon(action_icon("pick", self._colors(), 16))
        button.setToolTip(tip)
        button.clicked.connect(lambda: self.pick_requested.emit(self.item, own, done))
        return button

    def _combo(self, chosen: Callable[[str], None]) -> QComboBox:
        box = QComboBox()
        box.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        box.setMinimumContentsLength(8)
        box.activated.connect(lambda _i: chosen(box.currentData()))
        return box

    @staticmethod
    def _options(box: QComboBox, options: list[tuple[str, str]], chosen: str) -> None:
        if [(box.itemText(i), box.itemData(i)) for i in range(box.count())] != options:
            box.clear()
            for label, key in options:
                box.addItem(label, key)
        box.setCurrentIndex(box.findData(chosen))
