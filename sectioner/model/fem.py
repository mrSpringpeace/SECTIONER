"""Konečněprvkový model přečtený ze vstupního souboru řešiče. Délky jsou v jednotkách toho souboru."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field, replace

import numpy as np

from ..geometry.curves import Pt

NONE = -1            # chybějící uzel


@dataclass(frozen=True)
class Profile:
    """Průřez prutu ve svých osách: první vodorovně vpravo, druhá svisle nahoru.

    ``kind`` je tvar programu s rozměry ``dims``, natočený o ``turn`` čtvrtin otočky. Obecné tvary mají
    místo rozměrů body: ``outline`` obrys a díry, ``line`` střednici, ``net`` úsečky s tloušťkami.
    ``axis`` je místo, kterým prochází osa prutu.
    """
    kind: str
    dims: dict[str, float] = field(default_factory=dict)
    turn: int = 0
    loops: tuple[tuple[Pt, ...], ...] = ()
    closed: bool = True
    thickness: tuple[float, ...] = ()
    axis: Pt | str = "centroid"                  # nebo „shear“, střed smyku

    def scaled(self, k: float) -> Profile:
        return replace(self, dims={name: v * k for name, v in self.dims.items()},
                       loops=tuple(tuple((y * k, z * k) for y, z in loop) for loop in self.loops),
                       thickness=tuple(t * k for t in self.thickness),
                       axis=self.axis if isinstance(self.axis, str) else (self.axis[0] * k, self.axis[1] * k))


@dataclass
class Property:
    """Vlastnost prvků. ``t`` je tloušťka skořepiny, None když ji soubor neuvádí.

    Střednice leží od uzlů ve směru normály o ``shift`` + ``ratio`` · tloušťka.
    """
    label: str                                   # druh a číslo, třeba „PSHELL 101“
    key: str                                     # základ jména parametru
    name: str = ""
    t: float | None = None
    shift: float = 0.0
    ratio: float = 0.0
    material: str = ""
    note: str = ""                               # co má uživatel o vlastnosti vědět
    refused: str = ""                            # proč prvky nejde převzít
    profile: Callable[[float], Profile] | None = None    # průřez prutu v poměrné délce

    def scaled(self, k: float) -> Property:
        make = self.profile
        return replace(self, t=None if self.t is None else self.t * k, shift=self.shift * k,
                       profile=make and (lambda s: make(s).scaled(k)))

    @property
    def title(self) -> str:
        return f"{self.name} ({self.label})" if self.name else self.label


@dataclass
class Shells:
    """Skořepiny se stejným počtem uzlů: 3, 4, 6 nebo 8, napřed rohy."""
    nodes: np.ndarray
    prop: np.ndarray                             # pořadí vlastnosti, NONE = žádná
    t: np.ndarray                                # tloušťka v rozích, nan = podle vlastnosti
    shift: np.ndarray                            # odsazení střednice navíc


@dataclass
class Bars:
    """Pruty. ``up`` je směr v rovině první osy a prutu; ``across`` říká, že jde o vodorovnou osu průřezu."""
    ends: np.ndarray
    prop: np.ndarray
    up: np.ndarray
    offsets: np.ndarray                          # posun obou konců od uzlů, tvar (n, 2, 3)
    across: bool = False


@dataclass
class Other:
    """Prvky, které střednici ani průřez nemají; hlásí se, když je rovina protne."""
    label: str
    nodes: np.ndarray                            # doplněné NONE


@dataclass
class FemModel:
    name: str
    points: np.ndarray
    properties: list[Property]
    shells: list[Shells] = field(default_factory=list)
    bars: list[Bars] = field(default_factory=list)
    others: list[Other] = field(default_factory=list)
    unknown: dict[str, int] = field(default_factory=dict)       # prvky neznámého druhu a jejich počet

    def used_points(self) -> np.ndarray:
        """Body, na kterých visí skořepiny a pruty; volné uzly by zkreslily rozměr modelu."""
        rows = [b.nodes.ravel() for b in self.shells] + [b.ends.ravel() for b in self.bars]
        used = np.unique(np.concatenate(rows)) if rows else np.arange(0)
        return self.points[used[used != NONE]]

    def scaled(self, k: float) -> FemModel:
        """Tentýž model v jiných jednotkách délky."""
        if k == 1:
            return self
        return replace(
            self, points=self.points * k, properties=[p.scaled(k) for p in self.properties],
            shells=[replace(b, t=b.t * k, shift=b.shift * k) for b in self.shells],
            bars=[replace(b, offsets=b.offsets * k) for b in self.bars])

    @property
    def size(self) -> int:
        return sum(len(b.nodes) for b in self.shells) + sum(len(b.ends) for b in self.bars)
