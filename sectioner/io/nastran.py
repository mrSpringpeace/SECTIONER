"""Vstupní soubor Nastranu (bulk data): uzly, skořepiny, pruty a jejich vlastnosti."""
from __future__ import annotations

import math
import re
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import numpy as np

from ..i18n import tr
from ..model.fem import NONE, Bars, FemModel, Other, Property, Shells
from .femfile import FemError, area_only, read_lines
from .sections import NASTRAN

# druh skořepiny: počet uzlů, pořadí ZOFFS, TFLAG a tlouštěk mezi poli karty
_SHELLS = {
    "CQUAD4": (4, 7, 9, 10), "CQUADR": (4, 7, 9, 10), "CTRIA3": (3, 6, 9, 10), "CTRIAR": (3, 6, 9, 10),
    "CQUAD8": (8, 15, 16, 10), "CTRIA6": (6, 9, 13, 10),
}
_BARS = {"CBAR", "CBEAM", "CROD", "CTUBE", "CONROD"}
_OTHERS = {"CSHEAR": 4, "CHEXA": 8, "CPENTA": 6, "CTETRA": 4, "CPYRAM": 5, "CBEND": 2, "CBEAM3": 2}
_FRAMES = {"CORD1R", "CORD1C", "CORD1S", "CORD2R", "CORD2C", "CORD2S"}
_PROPERTIES = {"PSHELL", "PCOMP", "PCOMPG", "PBAR", "PBARL", "PBEAM", "PBEAML", "PROD", "PTUBE", "PBCOMP", "PBEND"}
_WANTED = {"GRID", "GRDSET", "BAROR", "BEAMOR", *_SHELLS, *_BARS, *_OTHERS, *_FRAMES, *_PROPERTIES}
# spoje, tuhé a hmotné prvky k průřezu nepatří, ostatní neznámé prvky se nahlásí
_SILENT = re.compile(r"C(ORD|ELAS|DAMP|MASS|ONM|BUSH|GAP|VISC|HBDY|ONV|SPR|FAST|WELD|SEAM|ONTACT|END$)")
_POWER = re.compile(r"(?<=[\d.])([+-]\d+)$")
# jména vlastností, která do poznámek píší preprocesory
_NAMES = [
    re.compile(r"\$HMNAME\s+PROP\s+(\d+)\s*\"([^\"]+)\"", re.I),
    re.compile(r"\$\s*Femap.*?\bProperty\s+(\d+)\s*:\s*(.+)", re.I),
    re.compile(r"\$ANSA_NAME_COMMENT;(\d+);P\w+;([^;]+);", re.I),
]
_REGION = re.compile(r"\$\s*Elements and Element Properties for region\s*:\s*(.+)", re.I)


def number(text: str) -> float:
    """Číslo Nastranu, i ve tvaru ``1.5-3`` a ``1.5D-3``."""
    try:
        return float(text)
    except ValueError:
        try:
            return float(_POWER.sub(r"E\1", text.upper().replace("D", "E")))
        except ValueError:
            raise FemError(tr("Číslo „{value}“ nejde přečíst.", value=text)) from None


def whole(text: str) -> int:
    try:
        return int(text)
    except ValueError:
        value = number(text)
        if value != int(value):
            raise FemError(tr("Číslo „{value}“ nejde přečíst.", value=text)) from None
        return int(value)


class Card:
    """Pole jedné karty od prvního za jménem; chybějící pole jsou prázdná."""
    __slots__ = ("fields", "line", "name", "region")

    def __init__(self, name: str, fields: list[str], line: int, region: str = ""):
        self.name, self.fields, self.line, self.region = name, fields, line, region

    def text(self, i: int) -> str:
        return self.fields[i] if i < len(self.fields) else ""

    def real(self, i: int, default: float = 0.0) -> float:
        text = self.text(i)
        return number(text) if text else default

    def int(self, i: int, default: int = 0) -> int:
        text = self.text(i)
        return whole(text) if text else default

    def reals(self, i: int, n: int) -> list[float]:
        return [self.real(k) for k in range(i, i + n)]


