"""Převod na mnohoúhelníky, boolovské operace a spojování dotýkajících se těles."""
from __future__ import annotations

from collections.abc import Iterable, Sequence

import shapely
from shapely.geometry import MultiPolygon, Polygon
from shapely.geometry.base import BaseGeometry

from .curves import Region, Tol
from .tolerances import CHORD, PINCH, WELD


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


def as_area(geom: BaseGeometry) -> BaseGeometry:
    found = pieces(geom)
    return found[0] if len(found) == 1 else MultiPolygon(found)


def apply_operation(kind: str, target: BaseGeometry, tools: Sequence[BaseGeometry]) -> BaseGeometry:
    other = shapely.union_all(list(tools))
    if kind == "union":
        # těsně sousedící operandy mají být jedno těleso i přes zaokrouhlení
        return as_area(MultiPolygon(weld([*pieces(target), *pieces(other)])))
    if kind == "difference":
        return as_area(target.difference(other))
    if kind == "intersection":
        return as_area(target.intersection(other))
    raise ValueError(kind)


def weld(polygons: Iterable[BaseGeometry]) -> list[Polygon]:
    """Spojí tělesa, která na sebe doléhají s vůlí do JOIN. Dotyk rohem nespojí."""
    grown = shapely.union_all([p.buffer(WELD, join_style="mitre") for p in polygons])
    # o nepatrně větší zúžení přetrhne styk v jediném bodě; díly se pak vrací na míru každý zvlášť
    shrunk = grown.buffer(-WELD - PINCH, join_style="mitre")
    return [q for p in pieces(shrunk) for q in pieces(p.buffer(PINCH, join_style="mitre"))]
