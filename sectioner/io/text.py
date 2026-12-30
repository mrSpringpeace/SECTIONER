"""Zápis volného obrysu jako text, jeden uzel na řádek.

::

    0 0
    50 0
    arc 60 10 r 10          oblouk z předchozího uzlu; kladný rádius zatáčí doleva
    arc 0 40 via 30 60      oblouk určený bodem, kterým prochází
    arc 90 0 ell 40 20 15   oblouk elipsy s poloosami 40 a 20 natočené o 15°
    arc 90 0 bez 60 0 80 5  spline s řídicími body (60, 0) a (80, 5)
    hole                    dál následuje díra
"""
from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import replace
from difflib import SequenceMatcher

from ..i18n import tr
from ..model.document import ArcSpec, Node, Outline
from ..model.expr import ExprError, check_syntax


class TextError(ValueError):
    """Text nejde přečíst; ``line`` je číslo řádku od jedné."""

    def __init__(self, line: int, message: str):
        super().__init__(tr("Řádek {line}: {why}", line=line, why=message))
        self.line = line


def _word(text: str) -> str:
    """Výraz bez mezer. Parametr pojmenovaný jako klíčové slovo dostane závorky."""
    word = re.sub(r"\s+", "", text)
    return f"({word})" if word in ("arc", "hole") else word


def _row(node: Node) -> str:
    row = f"{_word(node.y)} {_word(node.z)}"
    if node.arc and node.arc.via:
        return f"arc {row} via {_word(node.arc.via[0])} {_word(node.arc.via[1])}"
    if node.arc and node.arc.ell:
        return f"arc {row} ell " + " ".join(map(_word, node.arc.ell))
    if node.arc and node.arc.bez:
        return f"arc {row} bez " + " ".join(map(_word, node.arc.bez))
    return f"arc {row} r {_word(node.arc.r or '0')}" if node.arc else row


def _rows(outline: Outline) -> list[str]:
    out: list[str] = []
    for i, loop in enumerate(outline.loops):
        out += (["hole"] if i else []) + [_row(n) for n in loop]
    return out


def format_outline(outline: Outline) -> str:
    return "".join(f"{row}\n" for row in _rows(outline))


def _parse_node(line: int, words: list[str]) -> Node:
    def wrong(message: str) -> TextError:
        return TextError(line, message)
    if words[0] == "arc":
        if len(words) == 6 and words[3] == "via":
            values, arc = [*words[1:3], *words[4:]], ArcSpec(via=(words[4], words[5]))
        elif len(words) == 5 and words[3] == "r":
            values, arc = [*words[1:3], words[4]], ArcSpec(r=words[4])
        elif len(words) in (6, 7) and words[3] == "ell":
            turn = words[6] if len(words) == 7 else "0"
            values, arc = [*words[1:3], *words[4:]], ArcSpec(ell=(words[4], words[5], turn))
        elif len(words) == 8 and words[3] == "bez":
            values, arc = [*words[1:3], *words[4:]], ArcSpec(bez=tuple(words[4:]))
        else:
            raise wrong(tr("oblouk se píše „arc y z r rádius“, „arc y z via y z“ nebo „arc y z ell a b úhel“, "
                           "spline „arc y z bez y1 z1 y2 z2“."))
    elif len(words) == 2:
        values, arc = words, None
    else:
        raise wrong(tr("uzel má mít dvě souřadnice, je jich {n}.", n=len(words)))
    for value in values:
        try:
            check_syntax(value)
        except ExprError as e:
            raise wrong(f"{value}: {e}") from None
    return Node("", "", values[0], values[1], arc)


def _fresh(prefix: str, used: set[str]) -> Iterator[str]:
    i = 1
    while True:
        if f"{prefix}{i}" not in used:
            yield f"{prefix}{i}"
        i += 1


def _identify(new: Outline, old: Outline | None) -> None:
    """Dá uzlům trvalá jména. Uzel, který zůstal na místě, si nechá své i při změně oblouku,
    přepsané řádky je převezmou, jen když jich je stejný počet."""
    before = [n for loop in old.loops for n in loop] if old else []
    nodes = [n for loop in new.loops for n in loop]
    where = [[(_word(n.y), _word(n.z)) for n in row] for row in (before, nodes)]
    matcher = SequenceMatcher(a=where[0], b=where[1], autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal" or tag == "replace" and i2 - i1 == j2 - j1:
            for a, b in zip(before[i1:i2], nodes[j1:j2], strict=True):
                b.id, b.edge = a.id, a.edge
    ids = _fresh("n", {n.id for n in before})
    edges = _fresh("e", {n.edge for n in before})
    for n in nodes:
        if not n.id:
            n.id, n.edge = next(ids), next(edges)


def parse_outline(text: str, old: Outline | None = None, stroke: bool = False) -> Outline:
    """Přečte obrys, se ``stroke`` čáru s tloušťkou. Jména uzlů a hran z ``old`` zůstanou zachovaná.

    Čára, která končí ve svém prvním uzlu, je uzavřená.
    """
    loops: list[list[Node]] = [[]]
    line = 1
    closed = not stroke or bool(old and old.closed)

    def finish() -> None:
        nonlocal closed
        loop = loops[-1]
        # kopírované lomené čáry mívají první bod zopakovaný na konci
        if len(loop) > (2 if stroke else 3) and (loop[0].y, loop[0].z) == (loop[-1].y, loop[-1].z) \
                and not loop[0].arc:
            loop[0].arc = loop.pop().arc
            closed = True
        if stroke and not closed:
            if len(loop) < 2:
                raise TextError(line, tr("čára potřebuje aspoň dva uzly."))
            if loop[0].arc:
                raise TextError(1, tr("do prvního uzlu otevřené čáry nemůže vést oblouk."))
            return
        if len(loop) < (2 if any(n.arc for n in loop) else 3):
            raise TextError(line, tr("obrys potřebuje aspoň tři uzly."))
    for number, raw in enumerate(text.splitlines(), 1):
        words = raw.split("#")[0].replace(";", " ").split()
        if not words:
            continue
        if words == ["hole"]:
            if stroke:
                raise TextError(number, tr("Čára s tloušťkou nemůže mít díru."))
            if not loops[-1]:
                line = number
            finish()
            loops.append([])
            line = number
            continue
        line = number
        loops[-1].append(_parse_node(number, words))
    finish()
    outline = Outline(loops, closed, [replace(r) for r in old.rules] if old else [])
    _identify(outline, old)
    return outline
