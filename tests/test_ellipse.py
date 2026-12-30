import math

import numpy as np
import pytest
from builders import at, doc, on_edge, outline_part, part
from scipy.integrate import quad

from sectioner.calc.area import region_moments, section_properties
from sectioner.geometry.boolean import to_polygon
from sectioner.geometry.curves import Arc, Contour, Edge, Ellipse, Region, Transform
from sectioner.io.sect import dumps, loads
from sectioner.io.text import TextError, format_outline, parse_outline
from sectioner.model.edit import part_to_outline, rebase
from sectioner.model.nodes import split_edge
from sectioner.model.resolve import resolve
from sectioner.model.shapes import ShapeError, build_shape

CURVES = [Ellipse((3, -2), 40, 15, 0.3, 0.4, 2.1), Ellipse((0, 0), 10, 30, -1, 5.0, -3.5, -2),
          Ellipse((1, 1), 30, 12, 2, -4, 5.5, 3), Ellipse((0, 0), 20, 20, 0.7, 1, -2, 4)]


def full(a, b, offset=0.0):
    return Region(Contour((Ellipse((0, 0), a, b, 0, 0, 2 * math.pi, offset),)))


def test_full_ellipse_is_exact():
    m = region_moments(full(20, 8))
    assert (m.A, m.Iyy, m.Izz) == pytest.approx(
        (math.pi * 160, math.pi / 4 * 20 * 8**3, math.pi / 4 * 20**3 * 8), rel=1e-12)
    assert full(20, 8).outer.signed_area == pytest.approx(math.pi * 160, rel=1e-12)


def test_parallel_curve_area_follows_steiner():
    length = Ellipse((0, 0), 20, 8, 0, 0, 2 * math.pi).length
    for d in (3, -2.5):
        expected = math.pi * 160 + length * d + math.pi * d * d
        assert region_moments(full(20, 8, d)).A == pytest.approx(expected, rel=1e-9)
        assert full(20, 8, d).outer.signed_area == pytest.approx(expected, rel=1e-9)


@pytest.mark.parametrize("c", CURVES)
def test_length_and_its_inverse(c):
    end = c.start + c.sweep
    numeric = quad(lambda t: math.hypot(*c.slopes_at(t)), min(c.start, end), max(c.start, end), limit=200)[0]
    assert c.length == pytest.approx(numeric, rel=1e-9)
    for s in (-200, -3.0, 0.0, 17.0, 300):
        assert c.distance(0.3, c.advance(0.3, s)) == pytest.approx(s, abs=1e-9)
    assert c.distance(c.start, c.advance(c.start, 0)) == pytest.approx(0, abs=1e-12)


@pytest.mark.parametrize("c", CURVES)
@pytest.mark.parametrize("tf", [Transform(0.8, 3, -4), Transform(-2, 1, 1, True)])
def test_transform_reverse_support_and_flatten(c, tf):
    moved, angles = c.transformed(tf), np.linspace(0, 1, 7)
    for k in angles:
        assert moved.at(moved.start + moved.sweep * k) == pytest.approx(tf.apply(c.at(c.start + c.sweep * k)))
    assert c.reversed().p == pytest.approx(c.q) and c.reversed().mid == pytest.approx(c.mid)
    pts = np.array(c.flatten(1e-4))
    assert tuple(pts[0]) == pytest.approx(c.p) and tuple(pts[-1]) == pytest.approx(c.q)
    for d in ((1, 0), (0, 1), (-0.6, 0.8), (0.3, -2)):
        assert c.support(d) == pytest.approx((pts @ np.array(d)).max(), abs=3e-4)
    fine = np.column_stack(c.points_at(c.start + c.sweep * np.linspace(0, 1, 4001)))
    a, b = pts[:-1], pts[1:]
    along = np.clip(((fine[:, None] - a) * (b - a)).sum(2) / ((b - a) ** 2).sum(1), 0, 1)
    gap = np.linalg.norm(fine[:, None] - (a + along[..., None] * (b - a)), axis=2).min(1)
    assert gap.max() <= 1.1e-4


@pytest.mark.parametrize("mirrored", [False, True])
@pytest.mark.parametrize("c", CURVES)
def test_projection_returns_to_the_same_point(c, mirrored):
    e = Edge(c, mirrored)
    for datum in ("a", "mid", "b"):
        for d1, d2 in ((0, 0), (5, 1), (-9, 2), (13, -0.5)):
            goal = e.frame(datum, d1).point(d2)
            assert e.project(goal, datum, d1) == pytest.approx((d1, d2), abs=1e-7)
    assert e.frame("a", 0).origin == pytest.approx(e.a) and e.frame("b", 0).origin == pytest.approx(e.b)
    assert e.frame("mid", 0).origin == pytest.approx(e.mid)


