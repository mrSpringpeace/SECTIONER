import math

import pytest
from builders import at, doc, on_edge, on_point, part

from sectioner.model.document import CustomPoint, GeomRef, ModelError
from sectioner.model.edit import (
    delete_parameter,
    delete_part,
    dependents,
    move_by,
    rebase,
    rename_parameter,
    set_placement,
)
from sectioner.model.resolve import resolve


def stack(base_h="3", **params):
    return doc(part("base", "rect", b=60, h=base_h),
               part("strap", "rect", on_edge("base", "top", "bottom.mid"), b=40, h=2), **params)


def test_strap_follows_thickness_of_the_part_below():
    d = stack()
    before = resolve(d).parts["strap"].points["bottom.mid"]
    d.parts["base"].dims["h"] = "5"
    after = resolve(d).parts["strap"].points["bottom.mid"]
    assert before == pytest.approx((0, 1.5))
    assert after[1] - before[1] == pytest.approx(1.0)


def test_offsets_from_the_named_end_of_the_edge():
    d = doc(part("base", "rect", b=60, h=4),
            part("p", "rect", on_edge("base", "top", "centroid", 5, 1, datum="a"), b=2, h=2))
    assert resolve(d).parts["p"].points["centroid"] == pytest.approx((-25, 3))


def test_origin_and_point_offsets_use_global_axes():
    d = doc(part("a", "rect", at(10, 20, 30), b=6, h=4),
            part("b", "rect", on_point("a", "corner_tr", "corner_bl", 1, 2), b=6, h=4))
    r = resolve(d)
    corner = r.parts["a"].points["corner_tr"]
    assert r.parts["b"].points["corner_bl"] == pytest.approx((corner[0] + 1, corner[1] + 2))
    assert r.parts["b"].transform.angle == 0


@pytest.mark.parametrize("mirror", [False, True])
@pytest.mark.parametrize("edge", ["bottom", "right", "top", "left"])
def test_positive_offset_leaves_the_material(edge, mirror):
    d = doc(part("base", "rect", at(3, 4, 25, mirror=mirror), b=60, h=4),
            part("p", "circle", on_edge("base", edge, "centroid", 0, 5), d=1))
    r = resolve(d)
    e, c = r.parts["base"].edges[edge], r.parts["base"].points["centroid"]
    p = r.parts["p"].points["centroid"]
    assert math.dist(p, e.mid) == pytest.approx(5)
    assert math.dist(p, c) > math.dist(e.mid, c)


POSES = [at(12, -7, 0), at(12, -7, 37), at(12, -7, 37, mirror=True)]
TARGETS = [
    dict(kind="origin", target=None),
    dict(kind="point", target=GeomRef("base", "fillet.center")),
    dict(kind="edge", target=GeomRef("base", "web_out"), relative_angle=True),
    dict(kind="edge", target=GeomRef("base", "flange_in"), datum="a", relative_angle=False),
    dict(kind="edge", target=GeomRef("base", "fillet"), datum="b", relative_angle=True),
    dict(kind="edge", target=GeomRef("base", "toe_h"), relative_angle=True),
]


@pytest.mark.parametrize("base_mirror", [False, True])
@pytest.mark.parametrize("target", TARGETS)
@pytest.mark.parametrize("ref", ["centroid", "heel", "bend_in.center", "web_end.a"])
@pytest.mark.parametrize("pose", POSES)
def test_rebase_does_not_move_the_part(pose, ref, target, base_mirror):
    d = doc(part("base", "ext_l", at(1, 2, 15, mirror=base_mirror), h=40, b=30, tw=3, tf=2, r1=4),
            part("p", "bent_l", pose, h=20, b=15, t=1.5, r=3))
    before = resolve(d).parts["p"]
    d.parts["p"].placement = rebase(d, resolve(d), "p", ref=ref, **target)
    after = resolve(d).parts["p"]
    for name in ("heel", "tip_h", "tip_v"):
        assert after.points[name] == pytest.approx(before.points[name], abs=1e-7)
    assert after.transform.mirror == before.transform.mirror


def test_rebase_keeps_expressions_that_still_hold():
    d = stack(t=3)
    d.parts["strap"].placement.d2 = "t-3"
    p = rebase(d, resolve(d), "strap", ref="bottom.a")
    assert p.d2 == "t-3" and float(p.d1) == pytest.approx(20)   # u spodní hrany je konec a vpravo


def test_mirrored_part_with_expression_dimension():
    d = doc(part("p", "ext_l", at(0, 0, 0, mirror=True, ref="heel"), h="10*t", b=20, tw="t", tf="t", r1=0), t=2)
    p = resolve(d).parts["p"]
    assert p.points["tip_h"] == pytest.approx((-20, 0))
    assert p.moments.A == pytest.approx(2 * (20 + 20 - 2) - 2 * 4 * (1 - math.pi / 4))


