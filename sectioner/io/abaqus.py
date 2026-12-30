"""Vstupní soubor Abaqusu: části a jejich instance, skořepiny, pruty a jejich průřezy."""
from __future__ import annotations

import math
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from ..i18n import tr
from ..model.fem import NONE, Bars, FemModel, Other, Property, Shells
from .femfile import FemError, area_only, read_lines
from .sections import ABAQUS, abaqus_arbitrary

# příkazy, které uzly nebo prvky vyrábějí; bez nich by model nebyl celý
_MAKERS = {"NGEN", "ELGEN", "NFILL", "NCOPY", "ELCOPY", "NMAP", "SYSTEM", "SUBMODEL MESH", "TIE MESH"}
_SECTIONS = {"SHELL SECTION", "SHELL GENERAL SECTION", "MEMBRANE SECTION", "BEAM SECTION", "BEAM GENERAL SECTION",
             "SOLID SECTION"}


@dataclass
class _Block:
    """Klíčové slovo s parametry a jeho datovými řádky."""
    name: str
    options: dict[str, str]
    rows: list[str]
    line: int

    def get(self, key: str) -> str:
        return self.options.get(key, "")

    def cells(self, i: int) -> list[str]:
        return [c.strip() for c in self.rows[i].split(",")] if i < len(self.rows) else []

    def numbers(self, i: int, n: int = 0) -> list[float]:
        cells = self.cells(i)
        return [_number(c) for c in cells + [""] * (n - len(cells))]


@dataclass
class _Part:
    nodes: dict[int, tuple[float, ...]] = field(default_factory=dict)
    elements: dict[int, tuple[str, list[int]]] = field(default_factory=dict)
    sets: dict[str, list] = field(default_factory=dict)                 # čísla prvků nebo jména jiných sad
    sections: list[_Block] = field(default_factory=list)
    thick: list[_Block] = field(default_factory=list)
    node_sets: dict[str, list] = field(default_factory=dict)
    assigned: dict[int, tuple[int, _Block]] | None = None               # vlastnost a průřez prvku


def _number(text: str) -> float:
    if not text:
        return 0.0
    try:
        return float(text.upper().replace("D", "E"))
    except ValueError:
        raise FemError(tr("Číslo „{value}“ nejde přečíst.", value=text)) from None


def _whole(text: str) -> int:
    try:
        return int(text)
    except ValueError:
        raise FemError(tr("Číslo „{value}“ nejde přečíst.", value=text)) from None


def _key(text: str) -> str:
    text = text.strip()
    return text[1:-1] if text[:1] == '"' else text.upper()


def _keyword(line: str) -> tuple[str, dict[str, str]]:
    name, *rest = line.lstrip()[1:].split(",")
    options = {}
    for word in rest:
        key, _, value = word.partition("=")
        if key.strip():
            options[re.sub(r"\s+", " ", key.strip().upper())] = _key(value)
    return re.sub(r"\s+", " ", name.strip().upper()), options


def _include(lines: list[str], i: int) -> tuple[str, int] | None:
    if not re.match(r"\s*\*\s*INCLUDE\b", lines[i], re.I):
        return None
    found = re.search(r"INPUT\s*=\s*(\"[^\"]*\"|[^,]+)", lines[i], re.I)
    return (found[1].strip().strip('"') if found else ""), 1


def _blocks(lines: list[str]) -> Iterator[_Block]:
    block: _Block | None = None
    i = 0
    while i < len(lines):
        line = lines[i]
        if line[:1] == "*" or line.lstrip()[:1] == "*":
            line = line.strip()
            i += 1
            if line.startswith("**"):
                continue
            while line.endswith(",") and i < len(lines):
                line += lines[i].strip()
                i += 1
            if block:
                yield block
            block = _Block(*_keyword(line), [], i)
            continue
        i += 1
        if block and line.strip():
            block.rows.append(line)
    if block:
        yield block


def _records(rows: list[str]) -> Iterator[list[str]]:
    """Datové řádky; řádek končící čárkou pokračuje dalším."""
    held = ""
    for row in rows:
        row = held + row.strip()
        if row.endswith(","):
            held = row
            continue
        held = ""
        yield row.split(",")
    if held:
        yield held.rstrip(",").split(",")


# druh prvku ─────────────────────────────────────────────────────────────────

