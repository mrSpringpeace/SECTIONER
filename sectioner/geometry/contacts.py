"""Dotyky, mezery a překryvy mezi tělesy."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from typing import Literal

import shapely
from shapely.geometry.base import BaseGeometry

from .curves import Pt
from .tolerances import GAP, JOIN

Kind = Literal["touch", "point", "gap", "overlap"]


@dataclass(frozen=True)
class Contact:
    """``size`` je délka dotyku, šířka mezery, nebo plocha překryvu. Dotyk v bodě (``point``) díly nespojí."""
    a: str
    b: str
    kind: Kind
    size: float
    where: Pt


def _touching_line(ga: BaseGeometry, gb: BaseGeometry, reach: float) -> BaseGeometry:
    """Část okraje jednoho tělesa, která leží do vzdálenosti ``reach`` od druhého; vybere se kratší."""
    (a0, b0, a1, b1), (c0, d0, c1, d1) = ga.bounds, gb.bounds
    window = (max(a0, c0) - reach, max(b0, d0) - reach, min(a1, c1) + reach, min(b1, d1) + reach)
    wide = (window[0] - 3 * reach, window[1] - 3 * reach, window[2] + 3 * reach, window[3] + 3 * reach)

    def one(p: BaseGeometry, q: BaseGeometry) -> BaseGeometry:
        near = shapely.clip_by_rect(q, *wide).buffer(reach, join_style="mitre")
        return shapely.clip_by_rect(p.boundary, *window).intersection(near)
    return min(one(ga, gb), one(gb, ga), key=lambda line: line.length)


@lru_cache(maxsize=4096)
def _classify(ga: BaseGeometry, gb: BaseGeometry) -> tuple[Kind, float, Pt] | None:
    """Vztah dvou těles; při tažení se z dílů, které se nehýbou, nepočítá znovu."""
    distance = ga.distance(gb)
    if distance > GAP:
        return None
    if distance > JOIN:
        middle = shapely.shortest_line(ga, gb).centroid
        return ("gap", distance, (middle.x, middle.y))
    common = ga.intersection(gb)
    if not common.buffer(-JOIN / 2).is_empty:
        c = common.representative_point()
        return ("overlap", common.area, (c.x, c.y))
    line = _touching_line(ga, gb, distance + JOIN)
    # Délka doléhající plochy na dosahu nezávisí. Dotyk rohem nebo dvou oblouků s ním roste.
    if line.length < 0.7 * _touching_line(ga, gb, distance + 4 * JOIN).length:
        c = shapely.shortest_line(ga, gb).centroid
        return ("point", distance, (c.x, c.y))
    longest = max(getattr(shapely.line_merge(line), "geoms", [shapely.line_merge(line)]), key=lambda g: g.length)
    c = longest.interpolate(0.5, normalized=True)
    return ("touch", line.length, (c.x, c.y))


def find_contacts(solids: Mapping[str, BaseGeometry]) -> list[Contact]:
    names = list(solids)
    geoms = [solids[n] for n in names]
    if len(geoms) < 2:
        return []
    tree = shapely.STRtree(geoms)
    left, right = tree.query(geoms, predicate="dwithin", distance=GAP)
    pairs = sorted((i, j) for i, j in zip(left, right, strict=True) if i < j)
    found = [(names[i], names[j], _classify(geoms[i], geoms[j])) for i, j in pairs]
    return [Contact(a, b, *c) for a, b, c in found if c]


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
