import math

import numpy as np
import pytest
from builders import at, doc, line_part, on_edge, outline_part, part
from scipy.integrate import quad

from sectioner.calc.area import region_moments, section_properties
from sectioner.geometry.boolean import to_polygon
from sectioner.geometry.curves import Bezier, Contour, Edge, Line, Region, Transform
from sectioner.geometry.spline import fit, through
from sectioner.io.sect import SectError, dumps, loads
from sectioner.io.text import TextError, format_outline, parse_outline
from sectioner.model.edit import part_to_outline
from sectioner.model.nodes import curve_edge, handle_point, handles, move_handle, move_node, split_edge
from sectioner.model.resolve import resolve

WAVE = ((0, 0), (10, 25), (30, -20), (45, 5))
CURVES = [Bezier(WAVE), Bezier(WAVE, 0.9, -0.7), Bezier(WAVE, 0, 1, 1.5), Bezier(WAVE, 1, -1, -1.5),
          Bezier(((0, 0), (0, 0), (20, 10), (30, 0))), Bezier(((0, 0), (10, 10), (30, 0), (30, 0)), 0, 1, -1)]


@pytest.mark.parametrize("c", CURVES)
def test_length_and_its_inverse(c):
    a, b = sorted((c.start, c.start + c.sweep))
    numeric = quad(lambda t: math.hypot(*c.slopes_at(t)), a, b, limit=400)[0]
    assert c.length == pytest.approx(numeric, rel=1e-6)
    for s in (-200, -3.0, 0.0, 17.0, 300):
        assert c.distance(0.3, c.advance(0.3, s)) == pytest.approx(s, abs=1e-8)


@pytest.mark.parametrize("c", CURVES)
@pytest.mark.parametrize("tf", [Transform(0.8, 3, -4), Transform(-2, 1, 1, True)])
def test_transform_reverse_support_and_flatten(c, tf):
    moved = c.transformed(tf)
    for k in np.linspace(0, 1, 7):
        assert moved.at(moved.start + moved.sweep * k) == pytest.approx(tf.apply(c.at(c.start + c.sweep * k)))
    assert c.reversed().p == pytest.approx(c.q) and c.reversed().mid == pytest.approx(c.mid)
    pts = np.array(c.flatten(1e-4))
    assert tuple(pts[0]) == pytest.approx(c.p) and tuple(pts[-1]) == pytest.approx(c.q)
    for d in ((1, 0), (0, 1), (-0.6, 0.8), (0.3, -2)):
        assert c.support(d) == pytest.approx((pts @ np.array(d)).max(), abs=3e-4)


@pytest.mark.parametrize("mirrored", [False, True])
@pytest.mark.parametrize("c", CURVES)
def test_projection_returns_to_the_same_point(c, mirrored):
    e = Edge(c, mirrored)
    for datum in ("a", "mid", "b"):
        for d1, d2 in ((0, 0), (5, 0.4), (-60, 1), (70, -0.5)):      # i na rovném pokračování za konci
            goal = e.frame(datum, d1).point(d2)
            assert e.project(goal, datum, d1) == pytest.approx((d1, d2), abs=1e-5)
    assert e.frame("a", 0).origin == pytest.approx(e.a) and e.frame("mid", 0).origin == pytest.approx(e.mid)


def test_moments_are_exact():
    c = Contour((Bezier(((40, 0), (40, 30), (0, 30), (0, 0))), Line((0, 0), (40, 0))))
    m, p = region_moments(Region(c)), to_polygon(Region(c), lambda _r: 1e-5)
    assert m.A == pytest.approx(40 * 30 * 3 / 5) and c.signed_area == pytest.approx(m.A)
    assert p.area == pytest.approx(m.A, rel=1e-6) and m.y == pytest.approx(20)


def test_cubic_spline_is_taken_over_exactly():
    rows = through([(0, 0), (10, 8), (25, 3), (40, 12)])

    def whole(t):
        c, u = rows[min(int(t), 2)], t - min(int(t), 2)
        (y, z), (dy, dz) = c.at(u), c.slopes_at(u)
        return (y, z), (float(dy), float(dz))
    again = fit(whole, [0, 1, 2, 3], 1e-6)
    assert len(again) == 3
    for a, b in zip(rows, again, strict=True):
        assert np.array(b.points) == pytest.approx(np.array(a.points), abs=1e-6)
        assert a.q == pytest.approx(b.q)
    for a, b in zip(rows, rows[1:], strict=False):       # hladké napojení
        assert a.tangent_at(1) == pytest.approx(b.tangent_at(0))


def test_other_curves_are_fitted_within_tolerance():
    def circle(t):
        return (30 * math.cos(t), 30 * math.sin(t)), (-30 * math.sin(t), 30 * math.cos(t))
    rows = fit(circle, [0, 2 * math.pi], 1e-3)
    assert len(rows) <= 8
    for c in rows:
        for t in np.linspace(0, 1, 50):
            assert math.hypot(*c.at(t)) == pytest.approx(30, abs=1.1e-3)


