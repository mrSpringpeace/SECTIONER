"""Díly z křivek přečtených z CADu: uzavřené smyčky jako volné tvary, otevřené jako čáry s tloušťkou."""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, replace

from ..geometry.curves import Path, Segment, Transform
from ..geometry.link import SAME, Gap, Known, Strand, distinct, link, nest
from ..i18n import tr
from .document import LINE, OUTLINE, Document, Node, Outline, Part, Placement
from .edit import as_nodes
from .resolve import build_local
from .shapes import ShapeError


@dataclass(frozen=True)
class Found:
    """Nalezený tvar. První cesta je obrys nebo čára, další jsou díry."""
    paths: tuple[Path, ...]
    gaps: tuple[Gap, ...] = ()
    joined: tuple[Gap, ...] = ()

    @property
    def closed(self) -> bool:
        return self.paths[0].closed

    @property
    def length(self) -> float:
        return self.paths[0].length

    @property
    def open_gap(self) -> Gap | None:
        """Nejmenší mezera, která brání navázání. U zjevně otevřené čáry žádná není."""
        near = [g for g in self.gaps if g.size < 0.1 * self.length]
        return min(near, key=lambda g: g.size, default=None)


def _nested(strands: Sequence[Strand]) -> list[Found]:
    return [Found(tuple(strands[i].path for i in row), (), tuple(g for i in row for g in strands[i].joined))
            for row in nest([s.path for s in strands])]


def _alike(a: Path, b: Path) -> bool:
    """Tatáž smyčka vložená dvakrát, třeba čela dvou navazujících těles."""
    return len(a.segments) == len(b.segments) and abs(a.length - b.length) < SAME \
        and len(distinct([*a.segments, *b.segments])) == len(a.segments)


def recognise(faces: Sequence[Sequence[Segment]], wires: Sequence[Sequence[Segment]], loose: Sequence[Segment],
              gap: float = 0.0) -> list[Found]:
    """Sestaví z úseků tvary. Stěna tělesa a hotový drát se spojují napřed samy v sobě."""
    done: list[Found] = []
    rest: list[Segment] = []
    known = Known()
    for i, group in enumerate((*faces, *wires)):
        if i >= len(faces) and all(s in known for s in group):
            continue                             # drát obtažený po hranách stěny
        strands = link(group)
        if all(s.path.closed for s in strands):
            for f in _nested(strands):
                again = all(s in known for s in f.paths[0].segments)
                if not (again and any(_alike(f.paths[0], d.paths[0]) for d in done)):
                    done.append(f)
            known.add(group)
        else:
            rest += group
    # samostatná křivka ležící na hraně hotového tvaru je táž křivka podruhé
    strands = link(known.add([*rest, *loose]), gap)
    single = [f for f in done if len(f.paths) == 1]
    loops = [Strand(f.paths[0], (), f.joined) for f in single] + [s for s in strands if s.path.closed]
    found = [f for f in done if len(f.paths) > 1] + _nested(loops)
    found += [Found((s.path,), s.gaps, s.joined) for s in strands if not s.path.closed]
    return sorted(found, key=lambda f: (not f.closed, -f.length))


def _tidy(node: Node) -> Node:
    """Zaokrouhlí šum z CADu na miliontiny milimetru."""
    def short(text: str) -> str:
        value = round(float(text), 6)
        return f"{value:.6f}".rstrip("0").rstrip(".") if value else "0"
    arc = node.arc
    if arc and arc.via:
        arc = replace(arc, via=(short(arc.via[0]), short(arc.via[1])))
    elif arc and arc.bez:
        arc = replace(arc, bez=tuple(map(short, arc.bez)))
    return replace(node, y=short(node.y), z=short(node.z), arc=arc)


def to_part(doc: Document, found: Found, t: str, tf: Transform | None = None) -> Part:
    """Díl se jménem a číslem volným v dokumentu. Souřadnice zůstávají z CADu, případně po ``tf``."""
    loops: list[list[Node]] = []
    for path in found.paths:
        moved = path.transformed(tf) if tf else path
        loops.append([_tidy(n) for n in as_nodes(moved, 1 + sum(map(len, loops)))])
    kind, name, dims = (OUTLINE, tr("Volný tvar"), {}) if found.closed else (LINE, tr("Čára"), {"t": t})
    return Part(doc.new_id(), doc.new_name(name), kind, dims, Placement(ref="origin"),
                outline=Outline(loops, found.closed))


def problem(part: Part, values: dict[str, float]) -> str | None:
    """Proč se díl nedá sestavit, nebo nic."""
    try:
        build_local(part, values)
    except ShapeError as e:
        return str(e)
    except ValueError as e:                      # chyba výrazu v tloušťce
        return str(e)
    return None