def test_cycle_is_rejected_with_names():
    d = doc(part("a", "rect", on_edge("b", "top", "bottom.mid"), "Příložka 1", b=1, h=1),
            part("b", "rect", on_edge("a", "top", "bottom.mid"), "Příložka 2", b=1, h=1),
            part("c", "rect", b=1, h=1))
    r = resolve(d)
    assert "Příložka 1" in r.errors["a"] and "Příložka 2" in r.errors["a"]
    assert set(r.parts) == {"c"}


def test_parameter_cycle_and_chain():
    r = resolve(doc(a="b+1", b="2*c", c=3))
    assert r.values == {"a": 7, "b": 6, "c": 3}
    r = resolve(doc(a="b", b="a", c="a+1"))
    assert {"param:a", "param:b", "param:c"} <= set(r.errors)


def test_bad_expression_is_reported_on_the_part_and_its_dependents():
    d = stack(base_h="3*")
    r = resolve(d)
    assert set(r.errors) == {"base", "strap"} and r.parts == {}


def test_missing_target_name():
    d = stack()
    d.parts["strap"].placement.target = GeomRef("base", "nothing")
    assert "nothing" in resolve(d).errors["strap"]
    d.parts["strap"].placement.target = GeomRef("gone", "top")
    assert "strap" in resolve(d).errors


def test_anchor_survives_zero_fillet():
    d = doc(part("base", "ext_l", h=40, b=30, tw=3, tf=3, r1=4),
            part("p", "circle", on_edge("base", "fillet", "centroid", 1, 5), d=2))
    d.parts["base"].dims["r1"] = "0"
    assert resolve(d).errors == {}


def test_custom_point_lands_on_the_target():
    rivet = CustomPoint("nýt", "left.mid", "7", "0")
    d = doc(part("p", "rect", at(100, 50, 30, ref="nýt"), points=[rivet], b=30, h=4))
    p = resolve(d).parts["p"]
    assert p.points["nýt"] == pytest.approx((100, 50))
    assert math.dist(p.points["nýt"], p.points["left.mid"]) == pytest.approx(7)
    c = p.points["centroid"]
    assert c == pytest.approx((100 + 8 * math.cos(math.radians(30)), 50 + 8 * math.sin(math.radians(30))))


# úpravy --------------------------------------------------------------------

def test_rename_parameter_everywhere():
    d = stack(base_h="2*t", t=1.5, u="t+1")
    d.parts["strap"].placement.d1 = "t"
    d.parts["strap"].points.append(CustomPoint("x", "centroid", "t", "0"))
    rename_parameter(d, "t", "tl")
    assert d.parameters == {"tl": "1.5", "u": "tl+1"} and list(d.parameters) == ["tl", "u"]
    assert d.parts["base"].dims["h"] == "2*tl"
    assert d.parts["strap"].placement.d1 == "tl" and d.parts["strap"].points[0].dy == "tl"
    with pytest.raises(ModelError):
        rename_parameter(d, "tl", "u")
    with pytest.raises(ModelError):
        rename_parameter(d, "tl", "1x")


def test_used_parameter_cannot_be_deleted():
    d = stack(base_h="2*t", t=1.5, u=1)
    with pytest.raises(ModelError, match="base"):
        delete_parameter(d, "t")
    delete_parameter(d, "u")
    assert list(d.parameters) == ["t"]


def test_deleting_a_target_leaves_dependents_in_place():
    d = stack()
    before = resolve(d).parts["strap"].points["bottom.mid"]
    assert dependents(d, "base") == ["strap"]
    delete_part(d, resolve(d), "base")
    r = resolve(d)
    assert r.errors == {} and d.parts["strap"].placement.kind == "origin"
    assert r.parts["strap"].points["bottom.mid"] == pytest.approx(before)


def test_move_changes_numbers_but_not_expressions():
    d = stack(t=2)
    d.parts["strap"].placement.d1 = "2*t"
    p = move_by(d, resolve(d), "strap", 5, 3)
    assert p.d1 == "2*t" and float(p.d2) == pytest.approx(3)
    assert p.kind == "edge"


def test_move_along_an_arc_follows_it():
    d = doc(part("base", "circle", d=100),
            part("p", "rect", on_edge("base", "rim", "bottom.mid", datum="b"), b=4, h=2))
    start = resolve(d).parts["p"].points["bottom.mid"]
    assert start == pytest.approx((50, 0))
    d.parts["p"].placement = move_by(d, resolve(d), "p", -50, 50)
    p = resolve(d).parts["p"]
    assert p.points["bottom.mid"] == pytest.approx((0, 50), abs=1e-6)
    assert p.points["top.mid"] == pytest.approx((0, 52), abs=1e-6)


def test_set_placement_refuses_a_loop():
    d = stack()
    with pytest.raises(ModelError):
        set_placement(d, "base", on_edge("strap", "top", "bottom.mid"))
