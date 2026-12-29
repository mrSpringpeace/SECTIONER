"""Výběr profilu z katalogu norem a vlastních položek."""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..i18n import tr
from ..io.catalog import UNITS, CatalogItem
from ..model.shapes import SHAPES, build_shape
from .icons import region_path
from .results_panel import number


def _built(item: CatalogItem):
    return build_shape(item.kind, {k: v * UNITS[item.unit] for k, v in item.dims.items()})


class Preview(QWidget):
    def __init__(self, colors: dict):
        super().__init__()
        self.colors = colors
        self.item: CatalogItem | None = None
        self.setMinimumSize(260, 240)

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(self.colors["canvas"]))
        if self.item is None:
            return
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(QColor(self.colors["part_line"]), 1.2))
        painter.setBrush(QColor(self.colors["part"]))
        painter.drawPath(region_path(_built(self.item).region, QRectF(self.rect()).adjusted(24, 24, -24, -24)))


class CatalogDialog(QDialog):
    def __init__(self, items: list[CatalogItem], colors: dict, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle(tr("Katalog profilů"))
        self.resize(960, 600)
        self.items = items
        self.search = QLineEdit(placeholderText=tr("Hledat označení nebo rozměr, třeba 1003 nebo 25.4"))
        self.search.setClearButtonEnabled(True)
        self.standard = QComboBox()
        self.standard.addItem(tr("Všechny"), "")
        for name in dict.fromkeys(i.standard for i in items):
            kinds = dict.fromkeys(tr(SHAPES[i.kind].label) for i in items if i.standard == name)
            self.standard.addItem(f"{name} – {', '.join(kinds)}", name)
        top = QHBoxLayout()
        top.addWidget(self.search, 1)
        top.addWidget(self.standard)

        self.table = QTreeWidget(columnCount=4)
        self.table.setHeaderLabels([tr("označení"), tr("tvar"), tr("rozměry [mm]"), "A [mm²]"])
        self.table.setRootIsDecorated(False)
        self.table.setUniformRowHeights(True)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.header().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self._rows: list[tuple[QTreeWidgetItem, CatalogItem, str]] = []
        for item in items:
            dims = "  ".join(f"{k} {float(v):.4g}" for k, v in item.dims_mm().items())
            area = number(_built(item).moments.A, 4)
            row = QTreeWidgetItem([item.code, tr(SHAPES[item.kind].label), dims, area])
            row.setTextAlignment(3, Qt.AlignmentFlag.AlignRight)
            self.table.addTopLevelItem(row)
            self._rows.append((row, item, f"{item.standard} {item.code} {dims}".lower()))
        self.table.header().setStretchLastSection(False)
        for column in (0, 1, 3):
            self.table.resizeColumnToContents(column)
        self.table.setMinimumWidth(620)

        self.preview = Preview(colors)
        self.about = QLabel(objectName="hint")
        self.about.setWordWrap(True)
        side = QVBoxLayout()
        side.addWidget(self.preview, 1)
        side.addWidget(self.about)
        middle = QHBoxLayout()
        middle.addWidget(self.table, 3)
        middle.addLayout(side, 1)

        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                        | QDialogButtonBox.StandardButton.Cancel)
        self.insert = self.buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.insert.setText(tr("Vložit"))
        self.buttons.button(QDialogButtonBox.StandardButton.Cancel).setText(tr("Zrušit"))
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        box = QVBoxLayout(self)
        box.addLayout(top)
        box.addLayout(middle, 1)
        box.addWidget(self.buttons)
        self.search.textChanged.connect(self._filter)
        self.standard.currentIndexChanged.connect(self._filter)
        self.table.currentItemChanged.connect(self._show)
        self.table.itemDoubleClicked.connect(lambda *_: self.accept())
        self._filter()
        self.search.setFocus()

    @property
    def chosen(self) -> CatalogItem | None:
        row = self.table.currentItem()
        return next((item for r, item, _ in self._rows if r is row and not r.isHidden()), None)

    def _filter(self) -> None:
        words = self.search.text().lower().replace(",", ".").split()
        standard = self.standard.currentData()
        first = None
        for row, item, text in self._rows:
            fits = (not standard or item.standard == standard) and all(w in text for w in words)
            row.setHidden(not fits)
            if fits and first is None:
                first = row
        current = self.table.currentItem()
        if current is None or current.isHidden():
            self.table.setCurrentItem(first)
        self._show()

    def _show(self, *_args) -> None:
        item = self.chosen
        self.preview.item = item
        self.preview.update()
        self.insert.setEnabled(item is not None)
        text = ""
        if item:
            text = f"{item.standard}  {item.code}"
            if item.note:
                text += "\n" + tr("Poznámka: {note}", note=item.note)
        self.about.setText(text)
