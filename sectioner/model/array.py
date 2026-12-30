"""Řada: rozmístění kusů jednoho dílu podél dráhy nebo v přímém směru.

První kus je sám díl, takže jeho kotva, rozměry a tažení platí pro celou řadu. Další kusy mají číslo
od 2 a v průřezu vystupují jako ``<díl>#<číslo>``.
"""
from __future__ import annotations

import math
from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass, replace

from ..geometry.curves import Transform
from ..i18n import tr
from .document import LINE, Array, Document, GeomRef, ModelError, Part, Piece, piece_id
from .expr import format_number, is_plain_number

MOST = 1000            # největší počet kusů
Number = Callable[[str, str], float]      # výraz a co znamená → hodnota


@dataclass(frozen=True)
class Spread:
    """Vzdálenosti kusů od prvního. ``sign`` je směr vůči ``d1``, ``missing`` počet kusů mimo dráhu."""
    offsets: dict[int, float]
    sign: int = 1
    missing: int = 0


def spread(array: Array, number: Number, run: tuple[int, float] | None, closed: bool, length: float) -> Spread:
    """Rozmístí kusy. ``run`` je směr a zbývající délka dráhy, None v přímém směru bez dráhy."""
    count = pitch = None
    if array.count.strip():
        value = number(array.count, tr("počet kusů"))
        count = round(value)
        if abs(value - count) > 1e-6 or not 1 <= count <= MOST:
            raise ModelError(tr("Počet kusů musí být celé číslo od 1 do {most}.", most=MOST))
    if array.pitch.strip():
        pitch = number(array.pitch, tr("rozteč"))
        if pitch <= 0:
            raise ModelError(tr("Rozteč musí být větší než nula."))
    if run is None:
        if count is None or pitch is None:
            raise ModelError(tr("Řada mimo hranu potřebuje počet i rozteč."))
        return Spread(_shifted(array, number, {k + 1: k * pitch for k in range(1, count)}))
    if count is None and pitch is None:
        raise ModelError(tr("Řada potřebuje počet nebo rozteč."))
    sign, room = run
    room = length if closed else room - number(array.end, tr("odsazení konce"))
    if pitch is None:
        if room <= 0 and count > 1:
            raise ModelError(tr("Řada se na dráhu nevejde."))
        pitch = room / (count if closed else max(count - 1, 1))
    fits = max(1, math.floor(room / pitch + (-1e-9 if closed else 1e-9)) + 1)
    if closed and array.count.strip() == "":
        fits = max(1, math.floor(room / pitch + 1e-9))     # poslední kus nesmí být prvnímu blíž než rozteč
    if count is None and fits > MOST:
        raise ModelError(tr("Počet kusů musí být celé číslo od 1 do {most}.", most=MOST))
    made = fits if count is None else min(count, fits)
    offsets = _shifted(array, number, {k + 1: k * pitch for k in range(1, made)})
    return Spread(offsets, sign, 0 if count is None else count - made)


def _shifted(array: Array, number: Number, offsets: dict[int, float]) -> dict[int, float]:
    out = {}
    for n, offset in offsets.items():
        piece = array.pieces.get(str(n))
        if piece is None:
            out[n] = offset
        elif not piece.omit:
            out[n] = offset + number(piece.shift, tr("posun kusu"))
    return out


def nice_step(minimum: float) -> float:
    """Nejmenší krok z řady 1, 2, 5, 10 …, který není menší než ``minimum``."""
    power = 10.0 ** math.floor(math.log10(minimum))
    return next(k * power for k in (1, 2, 5, 10) if k * power >= minimum * (1 - 1e-9))


def change_piece(part: Part, n: int, **changes) -> None:
    """Výjimka jednoho kusu; kus bez výjimky se nezapisuje."""
    if n < 2:
        raise ModelError(tr("První kus určuje polohu celé řady."))
    piece = replace(part.array.pieces.get(str(n), Piece()), **changes)
    if piece == Piece():
        part.array.pieces.pop(str(n), None)
    else:
        part.array.pieces[str(n)] = piece