def _split(line: str) -> tuple[str, list[str]]:
    """Jméno a pole jednoho řádku; krátký řádek se doplní, aby další navázal na správném místě."""
    if "," in line:
        words = [w.strip() for w in line.split(",")]
        name, wide = words[0], words[0].endswith("*")
        size = 4 if wide else 8
        fields = words[1:1 + size]
    else:
        if "\t" in line:
            line = line.expandtabs(8)
        name, wide = line[:8].strip(), "*" in line[:8]
        size, width = (4, 16) if wide else (8, 8)
        fields = [line[i:i + width].strip() for i in range(8, min(len(line), 72), width)]
    return name.rstrip("*").strip().upper(), fields + [""] * (size - len(fields))


def _cards(lines: list[str], names: dict[int, str], unknown: dict[str, int]) -> Iterator[Card]:
    card: Card | None = None
    region = ""
    skipping = True
    begin = next((i for i, s in enumerate(lines) if re.match(r"\s*BEGIN\b.*\bBULK|\s*BEGIN\s*$", s, re.I)), -1)
    for i in range(begin + 1, len(lines)):
        line = lines[i]
        head = line[:1]
        if head == "$":
            for pattern in _NAMES:
                if found := pattern.match(line):
                    names[int(found[1])] = found[2].strip()
            if found := _REGION.match(line):
                region = found[1].strip()
            continue
        if head in (" ", "+", "*", ",", "\t"):
            if skipping or not line.strip():
                continue
            card.fields += _split(line.split("$", 1)[0])[1]          # type: ignore[union-attr]
            continue
        if card:
            yield card
            card = None
        name = (line[:9].replace(",", " ").replace("*", " ").split() or [""])[0].upper()
        if name == "ENDDATA":
            return
        if name.startswith("="):
            raise FemError(tr("Řádek {line}: opakování karet znakem „=“ program neumí.", line=i + 1))
        skipping = name not in _WANTED
        if skipping:
            if name[:1] == "C" and not _SILENT.match(name):
                unknown[name] = unknown.get(name, 0) + 1
        else:
            line = line.split("$", 1)[0]
            card = Card(name, _split(line)[1], i + 1, region)
            if name in _PROPERTIES:
                region = ""
    if card:
        yield card


