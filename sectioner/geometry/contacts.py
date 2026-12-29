"""Dotyky, mezery a překryvy mezi tělesy."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

import shapely
from shapely.geometry.base import BaseGeometry

from .tolerances import GAP, JOIN, WELD


@dataclass(frozen=True)
class Contact:
    """``size`` je délka dotyku, šířka mezery, nebo plocha překryvu."""
    a: str
    b: str
    kind: Literal["touch", "gap", "overlap"]
    size: float
    where: tuple[float, float]


def _classify(a: str, b: str, ga: BaseGeometry, gb: BaseGeometry) -> Contact | None:
    distance = ga.distance(gb)
    if distance > GAP:
        return None
    if distance > JOIN:
        middle = shapely.shortest_line(ga, gb).centroid
        return Contact(a, b, "gap", distance, (middle.x, middle.y))
    common = ga.intersection(gb)
    if not common.buffer(-JOIN / 2).is_empty:
        c = common.representative_point()
        return Contact(a, b, "overlap", common.area, (c.x, c.y))
    strip = ga.buffer(WELD, join_style="mitre").intersection(gb.buffer(WELD, join_style="mitre"))
    c = strip.representative_point() if not strip.is_empty else shapely.shortest_line(ga, gb).centroid
    return Contact(a, b, "touch", strip.area / _strip_width(distance, common.area, strip), (c.x, c.y))


def _strip_width(distance: float, common: float, strip: BaseGeometry) -> float:
    """Šířka pásku, který po rozšíření zbude mezi doléhajícími plochami."""
    if distance > 0:
        return max(2 * WELD - distance, 1e-6)
    length = strip.length / 2
    return 2 * WELD + (common / length if length else 0.0)


def find_contacts(solids: Mapping[str, BaseGeometry]) -> list[Contact]:
    names = list(solids)
    geoms = [solids[n] for n in names]
    if len(geoms) < 2:
        return []
    tree = shapely.STRtree(geoms)
    left, right = tree.query(geoms, predicate="dwithin", distance=GAP)
    pairs = sorted((i, j) for i, j in zip(left, right, strict=True) if i < j)
    found = [_classify(names[i], names[j], geoms[i], geoms[j]) for i, j in pairs]
    return [c for c in found if c]


def groups(names: list[str], pairs: list[tuple[str, str]]) -> list[list[str]]:
    """Skupiny jmen propojených dvojicemi, v původním pořadí."""
    leader = {n: n for n in names}

    def find(n: str) -> str:
        while leader[n] != n:
            n = leader[n]
        return n
    for a, b in pairs:
        leader[find(b)] = find(a)
    out: dict[str, list[str]] = {}
    for n in names:
        out.setdefault(find(n), []).append(n)
    return list(out.values())
