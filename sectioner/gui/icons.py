"""Ikony kreslené v barvě motivu: tvary z jejich skutečné geometrie, příkazy z jednoduchých čar."""
from __future__ import annotations

from PySide6.QtCore import QByteArray, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PySide6.QtSvg import QSvgRenderer

from ..geometry.curves import Region
from ..model.shapes import SHAPES, build_shape

_LINES = {
    "new": "M6 3h8l4 4v14H6z M14 3v4h4",
    "open": "M3 19V5h6l2 2h8v3 M3 19l3-9h16l-3 9z",
    "save": "M4 4h13l3 3v13H4z M8 4v5h7V4 M7 20v-7h10v7",
    "undo": "M9 5L4 10l5 5 M4 10h10a5 5 0 0 1 0 10h-3",
    "redo": "M15 5l5 5-5 5 M20 10H10a5 5 0 0 0 0 10h3",
    "fit": "M4 9V4h5 M15 4h5v5 M20 15v5h-5 M9 20H4v-5 M9 9h6v6H9z",
    "grid": "M4 4h16v16H4z M4 9.3h16 M4 14.6h16 M9.3 4v16 M14.6 4v16",
    "snap": "M6 4v7a6 6 0 0 0 12 0V4h-4v7a2 2 0 0 1-4 0V4z M6 8h4 M14 8h4",
    "marks": "M12 3v18 M3 12h18 M12 8a4 4 0 1 0 0.01 0",
    "duplicate": "M9 9h11v11H9z M15 9V4H4v11h5 M14.5 12v5 M12 14.5h5",
    "union": "M4 4h10v6h6v10H10v-6H4z",
    "difference": "M4 4h10v6h-4v4H4z M14 10h6v10H10v-6",
    "intersection": "M4 4h10v10H4z M10 10h10v10H10z M11 12h2 M11 13.2h2",
    "outline": "M5 18L8 6l9 3 2 9z M5 18m-1.5 0a1.5 1.5 0 1 0 3 0a1.5 1.5 0 1 0-3 0 "
               "M8 6m-1.5 0a1.5 1.5 0 1 0 3 0a1.5 1.5 0 1 0-3 0 M17 9m-1.5 0a1.5 1.5 0 1 0 3 0a1.5 1.5 0 1 0-3 0",
    "line": "M3 17L9.5 6 21 9l-.8 3-9.4-2.4L5.5 19z",
    "array": "M4 5h4v14H4z M10 5h4v14h-4z M16 5h4v14h-4z",
    "catalog": "M5 4h13v16H5z M8 4v16 M11 8h4 M11 11h4",
    "import": "M12 3v11 M8 10.5l4 4 4-4 M4 14v6h16v-6",
    "mesh": "M3 6l6-2 6 2 6-2v14l-6 2-6-2-6 2z M9 4v14 M15 6v14 M3 13l6-2 6 2 6-2",
    "pick": "M12 3v5 M12 16v5 M3 12h5 M16 12h5 M12 11.5v1 M11.5 12h1",
    "select": "M6 3l12 9-5.5 1L9.5 19z",
}


def _icon(paint, color: str, off: str, size: int) -> QIcon:
    icon = QIcon()
    for mode, tint in ((QIcon.Mode.Normal, color), (QIcon.Mode.Disabled, off)):
        for ratio in (1, 2):
            pix = QPixmap(size * ratio, size * ratio)
            pix.fill(Qt.GlobalColor.transparent)
            painter = QPainter(pix)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.scale(ratio, ratio)
            paint(painter, tint)
            painter.end()
            pix.setDevicePixelRatio(ratio)
            icon.addPixmap(pix, mode)
    return icon


def action_icon(name: str, colors: dict, size: int = 20) -> QIcon:
    def paint(painter: QPainter, color: str) -> None:
        svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" '
               'stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">'
               f'<path d="{_LINES[name]}"/></svg>')
        QSvgRenderer(QByteArray(svg.encode())).render(painter, QRectF(0, 0, size, size))
    return _icon(paint, colors["text2"], colors["border_strong"], size)


def region_path(region: Region, box: QRectF) -> QPainterPath:
    """Obrys průřezu vepsaný do obdélníku, svislá osa nahoru."""
    outer = region.outer
    y0, y1 = -outer.support((-1, 0)), outer.support((1, 0))
    z0, z1 = -outer.support((0, -1)), outer.support((0, 1))
    k = min(box.width() / max(y1 - y0, 1e-9), box.height() / max(z1 - z0, 1e-9))
    c = box.center()
    path = QPainterPath()
    for contour in region.contours:
        pts = contour.flatten(lambda _r: 0.15 / k)
        path.addPolygon(QPolygonF([QPointF(c.x() + (y - (y0 + y1) / 2) * k, c.y() - (z - (z0 + z1) / 2) * k)
                                   for y, z in pts]))
        path.closeSubpath()
    return path


def shape_icon(kind: str, colors: dict, size: int = 26) -> QIcon:
    dims = {d.key: d.default for d in SHAPES[kind].dims if d.default is not None}
    # silnější stěny, aby byl tvar v malé ikoně čitelný
    dims |= {k: v * 1.8 for k, v in dims.items() if k in ("t", "tw", "tf", "tf_top", "tf_bot")}
    if kind == "rect":
        dims = {"b": 40, "h": 14}
    region = build_shape(kind, dims).region

    def paint(painter: QPainter, color: str) -> None:
        painter.setPen(QPen(QColor(color), 1.1))
        painter.setBrush(QColor(colors["part"]))
        painter.drawPath(region_path(region, QRectF(3, 3, size - 6, size - 6)))
    return _icon(paint, colors["part_line"], colors["border_strong"], size)
