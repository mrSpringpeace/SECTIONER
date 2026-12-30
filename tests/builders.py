"""Zkratky pro sestavení dokumentu v testech."""
from sectioner.model.document import Document, GeomRef, Part, Placement


def part(pid, kind, place=None, name=None, points=(), **dims):
    return Part(pid, name or pid, kind, {k: str(v) for k, v in dims.items()}, place or Placement(), list(points))


def at(y=0, z=0, angle=0, **kw):
    return Placement(d1=str(y), d2=str(z), angle=str(angle), **kw)


def on_edge(target, edge, ref, d1=0, d2=0, **kw):
    return Placement(ref=ref, kind="edge", target=GeomRef(target, edge), d1=str(d1), d2=str(d2),
                     relative_angle=kw.pop("relative_angle", True), **kw)


def on_point(target, point, ref, d1=0, d2=0, **kw):
    return Placement(ref=ref, kind="point", target=GeomRef(target, point), d1=str(d1), d2=str(d2), **kw)


def doc(*parts, **parameters):
    return Document(parameters={k: str(v) for k, v in parameters.items()}, parts={p.id: p for p in parts})


def outline_part(pid, text, **place):
    from sectioner.io.text import parse_outline
    return Part(pid, pid, "outline", placement=Placement(ref="origin", **place), outline=parse_outline(text))


def line_part(pid, text, t=1.0, side="mid", **place):
    from sectioner.io.text import parse_outline
    return Part(pid, pid, "line", {"t": str(t)}, Placement(ref="origin", **place),
                outline=parse_outline(text, stroke=True), side=side)


def at_screen(canvas, p):
    return canvas.to_screen(p).toPoint()


def click(canvas, p):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    QTest.mouseClick(canvas, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at_screen(canvas, p))


def drag_mouse(canvas, start, end, steps=3):
    """Tažení myší. Pohyb s klávesou QTest neumí."""
    from PySide6.QtCore import QEvent, QPointF, Qt
    from PySide6.QtGui import QMouseEvent
    left, none = Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier
    a, b = canvas.to_screen(start), canvas.to_screen(end)

    def send(kind, q, button, buttons):
        handler = {QEvent.Type.MouseButtonPress: canvas.mousePressEvent,
                   QEvent.Type.MouseMove: canvas.mouseMoveEvent,
                   QEvent.Type.MouseButtonRelease: canvas.mouseReleaseEvent}[kind]
        handler(QMouseEvent(kind, QPointF(q), canvas.mapToGlobal(QPointF(q)), button, buttons, none))
    send(QEvent.Type.MouseButtonPress, a, left, left)
    for i in range(1, steps + 1):
        send(QEvent.Type.MouseMove, a + (b - a) * i / steps, Qt.MouseButton.NoButton, left)
    send(QEvent.Type.MouseButtonRelease, b, left, Qt.MouseButton.NoButton)


def net_part(pid, nodes, walls, merged=False, **place):
    """Síť stěn: uzly ``jméno: (y, z)``, stěny ``(a, b, t)`` nebo ``(a, b, t, off)``."""
    from sectioner.model.document import Net, Wall
    net = Net({k: (str(y), str(z)) for k, (y, z) in nodes.items()},
              [Wall(f"w{i}", *map(str, w)) for i, w in enumerate(walls, 1)], merged)
    return Part(pid, pid, "net", placement=Placement(ref="origin", **place), net=net)