def test_round_ellipse_behaves_like_a_circle():
    arc, ell = Edge(Arc((1, 2), 20, 0.5, 2)), Edge(Ellipse((1, 2), 20, 20, 0, 0.5, 2))
    for goal in ((30, 5), (-3, 9), (1, 40)):
        for near in (None, 4.0):
            assert ell.project(goal, "mid", near) == pytest.approx(arc.project(goal, "mid", near))
    assert math.isfinite(sum(ell.project((1, 2), "mid")))


def test_ellipse_shape():
    s = build_shape("ellipse", dict(b=40, h=16))
    assert s.moments.A == pytest.approx(math.pi * 160) and set(s.edges) == {"rim"}
    ring = build_shape("ellipse", dict(b=40, h=30, t=2))
    assert ring.moments.A == pytest.approx(2 * (ring.edges["rim"].length - math.pi * 2))
    assert to_polygon(ring.region).area == pytest.approx(ring.moments.A, rel=1e-4)
    with pytest.raises(ShapeError) as e:
        build_shape("ellipse", dict(b=40, h=16, t=4))
    assert e.value.dim == "t" and "3.2" in str(e.value)


def test_strap_on_an_ellipse_keeps_its_distance():
    d = doc(part("e", "ellipse", at(0, 0, 25), b=80, h=40),
            part("s", "rect", on_edge("e", "rim", "bottom.mid", 12, 1), b=6, h=2))
    before = resolve(d).parts["s"].points["corner_tr"]
    d.parts["s"].placement = rebase(d, resolve(d), "s", kind="origin")
    d.parts["s"].placement = rebase(d, resolve(d), "s", kind="edge", target=on_edge("e", "rim", "x").target,
                                    relative_angle=True)
    assert resolve(d).parts["s"].points["corner_tr"] == pytest.approx(before, abs=1e-7)
    assert float(d.parts["s"].placement.d2) == pytest.approx(1)


HALF = "arc -20 0 ell 20 8\n20 0\n"


def test_elliptic_arc_in_an_outline():
    d = doc(outline_part("a", HALF))
    r = resolve(d)
    assert r.errors == {} and r.parts["a"].moments.A == pytest.approx(math.pi * 80)
    assert r.parts["a"].points["e2.mid"] == pytest.approx((0, 8))
    assert section_properties(r).z_top == pytest.approx(8 - 32 / (3 * math.pi))
    assert loads(dumps(d, r)) == d
    text = format_outline(d.parts["a"].outline)
    assert text == "arc -20 0 ell 20 8 0\n20 0\n" and format_outline(parse_outline(text)) == text
    down = resolve(doc(outline_part("a", "-20 0\narc 20 0 ell 20 8\n")))
    assert down.errors == {} and down.parts["a"].points["e1.mid"] == pytest.approx((0, -8))
    turned = resolve(doc(outline_part("a", "0 0\n10 0\narc 0 10 ell 9 14 t\n0 5"), t=20))
    assert turned.errors == {} and "t" not in turned.errors


@pytest.mark.parametrize("row, word", [("arc -20 0 ell 5 8", "nestačí"), ("arc -20 0 ell 0 8", "nula")])
def test_impossible_elliptic_arc_is_explained(row, word):
    r = resolve(doc(outline_part("a", f"{row}\n20 0")))
    assert word in r.errors["a"]
    with pytest.raises(TextError):
        parse_outline("0 0\n1 0\narc 0 1 ell 5")


def test_splitting_an_elliptic_edge_keeps_the_shape():
    d = doc(outline_part("a", HALF))
    r = resolve(d)
    split_edge(d, r, "a", "e2", (5, 9))
    after = resolve(d)
    assert after.errors == {} and after.parts["a"].moments.A == pytest.approx(math.pi * 80, rel=1e-7)


@pytest.mark.parametrize("dims", [dict(b=40, h=16), dict(b=40, h=30, t=2)])
def test_conversion_to_an_outline(dims):
    d = doc(part("a", "ellipse", at(3, 4, 30), **dims))
    r = resolve(d)
    part_to_outline(d, r, "a")
    after = resolve(d)
    assert after.errors == {} and after.parts["a"].moments.A == pytest.approx(r.parts["a"].moments.A, rel=1e-5)
    assert after.parts["a"].moments.centroid == pytest.approx((3, 4), abs=1e-4)
