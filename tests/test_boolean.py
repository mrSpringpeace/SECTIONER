import math

import pytest
from builders import at, doc, on_edge, on_point, part

from sectioner.geometry.boolean import apply_operation, to_polygon, weld
from sectioner.model.document import Operation
from sectioner.model.edit import delete_part
from sectioner.model.resolve import resolve


def plate_with_hole():
    d = doc(part("plate", "rect", b=60, h=10),
            part("hole", "circle", on_point("plate", "centroid", "centroid"), d=5))
    d.operations["op"] = Operation("op", "Díra", "difference", "plate", ["hole"])
    return d


def area(geom):
    return geom.area


def test_hole_in_a_plate():
    r = resolve(plate_with_hole())
    assert r.errors == {} and list(r.assembly.items) == ["op"]
    assert r.assembly.items["op"].area == pytest.approx(600 - math.pi * 6.25, rel=1e-5)


def test_union_and_intersection():
    d = doc(part("a", "rect", b=10, h=10), part("b", "rect", at(5, 0), b=10, h=10))
    d.operations["op"] = Operation("op", "O", "union", "a", ["b"])
    assert resolve(d).assembly.items["op"].area == pytest.approx(150)
    d.operations["op"].kind = "intersection"
    assert resolve(d).assembly.items["op"].area == pytest.approx(50)


def test_operations_can_be_nested():
    d = plate_with_hole()
    d.parts["slot"] = part("slot", "rect", at(20, 0), b=4, h=20)
    d.operations["op2"] = Operation("op2", "Zářez", "difference", "op", ["slot"])
    r = resolve(d)
    assert list(r.assembly.items) == ["op2"]
    assert r.assembly.items["op2"].area == pytest.approx(600 - math.pi * 6.25 - 40, rel=1e-5)


def test_operation_problems_are_reported():
    d = plate_with_hole()
    d.operations["op"].kind = "intersection"
    d.parts["hole"].placement = at(500, 0)
    assert "op" in resolve(d).errors                     # nic nezbylo
    d = plate_with_hole()
    d.operations["op2"] = Operation("op2", "X", "union", "op", ["op3"])
    d.operations["op3"] = Operation("op3", "Y", "union", "op2", ["plate"])
    assert {"op2", "op3"} <= set(resolve(d).errors)      # kruh
    d = plate_with_hole()
    d.parts["hole"].dims["d"] = "x"
    assert {"hole", "op"} <= set(resolve(d).errors)
    d = plate_with_hole()
    d.operations["op2"] = Operation("op2", "X", "union", "plate", ["op"])
    assert "op2" in resolve(d).errors                    # díl použitý dvakrát


def test_deleting_an_operand_dissolves_the_operation():
    d = plate_with_hole()
    delete_part(d, resolve(d), "hole")
    assert d.operations == {} and list(resolve(d).assembly.items) == ["plate"]


def test_anchor_on_removed_material_is_a_warning():
    d = doc(part("plate", "rect", b=60, h=4),
            part("hole", "circle", on_point("plate", "centroid", "centroid"), d=5),
            part("strap", "rect", on_edge("plate", "top", "bottom.mid"), b=2, h=1))
    assert resolve(d).assembly.unsupported == []
    d.operations["op"] = Operation("op", "Díra", "difference", "plate", ["hole"])
    r = resolve(d)
    assert r.errors == {} and r.assembly.unsupported == ["strap"]
    d.parts["strap"].placement.d1 = "10"
    assert resolve(d).assembly.unsupported == []


def test_apply_operation_keeps_only_areas():
    a, b = (to_polygon(resolve(doc(part("p", "rect", at(y, 0), b=10, h=10))).parts["p"].region) for y in (0, 10))
    assert apply_operation("intersection", a, [b]).is_empty
    assert len(weld([a, b])) == 1