def start_array(doc: Document, resolved, part_id: str) -> None:
    """Zapne řadu s rozumným zadáním: souměrně podél celé dráhy, nebo kousek vedle sebe v ose y."""
    from .edit import rebase
    part, body = doc.parts[part_id], resolved.parts[part_id]
    p = part.placement
    if p.kind != "edge":
        y0, _, y1, _ = body.polygon.bounds
        part.array = Array("3", format_number(nice_step(1.2 * (y1 - y0))))
        return
    side = {"_l": "left", "_r": "right"}.get(p.target.name[-2:])
    host = resolved.body(p.target)
    if doc.parts[p.target.part].kind == LINE and side in host.paths:
        p = rebase(doc, resolved, part_id, target=GeomRef(p.target.part, side, p.target.instance))
        part.placement = p
    track = host.tracks[p.target.name]
    if not track.closed:                         # první kus se měří od bližšího konce, poslední stejně od druhého
        y = track.project(body.points[p.ref], "a")[0] * (-1 if track.mirrored else 1)
        near = "a" if y <= track.length / 2 else "b"
        part.placement = rebase(doc, resolved, part_id, datum=near)
        gap = min(y, track.length - y)
        part.array = Array("5", end=format_number(round(max(gap, 0.0), 6)))
    else:
        part.array = Array("5")


def detach(doc: Document, resolved, part_id: str, n: int) -> str:
    """Z kusu řady udělá samostatný díl na stejném místě a vrátí jeho označení."""
    from .edit import coordinate_of
    part, body = doc.parts[part_id], resolved.copies.get(piece_id(part_id, n))
    if n < 2:
        raise ModelError(tr("První kus určuje polohu celé řady."))
    if body is None:
        raise ModelError(tr("Kus {n} v řadě není.", n=n))
    blocked = next((op for op in doc.operations.values() if op.target == part_id and op.kind != "union"), None)
    if blocked:
        raise ModelError(tr("Kus, od kterého operace „{name}“ odebírá, nejde osamostatnit.", name=blocked.name))
    new = deepcopy(part)
    new.id, new.name, new.array = doc.new_id(), doc.new_name(_stem(part.name)), None
    new.placement = coordinate_of(doc, resolved, part_id, n)
    doc.parts[new.id] = new
    for other in doc.parts.values():
        t = other.placement.target
        if t and t.part == part_id and t.instance == str(n):
            other.placement.target = GeomRef(new.id, t.name)
    for op in doc.operations.values():
        if part_id == op.target or part_id in op.tools:
            op.tools.append(new.id)
    doc.accepted += [tuple(new.id if i == part_id else i for i in pair)
                     for pair in doc.accepted if part_id in pair]
    change_piece(part, n, omit=True, shift="0")
    return new.id


def explode(doc: Document, resolved, part_id: str) -> list[str]:
    """Rozpadne řadu na samostatné díly; všechny zůstanou na místě."""
    numbers = [n for n in resolved.spreads[part_id].offsets] if part_id in resolved.spreads else []
    ids = [detach(doc, resolved, part_id, n) for n in numbers]
    doc.parts[part_id].array = None
    return [part_id, *ids]


def _stem(name: str) -> str:
    head, _, tail = name.rpartition(" ")
    return head if head and tail.isdigit() else name


def turned_direction(array: Array, tf: Transform) -> Array:
    """Přímý směr řady po otočení nebo zrcadlení celku."""
    degrees = math.degrees(tf.angle) + (180.0 if tf.mirror else 0.0)
    if abs(math.remainder(degrees, 360.0)) < 1e-9 and not tf.mirror:
        return array
    if is_plain_number(array.direction):
        value = float(array.direction.replace(",", "."))
        value = degrees + (-value if tf.mirror else value)
        return replace(array, direction=format_number(math.remainder(value, 360.0)))
    return replace(array, direction=f"{format_number(degrees)}{'-' if tf.mirror else '+'}({array.direction})")