class _Reader:
    def __init__(self, cards: list[Card], names: dict[int, str]):
        self.cards: dict[str, list[Card]] = {}
        for c in cards:
            self.cards.setdefault(c.name, []).append(c)
        self.names = names
        self.frames = {}
        for kind in _FRAMES:
            for c in self.cards.get(kind, ()):
                self.frames[c.int(0)] = c
                if kind.startswith("CORD1") and c.text(4):      # na kartě smějí být dva systémy
                    self.frames[c.int(4)] = Card(kind, c.fields[4:8], c.line)
        self.ready: dict[int, tuple[str, np.ndarray, np.ndarray]] = {
            0: ("R", np.zeros(3), np.eye(3))}
        self.busy: set[int] = set()
        self._grids()
        self.properties: list[Property] = []
        self.where: dict[tuple[str, int], int] = {}

    # ── uzly a souřadné systémy ─────────────────────────────────────────────

    def _grids(self) -> None:
        rows = self.cards.get("GRID", [])
        if not rows:
            raise FemError(tr("V souboru nejsou žádné uzly."))
        usual = self.cards.get("GRDSET", [Card("", [], 0)])[0]
        ids = np.array([c.int(0) for c in rows])
        self.index = {int(g): i for i, g in enumerate(ids)}
        self.system = np.array([c.int(1, usual.int(1)) for c in rows])
        self.output = np.array([c.int(5, usual.int(5)) for c in rows])
        self.raw = np.array([c.reals(2, 3) for c in rows])
        self.points = np.full((len(rows), 3), np.nan)
        plain = self.system == 0
        self.points[plain] = self.raw[plain]
        for cid in np.unique(self.system[~plain]):
            on = self.system == cid
            self.points[on] = self._to_basic(int(cid), self.raw[on])

    def _to_basic(self, cid: int, local: np.ndarray) -> np.ndarray:
        kind, origin, axes = self.frame(cid)
        a, b, c = local.T
        if kind == "C":
            turn = np.radians(b)
            local = np.column_stack([a * np.cos(turn), a * np.sin(turn), c])
        elif kind == "S":
            theta, phi = np.radians(b), np.radians(c)
            local = np.column_stack([a * np.sin(theta) * np.cos(phi), a * np.sin(theta) * np.sin(phi),
                                     a * np.cos(theta)])
        return origin + local @ axes

    def frame(self, cid: int) -> tuple[str, np.ndarray, np.ndarray]:
        """Druh systému, počátek a osy po řádcích."""
        if cid in self.ready:
            return self.ready[cid]
        if cid not in self.frames:
            raise FemError(tr("Souřadný systém {n} v souboru není.", n=cid))
        if cid in self.busy:
            raise FemError(tr("Souřadné systémy se odkazují do kruhu."))
        self.busy.add(cid)
        card = self.frames[cid]
        if card.name[4] == "2":
            a, b, c = self._to_basic(card.int(1), np.array([card.reals(i, 3) for i in (2, 5, 8)]))
        else:
            a, b, c = (self._grid(card.int(i)) for i in (1, 2, 3))
        z = b - a
        y = np.cross(z, c - a)
        lengths = np.linalg.norm(z), np.linalg.norm(y)
        if min(lengths) < 1e-12:
            raise FemError(tr("Souřadný systém {n} má body v přímce.", n=cid))
        z, y = z / lengths[0], y / lengths[1]
        self.busy.discard(cid)
        self.ready[cid] = card.name[5], a, np.array([np.cross(y, z), y, z])
        return self.ready[cid]

    def _grid(self, gid: int) -> np.ndarray:
        i = self._node(gid)
        if np.isnan(self.points[i, 0]):
            self.points[i] = self._to_basic(int(self.system[i]), self.raw[i:i + 1])[0]
        return self.points[i]

    def _node(self, gid: int) -> int:
        try:
            return self.index[gid]
        except KeyError:
            raise FemError(tr("Uzel {n} v souboru není.", n=gid)) from None

    def _turned(self, node: int, v: np.ndarray) -> np.ndarray:
        """Vektor zadaný v posuvovém systému uzlu."""
        cid = int(self.output[node])
        if cid == 0:
            return v
        kind, origin, axes = self.frame(cid)
        if kind == "R":
            return v @ axes
        x, y, z = axes @ (self.points[node] - origin)
        phi = math.atan2(y, x)
        around = np.array([-math.sin(phi), math.cos(phi), 0.0])
        if kind == "C":
            rows = np.array([[math.cos(phi), math.sin(phi), 0.0], around, [0.0, 0.0, 1.0]])
        else:
            theta = math.atan2(math.hypot(x, y), z)
            s, c = math.sin(theta), math.cos(theta)
            rows = np.array([[s * math.cos(phi), s * math.sin(phi), c], [c * math.cos(phi), c * math.sin(phi), -s],
                             around])
        return v @ rows @ axes

    # ── vlastnosti ──────────────────────────────────────────────────────────

    def _property(self, family: str, pid: int) -> int:
        """Pořadí vlastnosti; chybějící se založí s důvodem."""
        if (family, pid) not in self.where:
            self._add(family, pid, Property(tr("vlastnost {n}", n=pid), str(pid),
                                            refused=tr("vlastnost v souboru chybí")))
        return self.where[family, pid]

    def _add(self, family: str, pid: int, prop: Property) -> None:
        self.where[family, pid] = len(self.properties)
        self.properties.append(prop)

    def read_properties(self) -> None:
        for kind in ("PSHELL", "PCOMP", "PCOMPG", "PBARL", "PBEAML", "PTUBE", "PBAR", "PBEAM", "PROD", "PBCOMP"):
            for c in self.cards.get(kind, ()):
                pid = c.int(0)
                name = self.names.get(pid) or c.region
                prop = Property(f"{kind} {pid}", str(pid), name, material=c.text(1))
                family = {"PSHELL": "shell", "PCOMP": "shell", "PCOMPG": "shell", "PBARL": "CBAR", "PBAR": "CBAR",
                          "PBEAML": "CBEAM", "PBEAM": "CBEAM", "PBCOMP": "CBEAM", "PTUBE": "CTUBE",
                          "PROD": "CROD"}[kind]
                if kind == "PSHELL":
                    prop.t = number(c.text(2)) if c.text(2) else None
                    if not c.text(1):
                        prop.refused = tr("nepřenáší síly v rovině (chybí MID1)")
                elif kind in ("PCOMP", "PCOMPG"):
                    self._laminate(c, prop)
                elif kind in ("PBARL", "PBEAML"):
                    self._library(c, prop)
                elif kind == "PTUBE":
                    self._tube(c, prop)
                else:
                    prop.refused = area_only(c.real(2))
                self._add(family, pid, prop)

    @staticmethod
    def _laminate(c: Card, prop: Property) -> None:
        step, first = (8, 9) if c.name == "PCOMPG" else (4, 8)
        layers: list[tuple[str, float]] = []
        for i in range(first, len(c.fields), step):
            if not any(c.fields[i:i + 4]):
                continue
            material = c.text(i) or (layers[-1][0] if layers else "")
            layers.append((material, c.real(i + 1, layers[-1][1] if layers else 0.0)))
        double = 2 if c.text(7).upper() == "SYM" else 1
        total = double * sum(t for _, t in layers)
        prop.t = total or None
        # Z0 je spodní líc laminátu od vztažné roviny
        prop.shift = c.real(1, -total / 2) + total / 2
        kinds = list(dict.fromkeys(m for m, _ in layers))
        prop.material = ", ".join(kinds)
        prop.note = tr("laminát, tloušťka je součet vrstev: {n}", n=double * len(layers))
        if len(kinds) > 1:
            prop.note += " " + tr("(různé materiály)")

    def _library(self, c: Card, prop: Property) -> None:
        kind = (c.text(3) or "").upper()
        if kind not in NASTRAN:
            prop.refused = tr("neznámý druh průřezu {kind}", kind=kind or "–")
            return
        n, make = NASTRAN[kind]
        prop.label += f" {kind}"
        stations = [(0.0, c.reals(8, n))]
        if c.name == "PBEAML":
            i = 8 + n + 1                        # za rozměry následuje NSM
            while i < len(c.fields) and any(c.fields[i:i + n + 3]):
                known = [c.text(i + 2 + k) for k in range(n)]
                before = stations[-1][1]
                stations.append((c.real(i + 1, 1.0),
                                 [number(t) if t else before[k] for k, t in enumerate(known)]))
                i += n + 3
        stations.sort(key=lambda s: s[0])
        spots = [s for s, _ in stations]
        rows = np.array([row for _, row in stations])
        if (rows <= 0).all(axis=0).any():
            prop.refused = tr("průřez nemá všechny rozměry")
            return
        if len(stations) > 1 and np.ptp(rows, axis=0).any():
            prop.note = tr("průřez se po délce mění, bere se v místě řezu")
        axis = "shear" if c.name == "PBEAML" else "centroid"

        def at(s: float):
            return replace(make([float(np.interp(s, spots, column)) for column in rows.T]), axis=axis)
        prop.profile = at

    @staticmethod
    def _tube(c: Card, prop: Property) -> None:
        d, t = c.real(2), c.real(3)
        last = c.real(5, d)
        if d <= 0:
            prop.refused = tr("průřez nemá všechny rozměry")
            return

        def at(s: float):
            now = d + (last - d) * s
            return NASTRAN["TUBE"][1]((now / 2, now / 2 - t if t else 0.0))
        prop.profile = at

    # ── prvky ───────────────────────────────────────────────────────────────

    def shells(self) -> list[Shells]:
        out = []
        for kind, (n, off, flag, first) in _SHELLS.items():
            rows = self.cards.get(kind, [])
            if not rows:
                continue
            nodes = np.empty((len(rows), n), dtype=int)
            prop = np.empty(len(rows), dtype=int)
            corners = 3 if n in (3, 6) else 4
            t, shift = np.full((len(rows), corners), np.nan), np.zeros(len(rows))
            for i, c in enumerate(rows):
                f = c.fields
                ids = f[2:2 + n]
                nodes[i] = [self._node(whole(g)) if g and g != "0" else NONE for g in ids + [""] * (n - len(ids))]
                prop[i] = p = self._property("shell", c.int(1, c.int(0)))
                if len(f) > off and f[off]:
                    shift[i] = number(f[off])
                if len(f) > first and any(f[first:first + corners]):
                    scale = 1.0
                    if c.int(flag) == 1:
                        scale = self.properties[p].t or math.nan
                    t[i] = [number(x) * scale if x else math.nan for x in
                            (f[first:first + corners] + [""] * corners)[:corners]]
            if (nodes[:, :corners] == NONE).any():
                raise FemError(tr("Prvek {kind} nemá všechny rohové uzly.", kind=kind))
            out.append(Shells(nodes, prop, t, shift))
        return out

    def _orientation(self, c: Card, usual: Card, a: int) -> np.ndarray:
        source = c if any(c.text(i) for i in (4, 5, 6)) else usual
        first = source.text(4)
        if first and not any(source.text(i) for i in (5, 6)) and first.isdigit():
            return self._grid(int(first)) - self.points[a]
        v = np.array(source.reals(4, 3))
        flags = (c.text(7) or usual.text(7)).upper()
        return v if flags[:1] == "B" else self._turned(a, v)

    def bars(self) -> list[Bars]:
        ends, prop, up, offsets = [], [], [], []
        for kind in ("CBAR", "CBEAM", "CROD", "CTUBE", "CONROD"):
            usual = self.cards.get({"CBAR": "BAROR", "CBEAM": "BEAMOR"}.get(kind, ""), [Card("", [], 0)])[0]
            for c in self.cards.get(kind, ()):
                first = 1 if kind == "CONROD" else 2
                a, b = self._node(c.int(first)), self._node(c.int(first + 1))
                shift, v = np.zeros((2, 3)), np.zeros(3)
                if kind == "CONROD":
                    self._add(kind, c.int(0), Property(f"CONROD {c.int(0)}", c.text(0),
                                                       refused=area_only(c.real(4))))
                    prop.append(self.where[kind, c.int(0)])
                else:
                    prop.append(self._property(kind, c.int(1, usual.int(1) or c.int(0))))
                if kind in ("CBAR", "CBEAM"):
                    v = self._orientation(c, usual, a)
                    if any(c.fields[10:16]):
                        shift = self._offsets(c, usual, a, b, v)
                ends.append((a, b))
                up.append(v)
                offsets.append(shift)
        if not ends:
            return []
        return [Bars(np.array(ends), np.array(prop), np.array(up), np.array(offsets))]

    def _offsets(self, c: Card, usual: Card, a: int, b: int, v: np.ndarray) -> np.ndarray:
        flags = ((c.text(7) or usual.text(7)).upper() + "GGG")[:3]
        out = []
        for node, i, flag in ((a, 10, flags[1]), (b, 13, flags[2])):
            w = np.array(c.reals(i, 3))
            if flag == "O":                      # v osách prvku
                x = self.points[b] - self.points[a]
                z = np.cross(x, v)
                axes = np.array([x, np.cross(z, x), z])
                out.append(w @ (axes / np.linalg.norm(axes, axis=1, keepdims=True)))
            else:
                out.append(self._turned(node, w))
        return np.array(out)

    def others(self) -> list[Other]:
        return [Other(kind, np.array([[self._node(c.int(2 + k)) for k in range(n)] for c in self.cards[kind]]))
                for kind, n in _OTHERS.items() if kind in self.cards]


def read_nastran(path: Path) -> FemModel:
    names: dict[int, str] = {}
    unknown: dict[str, int] = {}
    lines = read_lines(path, _include)
    cards = list(_cards(lines, names, unknown))
    if not cards:
        raise FemError(tr("V souboru nejsou data modelu pro Nastran."))
    try:
        reader = _Reader(cards, names)
        reader.read_properties()
        shells, bars, others = reader.shells(), reader.bars(), reader.others()
    except IndexError:
        raise FemError(tr("Soubor je poškozený: {where}.", where=path.name)) from None
    return FemModel(path.name, reader.points, reader.properties, shells, bars, others, unknown)


def _include(lines: list[str], i: int) -> tuple[str, int] | None:
    """Jméno vloženého souboru a počet řádků, na kterých je napsané."""
    if not re.match(r"\s*INCLUDE\b", lines[i], re.I):
        return None
    text, n = re.sub(r"^\s*INCLUDE\s*", "", lines[i], flags=re.I).strip(), 1
    if text[:1] in ("'", '"'):
        while text.count(text[0]) < 2 and i + n < len(lines) and n < 20:
            text += lines[i + n].strip()
            n += 1
        text = text[1:].split(text[0])[0]
    return text, n
