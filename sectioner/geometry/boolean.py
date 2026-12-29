"""Převod na mnohoúhelníky, boolovské operace a spojování dotýkajících se těles."""
from __future__ import annotations

from collections.abc import Iterable, Sequence

import shapely
from shapely.geometry import MultiPolygon, Polygon
from shapely.geometry.base import BaseGeometry

from .contacts import find_contacts, groups
from .curves import Region, Tol
from .tolerances import CHORD, JOIN, PINCH, WELD


def fine(radius: float) -> float:
    """Odchylka pro výpočet: plocha kruhu vyjde s chybou zhruba 1e-5."""
    return min(CHORD, radius * 1e-5)


def to_polygon(region: Region, tol: Tol = fine) -> Polygon:
    return Polygon(region.outer.flatten(tol), [h.flatten(tol) for h in region.holes])


def pieces(geom: BaseGeometry) -> list[Polygon]:
    """Plošné části výsledku; zbytkové úsečky a body z operací se zahodí."""
    parts = getattr(geom, "geoms", [geom])
    return [p for g in parts for p in ([g] if isinstance(g, Polygon) else pieces(g) if hasattr(g, "geoms") else [])
            if p.area > 1e-9]


def _solid(geom: BaseGeometry) -> BaseGeometry:
    """Výsledek bez šupin mezi oblouky, které leží na sobě, ale jsou jinak rozdělené."""
    return MultiPolygon([p for p in pieces(geom) if not p.buffer(-WELD).is_empty])


def as_area(geom: BaseGeometry) -> BaseGeometry:
    found = pieces(geom)
    return found[0] if len(found) == 1 else MultiPolygon(found)


def apply_operation(kind: str, target: BaseGeometry, tools: Sequence[BaseGeometry]) -> BaseGeometry:
    other = shapely.union_all(list(tools))
    if kind == "union":
        # těsně sousedící operandy mají být jedno těleso i přes zaokrouhlení
        return as_area(MultiPolygon(join([*pieces(target), *pieces(other)])))
    if kind == "difference":
        return as_area(_solid(target.difference(other)))
    if kind == "intersection":
        return as_area(_solid(target.intersection(other)))
    raise ValueError(kind)


def weld(polygons: Iterable[BaseGeometry]) -> list[Polygon]:
    """Spojí tělesa, která na sebe doléhají s vůlí do JOIN. Dotyk rohem nespojí."""
    grown = shapely.union_all([p.buffer(WELD, join_style="mitre") for p in polygons])
    # o nepatrně větší zúžení přetrhne styk v jediném bodě; díly se pak vrací na míru každý zvlášť
    shrunk = grown.buffer(-WELD - PINCH, join_style="mitre")
    return [_filled(q) for p in pieces(shrunk) for q in pieces(p.buffer(PINCH, join_style="mitre"))]


def _filled(p: Polygon) -> Polygon:
    """Bez skulin, které zbyly ve spáře mezi dvěma oblouky."""
    holes = [r for r in p.interiors if not Polygon(r).buffer(-JOIN).is_empty]
    return p if len(holes) == len(p.interiors) else Polygon(p.exterior, holes)


def join(polygons: Sequence[Polygon]) -> list[Polygon]:
    """Spojí jen tělesa, která se překrývají nebo na sebe doléhají plochou."""
    solids = {str(i): p for i, p in enumerate(polygons)}
    pairs = [(c.a, c.b) for c in find_contacts(solids) if c.kind in ("touch", "overlap")]
    return [q for g in groups(list(solids), pairs)
            for q in ([solids[g[0]]] if len(g) == 1 else weld([solids[n] for n in g]))]
