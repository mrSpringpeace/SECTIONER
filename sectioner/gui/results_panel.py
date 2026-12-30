"""Vypočtené veličiny, momenty k vlastní ose a upozornění."""
from __future__ import annotations

from PySide6.QtCore import QLocale, Qt
from PySide6.QtWidgets import (
    QApplication,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from ..calc.area import moments_about
from ..i18n import tr
from ..model.document import part_of
from ..model.expr import ExprError, evaluate
from .fields import CommitField, mark_invalid
from .session import Session

# skupina → (klíč veličiny, značka, popis, jednotka); popisy se překládají při zobrazení
GROUPS: list[tuple[str, list[tuple[str, str, str, str]]]] = [
    ("Plocha a těžiště", [
        ("A", "A", "plocha", "mm²"), ("cy", "yT", "těžiště", "mm"), ("cz", "zT", "těžiště", "mm"),
        ("perimeter", "o", "obvod", "mm")]),
    ("Momenty k těžišti", [
        ("Iy", "Iy", "moment setrvačnosti", "mm⁴"), ("Iz", "Iz", "moment setrvačnosti", "mm⁴"),
        ("Iyz", "Iyz", "deviační moment", "mm⁴"), ("Ip", "Ip", "polární moment", "mm⁴"),
        ("iy", "iy", "poloměr setrvačnosti", "mm"), ("iz", "iz", "poloměr setrvačnosti", "mm")]),
    ("Hlavní osy", [
        ("I1", "I1", "největší moment", "mm⁴"), ("I2", "I2", "nejmenší moment", "mm⁴"),
        ("alpha", "α", "natočení osy 1 od osy y", "°"),
        ("i1", "i1", "poloměr setrvačnosti", "mm"), ("i2", "i2", "poloměr setrvačnosti", "mm")]),
    ("Krut a smyk", [
        ("IT_joined", "IT", "díly spojené v celek", "mm⁴"), ("IT_separate", "ΣIT", "díly nespojené", "mm⁴"),
        ("Iw", "Iω", "výsečový moment", "mm⁶"), ("y_sc", "yS", "střed smyku", "mm"),
        ("z_sc", "zS", "střed smyku", "mm"), ("Asy", "Asy", "smyková plocha", "mm²"),
        ("Asz", "Asz", "smyková plocha", "mm²")]),
    ("Pružné moduly", [
        ("Wy_top", "Wy,h", "horní vlákno", "mm³"), ("Wy_bot", "Wy,d", "dolní vlákno", "mm³"),
        ("Wz_left", "Wz,l", "levé vlákno", "mm³"), ("Wz_right", "Wz,p", "pravé vlákno", "mm³"),
        ("W1_pos", "W1+", "vlákno ve směru osy 2", "mm³"), ("W1_neg", "W1−", "opačné vlákno", "mm³"),
        ("W2_pos", "W2+", "vlákno ve směru osy 1", "mm³"), ("W2_neg", "W2−", "opačné vlákno", "mm³")]),
    ("Krajní vlákna od těžiště", [
        ("z_top", "zh", "nahoře", "mm"), ("z_bot", "zd", "dole", "mm"),
        ("y_left", "yl", "vlevo", "mm"), ("y_right", "yp", "vpravo", "mm")]),
    ("Plastické veličiny", [
        ("Wpl_y", "Wpl,y", "plastický modul", "mm³"), ("Wpl_z", "Wpl,z", "plastický modul", "mm³"),
        ("Sy_max", "Sy", "největší statický moment", "mm³"),
        ("Sz_max", "Sz", "největší statický moment", "mm³")]),
]
CUSTOM = "K vlastní ose"
CUSTOM_ROWS = [("Iy", "Iy'", "moment setrvačnosti", "mm⁴"), ("Iz", "Iz'", "moment setrvačnosti", "mm⁴"),
               ("Iyz", "Iyz'", "deviační moment", "mm⁴")]
TIPS = {
    "IT_joined": "Díly, které se dotýkají, působí jako jeden celek.",
    "IT_separate": "Součet za díly, které se jen dotýkají. Překryté díly se počítají jako jeden.",
    "Sy_max": "Statický moment plochy nad osou y v těžišti.",
    "Sz_max": "Statický moment plochy vedle osy z v těžišti."}
_TORSION = {row[0] for row in GROUPS[3][1]}


def source_texts() -> list[str]:
    return [CUSTOM, *TIPS.values(), *(g for g, _ in GROUPS), *(row[2] for _, rows in GROUPS for row in rows)]


def number(value: float, digits: int = 6) -> str:
    """Číslo na daný počet platných míst; šum u nuly se nevypisuje."""
    if abs(value) < 5e-10:
        return "0"
    text = f"{value:.{digits}g}"
    if "e" in text and abs(value) >= 1:
        text = f"{value:.0f}" if abs(value) < 1e15 else text
    return text.replace("-", "−")


class ResultsPanel(QWidget):
    def __init__(self, session: Session, parent: QWidget | None = None):
        super().__init__(parent)
        self.session = session
        box = QVBoxLayout(self)
        box.setContentsMargins(8, 6, 8, 8)
        head = QHBoxLayout()
        head.addWidget(QLabel(tr("Výsledky"), objectName="groupTitle"), 1)
        copy = QPushButton(tr("Kopírovat"))
        copy.setToolTip(tr("Zkopíruje tabulku do schránky, třeba pro Excel."))
        copy.clicked.connect(self.copy_table)
        head.addWidget(copy)
        box.addLayout(head)

        self.table = QTreeWidget(columnCount=4)
        self.table.setHeaderHidden(True)
        self.table.setRootIsDecorated(True)
        self.table.setIndentation(12)
        self.table.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        header = self.table.header()
        header.setStretchLastSection(False)
        for i in range(4):
            header.setSectionResizeMode(i, QHeaderView.ResizeMode.Stretch if i == 1
                                        else QHeaderView.ResizeMode.ResizeToContents)
        self.rows: dict[str, QTreeWidgetItem] = {}
        for title, rows in GROUPS:
            self._group(title, [(key, *rest) for key, *rest in rows])
        self._torsion_title = self.table.topLevelItem(3)
        self._group(CUSTOM, [(f"own_{key}", *rest) for key, *rest in CUSTOM_ROWS])
        box.addWidget(self.table, 1)

        axis = QHBoxLayout()
        self.axis = {"y": "0", "z": "0", "angle": "0"}          # výrazy, počítají se při každé změně
        self.axis_fields: dict[str, CommitField] = {}
        axis.addWidget(QLabel(tr("Vlastní osa")))
        for key, label in (("y", "y"), ("z", "z"), ("angle", "∠ °")):
            field = CommitField(lambda text, key=key: self._set_axis(key, text))
            field.show_text("0")
            field.setMinimumWidth(40)
            self.axis_fields[key] = field
            axis.addWidget(QLabel(label))
            axis.addWidget(field, 1)
        box.addLayout(axis)

        self.warnings = QWidget()
        self._warning_rows = QFormLayout(self.warnings)
        self._warning_rows.setContentsMargins(0, 4, 0, 0)
        box.addWidget(self.warnings)
        self._warned: object = None
        session.changed.connect(self.refresh)
        session.torsion_changed.connect(self._show_torsion)
        self.refresh()

    def _group(self, title: str, rows: list[tuple[str, ...]]) -> None:
        group = QTreeWidgetItem([tr(title)])
        font = group.font(0)
        font.setBold(True)
        group.setFont(0, font)
        self.table.addTopLevelItem(group)
        group.setFirstColumnSpanned(True)
        group.setExpanded(True)
        for key, symbol, text, unit in rows:
            item = QTreeWidgetItem([symbol, tr(text), "", unit])
            item.setTextAlignment(2, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            group.addChild(item)
            self.rows[key] = item

    def _set(self, key: str, text: str, tip: str = "") -> None:
        row = self.rows[key]
        tip = tip or (tr(TIPS[key]) if key in TIPS else "")
        if row.text(2) != text:
            row.setText(2, text)
        if row.toolTip(2) != tip:
            row.setToolTip(1, tip)
            row.setToolTip(2, tip)

    def value(self, key: str) -> str:
        return self.rows[key].text(2)

    def refresh(self) -> None:
        p = self.session.properties
        for _, rows in GROUPS:
            for key, *_ in rows:
                if key in _TORSION:
                    continue
                value = getattr(p, key) if p else None
                if value is None:
                    self._set(key, tr("libovolné") if p and key == "alpha" else "…" if p else "–")
                else:
                    self._set(key, number(value))
        self._show_axis()
        self._show_torsion()
        self._show_warnings()

    def _show_torsion(self) -> None:
        p, t = self.session.properties, self.session.torsion
        title = tr(GROUPS[3][0]) + (f" ({tr('střednicový výpočet')})" if t and t.midline else "")
        if self._torsion_title.text(0) != title:
            self._torsion_title.setText(0, title)
            self._torsion_title.setToolTip(0, tr(
                "Tenkostěnný průřez se počítá po střednicích stěn, bez materiálu v koutech.")
                if t and t.midline else "")
        for key in _TORSION:
            value = getattr(t, key) if t else None
            if p is None:
                self._set(key, "–")
            elif t is None:
                self._set(key, tr("počítám…"))
            elif value is None:
                self._set(key, tr("nespočteno"), t.reasons.get(key, ""))
            else:
                self._set(key, number(value, 5))

    def _set_axis(self, key: str, text: str) -> str | None:
        try:
            evaluate(text or "0", self.session.resolved.values)
        except ExprError as e:
            return str(e)
        self.axis[key] = text or "0"
        self.axis_fields[key].show_text(self.axis[key])
        self._show_axis()
        return None

    def _show_axis(self) -> None:
        p = self.session.properties
        place: dict[str, float] = {}
        for key, text in self.axis.items():
            field = self.axis_fields.get(key)
            try:
                place[key] = evaluate(text, self.session.resolved.values)
                if field and field.property("invalid") and not field.is_rejected:
                    mark_invalid(field, None)
            except ExprError as e:
                if field:
                    mark_invalid(field, str(e))
        values = moments_about(p, *place.values()) if p and len(place) == 3 else None
        for i, (key, *_) in enumerate(CUSTOM_ROWS):
            self._set(f"own_{key}", number(values[i]) if values else "–")

    def _show_warnings(self) -> None:
        asm, doc = self.session.resolved.assembly, self.session.document
        found: list[tuple[str, tuple[str, ...], bool]] = []
        alike: dict[tuple, list] = {}                    # stejný dotyk všech kusů řady je jeden řádek
        for c in asm.warnings:
            alike.setdefault((frozenset((part_of(c.a), part_of(c.b))), c.kind), []).append(c)
        for same in alike.values():
            c = max(same, key=lambda c: c.size)
            many = len(same) > 1
            a, b = (part_of(c.a), part_of(c.b)) if many else (c.a, c.b)
            names = f"{doc.label(a)} – {doc.label(b)}" + (f" ({len(same)}×)" if many else "")
            text = {"gap": tr("mezera {size} mm", size=number(c.size, 3)),
                    "overlap": tr("překryv {size} mm²", size=number(c.size, 3)),
                    "point": tr("dotyk jen v bodě, díly nejsou spojené")}[c.kind]
            if c.kind == "overlap" and (asm.summed(c.a) or asm.summed(c.b)):
                text += ", " + tr("započítal se dvakrát")
            found.append((f"{names}: {text}", (part_of(c.a), part_of(c.b)), True))
        found += [(tr("{name}: v místě kotvy už není materiál", name=doc.label(pid)), (part_of(pid),), False)
                  for pid in asm.unsupported]
        found += [(tr("{name}: na dráhu se nevešlo kusů: {n}", name=doc.label(pid), n=s.missing), (pid,), False)
                  for pid, s in self.session.resolved.spreads.items() if s.missing]
        if found == self._warned:
            return
        self._warned = found
        while self._warning_rows.rowCount():
            self._warning_rows.removeRow(0)
        for text, items, can_accept in found[:8]:
            label = QPushButton(text)
            label.setFlat(True)
            label.setStyleSheet("text-align: left;")
            label.clicked.connect(lambda _=False, items=items: self.session.select(items))
            if can_accept:
                accept = QPushButton(tr("Je to záměr"))
                accept.clicked.connect(lambda _=False, items=items: self.accept_contact(items))
                self._warning_rows.addRow(label, accept)
            else:
                self._warning_rows.addRow(label)
        if len(found) > 8:
            self._warning_rows.addRow(QLabel(tr("… a dalších {n}", n=len(found) - 8)))
        self.warnings.setVisible(bool(found))

    def accept_contact(self, pair: tuple[str, ...]) -> None:
        self.session.change(tr("Potvrzení záměru"), lambda d: d.accepted.append((pair[0], pair[1])))

    def table_text(self) -> str:
        """Tabulka oddělená tabulátory, desetinný znak podle nastavení Windows."""
        point = QLocale.system().decimalPoint()
        lines = []
        for g in range(self.table.topLevelItemCount()):
            group = self.table.topLevelItem(g)
            lines.append(group.text(0))
            for i in range(group.childCount()):
                row = [group.child(i).text(c) for c in range(4)]
                row[2] = row[2].replace("−", "-").replace(".", point)
                lines.append("\t".join(row))
        return "\n".join(lines)

    def copy_table(self) -> None:
        QApplication.clipboard().setText(self.table_text())
