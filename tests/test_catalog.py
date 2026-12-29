import json

import pytest

from sectioner.io.catalog import CatalogItem, load_catalog, save_user_item
from sectioner.model.shapes import build_shape

ITEMS, WARNINGS = load_catalog()


def computed(item):
    """Plocha, poloha těžiště od paty a momenty v osách programu, v jednotkách normy."""
    shape = build_shape(item.kind, item.dims)
    m, outer = shape.moments, shape.region.outer
    cy, cz = m.centroid
    c = m.shifted(-cy, -cz)
    return {"A": c.A, "ey": cy + outer.support((-1, 0)), "ez": cz + outer.support((0, -1)),
            "Iy": c.Iyy, "Iz": c.Izz}


def test_every_standard_is_there():
    assert WARNINGS == []
    standards = {i.standard for i in ITEMS}
    assert {"AND10133", "AND10134", "AND10136", "AND10137", "AND10138"} <= standards
    assert len({i.code for i in ITEMS}) == len(ITEMS) >= 300


@pytest.mark.parametrize("item", ITEMS, ids=lambda i: i.code)
def test_dimensions_reproduce_the_printed_values(item):
    got, off = computed(item), []
    assert item.reference
    for key, printed in item.reference.items():
        limit = 0.01 if key in ("A", "ey", "ez") else 0.02
        last_place = 10.0 ** -len(printed.partition(".")[2])
        if abs(float(printed) - got[key]) > max(limit * got[key], last_place):
            off.append(key)
    assert bool(off) == bool(item.note), off
    for key in off:
        assert key in item.note.split()      # poznámka jmenuje veličinu, která v normě nesedí


def test_conversion_to_millimetres():
    item = next(i for i in ITEMS if i.code == "AND10133-0401")
    assert item.dims_mm() == {"h": "12.7", "b": "12.7", "tw": "1.6002", "tf": "1.6002", "r1": "1.6002"}


def test_user_items(tmp_path):
    folder = tmp_path / "catalog"
    item = CatalogItem("Vlastní", "L 20x20x2", "ext_l", {"h": 20, "b": 20, "tw": 2, "tf": 2, "r1": 2})
    save_user_item(folder, item)
    save_user_item(folder, CatalogItem("", "b", "rect", {"b": 1, "h": 2}))
    save_user_item(folder, item)
    items, warnings = load_catalog(folder)
    assert warnings == [] and [i.code for i in items[len(ITEMS):]] == ["b", "L 20x20x2"]
    assert items[-1] == item


@pytest.mark.parametrize("content", ["{", "[]", "{}", '{"standard": "x", "items": 5}'])
def test_broken_user_file_does_not_stop_the_rest(tmp_path, content):
    (tmp_path / "bad.json").write_text(content, encoding="utf-8")
    good = {"standard": "x", "items": [{"code": "ok", "kind": "rect", "dims": {"b": 1, "h": 2}},
                                       {"code": "ko", "kind": "rect", "dims": {"b": -1, "h": 2}}, 7]}
    (tmp_path / "good.json").write_text(json.dumps(good), encoding="utf-8")
    items, warnings = load_catalog(tmp_path)
    assert [i.code for i in items[len(ITEMS):]] == ["ok"] and len(warnings) == 3


def test_broken_user_file_is_never_overwritten(tmp_path):
    path = tmp_path / "catalog.json"
    path.write_text("{", encoding="utf-8")
    with pytest.raises(ValueError):
        save_user_item(tmp_path, CatalogItem("", "b", "rect", {"b": 1, "h": 2}))
    assert path.read_text(encoding="utf-8") == "{"