def _shell_nodes(kind: str) -> int:
    """Kolik uzlů skořepiny nebo membrány se použije; 0 znamená jiný prvek."""
    if re.match(r"(S3|STRI3|M3D3)", kind):
        return 3
    if re.match(r"(S4|M3D4)", kind):
        return 4
    if re.match(r"(STRI65|S6|M3D6)", kind):
        return 6
    if re.match(r"(S8|S9R5|M3D8|M3D9)", kind):
        return 8
    return 0


def _bar_nodes(kind: str) -> int:
    if re.match(r"(B31|B33|PIPE31|T3D2|FRAME3D)", kind):
        return 2
    return 3 if re.match(r"(B32|PIPE32|T3D3)", kind) else 0


_SILENT = re.compile(r"R3D|RB3|MASS|ROTARY|SPRING|CONN|DASHPOT|DCOUP|SFM3D|GAP|ITT|ACIN|C(PE|PS|AX)|S(AX|TRI2)|B2")


class _Reader:
    def __init__(self, lines: list[str]):
        self.parts: dict[str, _Part] = {"": _Part()}
        self.placed: list[tuple[str, np.ndarray, np.ndarray]] = []      # část, natočení a posun
        self.points: list[np.ndarray] = []
        self.properties: list[Property] = []
        self.model_sets: list[tuple[_Block, bool]] = []
        part = self.parts[""]
        inside: str | None = None                                       # rozepsaná instance
        for b in _blocks(lines):
            if b.name in _MAKERS:
                raise FemError(tr("Řádek {line}: soubor vyrábí síť příkazem *{name}, který program neumí. "
                                  "Pomůže zápis z Abaqus/CAE nebo z preprocesoru.", line=b.line, name=b.name))
            if b.name == "PART":
                part = self.parts.setdefault(b.get("NAME"), _Part())
            elif b.name in ("END PART", "ASSEMBLY", "END ASSEMBLY"):
                part = self.parts[""]
            elif b.name == "INSTANCE":
                inside = b.get("PART")
                self.placed.append((inside, *self._position(b)))
            elif b.name == "END INSTANCE":
                inside = None
            elif b.name == "STEP":
                break
            elif inside is not None and b.name in ("NODE", "ELEMENT"):
                raise FemError(tr("Řádek {line}: síť zapsanou přímo v instanci program neumí.", line=b.line))
            else:
                self._read(part, b)
        self.placed.insert(0, ("", np.eye(3), np.zeros(3)))

    @staticmethod
    def _position(b: _Block) -> tuple[np.ndarray, np.ndarray]:
        shift = np.array(b.numbers(0, 3)[:3]) if b.rows else np.zeros(3)
        if len(b.rows) < 2:
            return np.eye(3), shift
        v = np.array(b.numbers(1, 7))
        a, axis, angle = v[:3], v[3:6] - v[:3], math.radians(v[6])
        n = np.linalg.norm(axis)
        if n < 1e-12:
            raise FemError(tr("Řádek {line}: osa natočení instance má nulovou délku.", line=b.line))
        x, y, z = axis / n
        K = np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]])
        turn = np.eye(3) + math.sin(angle) * K + (1 - math.cos(angle)) * K @ K
        return turn.T, turn @ (shift - a) + a    # body jsou řádky: p @ turn.T + posun

    def _read(self, part: _Part, b: _Block) -> None:
        if b.get("INPUT") and b.name in ("NODE", "ELEMENT"):
            raise FemError(tr("Řádek {line}: data v samostatném souboru (INPUT=) program neumí.", line=b.line))
        if b.name == "NODE":
            polar = b.get("SYSTEM")
            ids = []
            for row in b.rows:
                cells = row.split(",")
                values = [_number(c.strip()) for c in cells[1:4]]
                values += [0.0] * (3 - len(values))
                if polar == "C":
                    turn = math.radians(values[1])
                    values = [values[0] * math.cos(turn), values[0] * math.sin(turn), values[2]]
                elif polar == "S":
                    a, c = math.radians(values[1]), math.radians(values[2])
                    values = [values[0] * math.cos(a) * math.cos(c), values[0] * math.sin(a) * math.cos(c),
                              values[0] * math.sin(c)]
                ids.append(_whole(cells[0].strip()))
                part.nodes[ids[-1]] = tuple(values)
            if b.get("NSET"):
                part.node_sets.setdefault(b.get("NSET"), []).extend(ids)
        elif b.name == "ELEMENT":
            kind, ids = b.get("TYPE"), []
            for cells in _records(b.rows):
                numbers = [_whole(c.strip()) for c in cells if c.strip()]
                part.elements[numbers[0]] = kind, numbers[1:]
                ids.append(numbers[0])
            if b.get("ELSET"):
                part.sets.setdefault(b.get("ELSET"), []).extend(ids)
        elif b.name in ("ELSET", "NSET"):
            store = part.sets if b.name == "ELSET" else part.node_sets
            members = store.setdefault(b.get(b.name), [])
            for row in b.rows:
                cells = [c.strip() for c in row.split(",") if c.strip()]
                if "GENERATE" in b.options:
                    first, last, step = (*map(_whole, cells[:3]), 1)[:3]
                    members += range(first, last + 1, step)
                else:
                    members += [int(c) if c.isdigit() else _key(c) for c in cells]
        elif b.name in _SECTIONS:
            part.sections.append(b)
        elif b.name == "NODAL THICKNESS":
            part.thick.append(b)

    # ── vlastnosti ──────────────────────────────────────────────────────────

    @staticmethod
    def _members(sets: dict[str, list], name: str, seen: frozenset[str] = frozenset()) -> list[int]:
        out = []
        for item in sets.get(name, ()):
            if isinstance(item, int):
                out.append(item)
            elif item not in seen:
                out += _Reader._members(sets, item, seen | {name})
        return out

    def _assign(self, part: _Part) -> dict[int, tuple[int, _Block]]:
        """Průřez každého prvku části; sdílejí ho všechny její instance."""
        if part.assigned is None:
            part.assigned = {}
            for b in part.sections:
                self.properties.append(self._property(b))
                owner = (len(self.properties) - 1, b)
                part.assigned.update(dict.fromkeys(self._members(part.sets, b.get("ELSET")), owner))
        return part.assigned

    def _property(self, b: _Block) -> Property:
        name = b.get("ELSET")
        prop = Property(b.name, name, name, material=b.get("MATERIAL"))
        if b.name == "SOLID SECTION":
            prop.refused = area_only(_number((b.cells(0) or [""])[0]))
        elif b.name.startswith("BEAM"):
            self._beam(b, prop)
        else:
            self._shell(b, prop)
        return prop

    @staticmethod
    def _shell(b: _Block, prop: Property) -> None:
        if "COMPOSITE" in b.options:
            layers = [_number(b.cells(i)[0]) for i in range(len(b.rows))]
            double = 2 if "SYMMETRIC" in b.options else 1
            prop.t = double * sum(layers) or None
            kinds = list(dict.fromkeys(_key(b.cells(i)[2]) for i in range(len(b.rows)) if len(b.cells(i)) > 2))
            prop.material = ", ".join(kinds)
            prop.note = tr("laminát, tloušťka je součet vrstev: {n}", n=double * len(layers))
            if len(kinds) > 1:
                prop.note += " " + tr("(různé materiály)")
        elif b.name == "SHELL GENERAL SECTION" and not b.get("MATERIAL"):
            prop.refused = tr("tuhost je zadaná maticí, tloušťka chybí")
        elif b.get("SHELL THICKNESS") or b.get("MEMBRANE THICKNESS"):
            prop.refused = tr("tloušťka je zadaná rozložením (*DISTRIBUTION), které program neumí")
        else:
            prop.t = _number((b.cells(0) or [""])[0]) or None
        side = b.get("OFFSET")
        if side:
            try:
                # OFFSET je poloha vztažné plochy od střednice, střednice je tedy na druhé straně
                prop.ratio = -{"SPOS": 0.5, "SNEG": -0.5}[side] if side in ("SPOS", "SNEG") else -float(side)
            except ValueError:
                prop.refused = tr("odsazení je zadané rozložením (*DISTRIBUTION), které program neumí")

    @staticmethod
    def _beam(b: _Block, prop: Property) -> None:
        kind = b.get("SECTION") or "GENERAL"
        prop.label += f" {kind}"
        if kind == "ARBITRARY":
            count = int(b.numbers(0, 6)[0])
            rows = [b.numbers(0, 6), *(b.numbers(i, 3) for i in range(1, count))]
            profile = abaqus_arbitrary(rows)
            prop.profile = lambda s: profile
        elif kind in ABAQUS:
            n, make = ABAQUS[kind]
            dims = b.numbers(0, n)
            if not any(dims[:n]):
                prop.refused = tr("průřez nemá všechny rozměry")
                return
            made = make(dims)
            prop.profile = lambda s: made
        else:
            prop.refused = tr("soubor nepopisuje rozměry průřezu, je to průřez {kind}", kind=kind)

    @staticmethod
    def _first_axis(b: _Block) -> np.ndarray:
        """Směr první osy průřezu ze druhého řádku dat, jinak výchozí (0, 0, −1)."""
        at = int(b.numbers(0, 1)[0]) if b.get("SECTION") == "ARBITRARY" else 1
        v = np.array(b.numbers(at, 3)[:3])
        return v if v.any() else np.array([0.0, 0.0, -1.0])

    # ── sestavení ───────────────────────────────────────────────────────────

    def model(self, name: str) -> FemModel:
        shells: dict[int, list[tuple]] = {}
        bars: list[tuple] = []
        others: dict[str, list[list[int]]] = {}
        bare: int | None = None                  # vlastnost pro prvky bez průřezu
        total = 0
        for part_name, turn, shift in self.placed:
            if part_name not in self.parts:
                raise FemError(tr("Část {name} v souboru není.", name=part_name))
            part = self.parts[part_name]
            if not part.nodes:
                continue
            start = total
            index = {n: start + i for i, n in enumerate(part.nodes)}
            points = np.array(list(part.nodes.values())) @ turn + shift
            self.points.append(points)
            total += len(points)
            owner = self._assign(part)
            thick = self._nodal(part)

            def spot(n: int, index: dict[int, int] = index) -> int:
                try:
                    return index[n]
                except KeyError:
                    raise FemError(tr("Uzel {n} v souboru není.", n=n)) from None
            for eid, (kind, ids) in part.elements.items():
                n = _shell_nodes(kind)
                m = 0 if n else _bar_nodes(kind)
                if not n and not m:
                    if not _SILENT.match(kind):
                        others.setdefault(kind, []).append([spot(i) for i in ids])
                    continue
                if eid not in owner:
                    if bare is None:
                        bare = len(self.properties)
                        self.properties.append(Property(tr("bez průřezu"), "x", refused=tr(
                            "prvky nemají přiřazený průřez")))
                    prop, block = bare, None
                else:
                    prop, block = owner[eid]
                if len(ids) < max(n, m):
                    raise FemError(tr("Prvek {n} nemá všechny uzly.", n=eid))
                if n:
                    corners = 3 if n in (3, 6) else 4
                    t = [math.nan] * corners
                    if block and "NODAL THICKNESS" in block.options:
                        t = [thick.get(i, math.nan) for i in ids[:corners]]
                    shells.setdefault(n, []).append(([spot(i) for i in ids[:n]], prop, t))
                    continue
                if len(ids) > m:                 # poslední uzel navíc určuje směr první osy
                    axis = points[spot(ids[m]) - start] - points[spot(ids[0]) - start]
                else:
                    axis = (self._first_axis(block) if block and block.name.startswith("BEAM")
                            else np.zeros(3)) @ turn
                bars += [((spot(a), spot(c)), prop, axis) for a, c in zip(ids[:m], ids[1:m], strict=False)]
        if not self.points:
            raise FemError(tr("V souboru nejsou žádné uzly."))
        model = FemModel(name, np.concatenate(self.points), self.properties)
        for rows in shells.values():
            nodes, prop, t = zip(*rows, strict=True)
            model.shells.append(Shells(np.array(nodes), np.array(prop), np.array(t), np.zeros(len(rows))))
        if bars:
            ends, prop, up = zip(*bars, strict=True)
            model.bars.append(Bars(np.array(ends), np.array(prop), np.array(up), np.zeros((len(bars), 2, 3)),
                                   across=True))
        for kind, rows in others.items():
            most = max(map(len, rows))
            model.others.append(Other(kind, np.array([r + [NONE] * (most - len(r)) for r in rows])))
        return model

    def _nodal(self, part: _Part) -> dict[int, float]:
        out: dict[int, float] = {}
        for b in part.thick:
            for i in range(len(b.rows)):
                who, t = b.cells(i)[0], b.numbers(i, 2) if b.cells(i)[0].isdigit() else [0, _number(b.cells(i)[1])]
                ids = [int(who)] if who.isdigit() else self._members(part.node_sets, _key(who))
                out.update(dict.fromkeys(ids, t[1]))
        return out


def read_abaqus(path: Path) -> FemModel:
    try:
        return _Reader(read_lines(path, _include)).model(path.name)
    except (IndexError, KeyError):
        raise FemError(tr("Soubor je poškozený: {where}.", where=path.name)) from None
