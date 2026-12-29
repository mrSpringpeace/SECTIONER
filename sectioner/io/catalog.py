"""Katalog profilů: vestavěné normy a vlastní položky uživatele ve stejném formátu JSON."""
from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Any

from ..i18n import tr
from ..model.expr import format_number
from ..model.shapes import SHAPES, ShapeError, build_shape
from .files import write_text

UNITS = {"mm": 1.0, "in": 25.4}
USER_FILE = "catalog.json"
USER_STANDARD = "Vlastní"


@dataclass(frozen=True)
class CatalogItem:
    """``dims`` jsou v jednotkách ``unit``; ``reference`` jsou údaje z normy v jejím zápisu."""
    standard: str
    code: str
    kind: str
    dims: dict[str, float]
    unit: str = "mm"
    reference: dict[str, str] = field(default_factory=dict)
    note: str = ""

    def dims_mm(self) -> dict[str, str]:
        return {k: format_number(v * UNITS[self.unit]) for k, v in self.dims.items()}


def _item(raw: Any, head: Mapping[str, Any]) -> CatalogItem:
    kind = raw.get("kind", head.get("kind"))
    unit = raw.get("unit", head.get("unit", "mm"))
    dims = {str(k): float(v) for k, v in raw["dims"].items()}
    if kind not in SHAPES or unit not in UNITS or not isinstance(raw["code"], str):
        raise ValueError
    build_shape(kind, dims)
    return CatalogItem(str(head["standard"]), raw["code"], kind, dims, unit,
                       {str(k): str(v) for k, v in raw.get("reference", {}).items()}, str(raw.get("note", "")))


def _read(name: str, text: str, warnings: list[str]) -> list[CatalogItem]:
    try:
        data = json.loads(text)
        rows, standard = data["items"], data["standard"]
        if not isinstance(rows, list) or not isinstance(standard, str):
            raise ValueError
    except (ValueError, KeyError, TypeError, RecursionError):
        warnings.append(tr("Katalog {name} nejde načíst.", name=name))
        return []
    out = []
    for i, raw in enumerate(rows, 1):
        try:
            out.append(_item(raw, data))
        except (ShapeError, ValueError, KeyError, TypeError, AttributeError):
            warnings.append(tr("Katalog {name}: položka {i} je chybná.", name=name, i=i))
    return out


def load_catalog(user_dir: Path | None = None) -> tuple[list[CatalogItem], list[str]]:
    """Všechny položky a varování o souborech, které nešly načíst."""
    items: list[CatalogItem] = []
    warnings: list[str] = []
    builtin = sorted(resources.files("sectioner").joinpath("data").iterdir(), key=lambda f: f.name)
    user = sorted(user_dir.glob("*.json")) if user_dir and user_dir.is_dir() else []
    for f in [*(f for f in builtin if f.name.endswith(".json")), *user]:
        try:
            text = f.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            warnings.append(tr("Katalog {name} nejde načíst.", name=f.name))
            continue
        items += _read(f.name, text, warnings)
    return items, warnings


def save_user_item(user_dir: Path, item: CatalogItem) -> None:
    """Přidá položku do vlastního katalogu; stejné označení se přepíše."""
    path = user_dir / USER_FILE
    data: dict[str, Any] = {"standard": USER_STANDARD, "items": []}
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            data["items"] = [i for i in data["items"] if i["code"] != item.code]
        except (ValueError, KeyError, TypeError):
            raise ValueError(tr("Vlastní katalog {name} je poškozený, položku nejde přidat.", name=path)) from None
    data["items"].append({"code": item.code, "kind": item.kind, "unit": item.unit, "dims": item.dims})
    user_dir.mkdir(parents=True, exist_ok=True)
    write_text(path, json.dumps(data, ensure_ascii=False, indent=1) + "\n")