def placed(text, where):
    d = doc(outline_part("a", text))
    d.parts["a"].placement = where
    return d


SHAPE = "0 0\n40 0\narc 0 20 bez 45 25 10 5\n"


def test_spline_in_an_outline():
    d = doc(outline_part("a", SHAPE))
    r = resolve(d)
    assert r.errors == {}
    assert format_outline(d.parts["a"].outline) == SHAPE
    assert loads(dumps(d, r)) == d and '"version": 3' in dumps(d, r)
    assert section_properties(r).A == pytest.approx(to_polygon(r.parts["a"].region).area, rel=1e-5)
    with pytest.raises(SectError):
        loads(dumps(d, r).replace('"45",', ""))
    with pytest.raises(TextError):
        parse_outline("0 0\n9 0\narc 0 9 bez 1 2 3")
    turned = resolve(doc(outline_part("a", "0 0\n40 0\narc 0 20 bez p 25 10 5"), p=45))
    assert turned.parts["a"].moments.A == pytest.approx(r.parts["a"].moments.A)


@pytest.mark.parametrize("text", [SHAPE, "0 20\narc 40 0 bez 10 5 45 25\n0 0\n"])
def test_split_and_conversion_keep_the_shape(text):
    d = placed(text, at(3, 4, 30))
    before = resolve(d)
    edge = next(n for n, s in before.parts["a"].shape.curves.items() if isinstance(s, Bezier))
    split_edge(d, before, "a", edge, (10, 20))
    after = resolve(d)
    assert after.errors == {} and len(d.parts["a"].outline.loops[0]) == 4
    assert after.parts["a"].moments.A == pytest.approx(before.parts["a"].moments.A, rel=1e-6)
    part_to_outline(d, after, "a")
    assert resolve(d).parts["a"].moments.A == pytest.approx(before.parts["a"].moments.A, rel=1e-6)


@pytest.mark.parametrize("text", [SHAPE, "0 20\narc 40 0 bez 10 5 45 25\n0 0\n"])
def test_handles_follow_their_node_and_can_be_moved(text):
    d = placed(text, at(3, 4))
    r = resolve(d)
    outline = d.parts["a"].outline
    where = {n: handle_point(r.parts["a"], n, e) for n, (_, e) in handles(outline).items()}
    points = r.parts["a"].points
    assert len(where) == 2
    for name, (owner, _) in handles(outline).items():
        others = [n for n in handles(outline) if n != name]
        assert math.dist(where[name], points[owner]) < math.dist(where[others[0]], points[owner])
    name, (owner, _) = next(iter(handles(outline).items()))
    move_handle(d, r, "a", name, (12, 13))
    r = resolve(d)
    edge = handles(outline)[name][1]
    assert handle_point(r.parts["a"], name, edge) == pytest.approx(r.parts["a"].transform.apply((12, 13)))
    y, z = r.parts["a"].local_points[owner]
    move_node(d, r, "a", owner, (y - 2, z + 1))
    r = resolve(d)
    assert r.errors == {}
    assert handle_point(r.parts["a"], name, edge) == pytest.approx(r.parts["a"].transform.apply((10, 14)))


def test_edge_switches_to_a_spline_and_back():
    d = doc(outline_part("a", "0 0\n40 0\narc 0 20 r 40\n"))
    before = resolve(d)
    curve_edge(d, before, "a", "e2")
    after = resolve(d)
    assert after.errors == {} and d.parts["a"].outline.loops[0][2].arc.bez
    assert after.parts["a"].moments.A == pytest.approx(before.parts["a"].moments.A, rel=0.01)
    curve_edge(d, after, "a", "e2")
    assert resolve(d).parts["a"].moments.A == pytest.approx(400)


def test_line_with_thickness_along_a_spline():
    d = doc(line_part("a", "0 0\narc 100 0 bez 30 40 70 40", 2),
            part("s", "rect", on_edge("a", "left", "bottom.mid", 40, 0, datum="a"), b=4, h=6))
    r = resolve(d)
    assert r.errors == {}
    middle = Bezier(((0, 0), (30, 40), (70, 40), (100, 0)))
    assert r.parts["a"].moments.A == pytest.approx(2 * middle.length, rel=1e-9)
    y, z = r.parts["s"].points["bottom.mid"]
    foot = middle.at(middle.foot((y, z), 0, None))
    assert math.dist(foot, (y, z)) == pytest.approx(1)
    tight = resolve(doc(line_part("a", "0 0\narc 10 0 bez 0 10 10 10", 12)))
    assert "tlustá" in tight.errors["a"]
    part_to_outline(d, r, "a")
    assert resolve(d).parts["a"].moments.A == pytest.approx(r.parts["a"].moments.A, rel=1e-4)
