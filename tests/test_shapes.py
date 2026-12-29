import math

import pytest

from sectioner.calc.area import region_moments
from sectioner.model.shapes import SHAPES, ShapeError, build_shape

# rozměry [in] a hodnoty opsané z norem AND10133, 10136, 10137 a 10138:
# plocha, Iyy (k vodorovné ose), Izz (ke svislé ose)
AND_CASES = [
    ("ext_l", dict(h=.75, b=.75, tw=.094, tf=.094, r1=.094, r2=.094), .130, .0063, .0063),
    ("ext_l", dict(h=2., b=2., tw=.094, tf=.094, r1=.25, r2=.094), .377, .1436, .1436),
    ("ext_t", dict(h=1.25, b=1.5, tw=.125, tf=.125, r1=.125, r2=.125, r3=.0625), .326, .0449, .0319),
    ("ext_u", dict(h=.75, b=.375, tw=.05, tf=.05, r1=.094, r2=.05), .0727, .0060, .0009),
    ("ext_z", dict(h=.5, b_top=.625, b_bot=.625, tw=.05, tf=.05, r1=.094, r2=.05), .0852, .0035, .0068),
]


def central(shape):
    m = region_moments(shape.region)
    y, z = m.centroid
    return m.A, m.shifted(-y, -z).Iyy, m.shifted(-y, -z).Izz


@pytest.mark.parametrize("kind, dims, A, Iyy, Izz", AND_CASES)
def test_extrusions_match_the_standard(kind, dims, A, Iyy, Izz):
    got = central(build_shape(kind, dims))
    assert got[0] == pytest.approx(A, rel=0.01)
    assert got[1] == pytest.approx(Iyy, abs=1.01e-4)
    assert got[2] == pytest.approx(Izz, abs=1.01e-4)


def test_automatic_toe_radii_follow_the_standard():
    dims = dict(h=1.25, b=1.5, tw=.125, tf=.125, r1=.125)
    full = build_shape("ext_t", dims | dict(r2=.125, r3=.0625))
    assert central(build_shape("ext_t", dims)) == pytest.approx(central(full))


def test_bent_angle_area():
    a = region_moments(build_shape("bent_l", dict(h=30, b=20, t=2, r=3)).region).A
    assert a == pytest.approx(2 * (30 + 20 - 2 * 5) + math.pi / 4 * (5**2 - 3**2))


@pytest.mark.parametrize("kind, dims, developed, bends", [
    ("bent_u", dict(h=40, b_top=20, b_bot=15, t=2, r=3), 40 + 20 + 15, 2),
    ("bent_z", dict(h=40, b_top=20, b_bot=15, t=2, r=3), 40 + 20 + 15, 2),
    # klobouk: stojiny h, vrch b_top, lemy od vnitřní plochy stojiny
    ("bent_hat", dict(h=25, b_top=30, b_lip=14, t=1.5, r=2), 2 * 25 + 30 + 2 * 14, 4),
])
def test_bent_profiles_have_constant_thickness(kind, dims, developed, bends):
    t, r = dims["t"], dims["r"]
    expected = t * (developed - bends * 2 * (r + t)) + bends * math.pi / 4 * ((r + t)**2 - r**2)
    assert region_moments(build_shape(kind, dims).region).A == pytest.approx(expected)


def test_basic_shapes():
    assert central(build_shape("rect", dict(b=60, h=4))) == pytest.approx((240, 320, 72000))
    assert central(build_shape("circle", dict(d=20)))[0] == pytest.approx(math.pi * 100)
    assert central(build_shape("tube", dict(d=20, t=2)))[0] == pytest.approx(math.pi * (100 - 64))


def defaults(kind):
    return {d.key: d.default for d in SHAPES[kind].dims if d.default is not None}


@pytest.mark.parametrize("kind", list(SHAPES))
def test_every_shape_builds_from_its_defaults(kind):
    shape = build_shape(kind, defaults(kind))
    assert shape.region.outer.signed_area > 0
    assert region_moments(shape.region).A > 0
    for edge in shape.edges.values():
        f = edge.frame("mid", 0)
        assert math.hypot(*f.out) == pytest.approx(1)


@pytest.mark.parametrize("kind", [k for k in SHAPES if k not in ("rect", "circle", "tube")])
def test_names_survive_zero_radii(kind):
    dims = defaults(kind)
    zero = {d.key: 0.0 for d in SHAPES[kind].dims if d.key.startswith("r")}
    normal, sharp = build_shape(kind, dims), build_shape(kind, dims | zero)
    assert set(normal.edges) == set(sharp.edges)
    assert set(normal.points) == set(sharp.points)


def test_zero_fillet_keeps_its_direction():
    shape = build_shape("ext_l", dict(h=20, b=20, tw=2, tf=2, r1=0, r2=0))
    assert shape.points["fillet.mid"] == pytest.approx((2, 2))
    assert shape.edges["fillet"].frame("mid", 0).out == pytest.approx((math.sqrt(.5), math.sqrt(.5)))


def test_fully_rounded_toe_keeps_the_end_edge_direction():
    shape = build_shape("ext_l", dict(h=20, b=20, tw=2, tf=2, r1=2, r2=2))
    f = shape.edges["flange_end"].frame("mid", 0)
    assert f.origin == pytest.approx((20, 0)) and f.out == pytest.approx((1, 0))


def test_named_points_of_an_angle():
    p = build_shape("ext_l", dict(h=40, b=30, tw=3, tf=2, r1=3, r2=1)).points
    assert p["heel"] == (0, 0) and p["tip_h"] == (30, 0) and p["tip_v"] == (0, 40)
    assert p["fillet.center"] == pytest.approx((6, 5))
    assert p["web_out.mid"] == pytest.approx((0, 20))
    assert "centroid" in p


@pytest.mark.parametrize("kind, dims, dim", [
    ("ext_l", dict(h=20, b=20, tw=0, tf=2, r1=2), "tw"),
    ("ext_l", dict(h=20, b=20, tw=2, tf=2, r1=19), "r1"),
    ("ext_l", dict(h=20, b=20, tw=2, tf=2, r1=2, r2=3), "r2"),
    ("ext_l", dict(h=20, b=20, tw=2, tf=2, r1=-1), "r1"),
    ("ext_l", dict(h=20, b=1, tw=2, tf=2, r1=0), "b"),
    ("ext_u", dict(h=3, b=20, tw=2, tf=2, r1=0), "h"),
    ("bent_l", dict(h=20, b=4, t=2, r=3), "r"),
    ("tube", dict(d=10, t=6), "t"),
    ("rect", dict(b=-1, h=2), "b"),
    ("rect", dict(b=1), "h"),
])
def test_impossible_dimensions_name_the_culprit(kind, dims, dim):
    with pytest.raises(ShapeError) as e:
        build_shape(kind, dims)
    assert e.value.dim == dim
    assert str(e.value)
