import math
from dataclasses import astuple
from itertools import pairwise

import pytest

from sectioner.calc.area import region_moments
from sectioner.geometry.curves import Arc, Contour, Edge, Line, Region, Transform


def poly(*pts):
    return Contour(tuple(Line(p, q) for p, q in zip(pts, pts[1:] + pts[:1], strict=True)))


def circle(r, c=(0.0, 0.0)):
    return Contour((Arc(c, r, 0, math.pi), Arc(c, r, math.pi, math.pi)))


def l_region(h, b, t, r=2.0):
    """L s rádiusem v koutě."""
    return Region(Contour((
        Line((0, 0), (b, 0)), Line((b, 0), (b, t)), Line((b, t), (t + r, t)),
        Arc((t + r, t + r), r, -math.pi / 2, -math.pi / 2),
        Line((t, t + r), (t, h)), Line((t, h), (0, h)), Line((0, h), (0, 0)))))


def test_circle_is_exact():
    m = region_moments(Region(circle(10)))
    assert m.A == pytest.approx(math.pi * 100, rel=1e-12)
    assert m.Iyy == pytest.approx(math.pi * 1e4 / 4, rel=1e-12)
    assert m.Iyz == pytest.approx(0, abs=1e-9)


def test_fillet_adds_material():
    assert region_moments(l_region(40, 25, 3, 2)).A == pytest.approx(3 * (40 + 25 - 3) + 4 - math.pi)


def test_hole_is_subtracted_whatever_its_direction():
    outer = poly((0, 0), (10, 0), (10, 10), (0, 10))
    for hole in (circle(2, (5, 5)), circle(2, (5, 5)).reversed()):
        assert region_moments(Region(outer, (hole,))).A == pytest.approx(100 - 4 * math.pi)


def test_clockwise_outline_is_reoriented():
    r = Region(poly((0, 0), (0, 10), (10, 10), (10, 0)))
    assert r.outer.signed_area == pytest.approx(100)


@pytest.mark.parametrize("mirror", [False, True])
def test_moments_follow_rotation_and_mirror(mirror):
    region = l_region(40, 25, 3)
    tf = Transform(angle=math.radians(37), dy=12, dz=-5, mirror=mirror)
    direct = region_moments(region.transformed(tf))
    moved = region_moments(region).transformed(tf)
    assert astuple(direct) == pytest.approx(astuple(moved), rel=1e-10)
    assert direct.A > 0


def test_product_of_inertia_sign():
    m = region_moments(Region(poly((0, 0), (2, 0), (2, 3), (0, 3))))
    assert m.about(0, 0)[2] == pytest.approx(4 / 2 * 9 / 2)


def test_transform_composition_and_inverse():
    t1 = Transform(0.3, 1, 2, True)
    t2 = Transform(-1.1, 5, -3, True)
    p = (3.0, 4.0)
    assert t1.then(t2).apply(p) == pytest.approx(t2.apply(t1.apply(p)))
    assert t1.inverse().apply(t1.apply(p)) == pytest.approx(p)


def test_flatten_respects_tolerance():
    pts = Arc((0, 0), 50, 0, math.pi).flatten(0.001)
    sagitta = max(50 - math.hypot((p[0] + q[0]) / 2, (p[1] + q[1]) / 2) for p, q in pairwise(pts))
    assert 0 < sagitta <= 0.001
    assert pts[0] == pytest.approx((50, 0)) and pts[-1] == pytest.approx((-50, 0))


def test_support_of_a_full_circle_and_a_quarter():
    assert circle(10).support((0.6, 0.8)) == pytest.approx(10)
    quarter = Arc((0, 0), 10, 0, math.pi / 2)
    assert quarter.support((-1, 0)) == pytest.approx(0, abs=1e-12)


# místní osy hran ------------------------------------------------------------

RECT = poly((-30.0, -2.0), (30.0, -2.0), (30.0, 2.0), (-30.0, 2.0))
TOP = Edge(RECT.segments[2])


def test_top_edge_runs_right_and_points_up():
    f = TOP.frame("a", 5)
    assert f.origin == pytest.approx((-25, 2))
    assert f.along == pytest.approx((1, 0)) and f.out == pytest.approx((0, 1))
    assert f.point(1) == pytest.approx((-25, 3))


@pytest.mark.parametrize("mirror", [False, True])
@pytest.mark.parametrize("angle", [0, 37, 180])
def test_outward_stays_outward(mirror, angle):
    tf = Transform(math.radians(angle), 3, 4, mirror)
    centre = tf.apply((0, 0))
    for seg in RECT.segments:
        f = Edge(seg).transformed(tf).frame("mid", 0)
        toward = (f.origin[0] - centre[0], f.origin[1] - centre[1])
        assert toward[0] * f.out[0] + toward[1] * f.out[1] > 0
        assert f.along == pytest.approx((f.out[1], -f.out[0]))


def test_hole_edge_points_into_the_hole():
    hole = Region(poly((-9, -9), (9, -9), (9, 9), (-9, 9)), (circle(5),)).holes[0]
    f = Edge(hole.segments[0]).frame("mid", 0)
    assert f.point(1.0) == pytest.approx((f.origin[0] * 0.8, f.origin[1] * 0.8), abs=1e-12)


@pytest.mark.parametrize("mirror", [False, True])
@pytest.mark.parametrize("datum", ["a", "mid", "b"])
@pytest.mark.parametrize("seg", [
    Line((0.0, 0.0), (10.0, 5.0)), Arc((0, 0), 10, 0, math.pi / 2), Arc((1, 2), 4, 1.0, -2.0),
    Arc((1, 2), 0, 0, math.pi / 2)])
@pytest.mark.parametrize("pt", [(-10.0, 10.0), (3.0, 1.0), (1.0, 2.0)])
def test_projection_round_trip(seg, pt, datum, mirror):
    edge = Edge(seg).transformed(Transform(0.4, 1, 1, mirror))
    d1, d2 = edge.project(pt, datum)
    assert edge.frame(datum, d1).point(d2) == pytest.approx(pt, abs=1e-9)
