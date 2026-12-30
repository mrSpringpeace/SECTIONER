import math

import pytest
from builders import at, doc, line_part, on_edge, part
from shapely.geometry import LineString, Point, Polygon

from sectioner.geometry.curves import Arc, Chain, Edge, Line, Transform
from sectioner.geometry.stroke import StrokeError, offset_path
from sectioner.io.sect import dumps, loads
from sectioner.io.text import TextError, format_outline, parse_outline
from sectioner.model.edit import part_to_outline, rebase, replace_outline
from sectioner.model.nodes import bend_edge, remove_node, split_edge
from sectioner.model.resolve import resolve

Z = "0 0\n40 0\n40 30\n90 30\n"
SKIN = "-600 0\narc 600 0 r 600\n"


def built(text, t=1.0, side="mid", **kw):
    d = doc(line_part("a", text, t, side, **kw))
    r = resolve(d)
    assert r.errors == {}, r.errors
    return d, r, r.parts["a"]


@pytest.mark.parametrize("side", ["mid", "left", "right"])
@pytest.mark.parametrize("text", [Z, "0 0\n40 0\n70 40\n10 60\n", "0 0\n50 0\n40 30\n0 30\n0 0"])
def test_polyline_matches_a_mitred_buffer(text, side):
    _, _, p = built(text, 3, side)
    pts = [tuple(map(float, row.split())) for row in text.split("\n") if row]
    s = {"mid": 1.5, "left": 3, "right": -3}[side]
    if pts[0] == pts[-1]:
        ring = Polygon(pts)
        outer = ring if side == "left" else ring.buffer(abs(s), join_style="mitre")
        inner = ring if side == "right" else ring.buffer(-abs(s), join_style="mitre")
        assert p.moments.A == pytest.approx(outer.area - inner.area)
        return
    other = LineString(pts).buffer(s, cap_style="flat", join_style="mitre", single_sided=side != "mid")
    assert p.moments.A == pytest.approx(other.area, rel=1e-9)
    assert p.polygon.symmetric_difference(other).area < 1e-6


def test_closed_rectangle():
    for side, area in (("mid", 100 * 60 - 96 * 56), ("left", 98 * 58 - 94 * 54), ("right", 102 * 62 - 98 * 58)):
        _, _, p = built("0 0\n98 0\n98 58\n0 58\n0 0", 2, side)
        assert p.moments.A == pytest.approx(area)
        assert not {"start", "end"} & set(p.edges) and p.paths["left"].closed
    _, _, clockwise = built("0 0\n0 58\n98 58\n98 0\n0 0", 2, "left")
    assert clockwise.moments.A == pytest.approx(102 * 62 - 98 * 58)


def test_half_circle_skin_on_each_side():
    for side, r in (("mid", 600), ("left", 599.4), ("right", 600.6)):
        _, _, p = built(SKIN, 1.2, side)
        assert p.moments.A == pytest.approx(math.pi * r * 1.2, rel=1e-12)
        assert len(p.walls) == 1 and p.walls[0][0].radius == pytest.approx(r)


def test_edges_point_out_of_the_material():
    for side in ("mid", "left", "right"):
        _, _, p = built("0 0\n40 0\narc 60 20 r 20\narc 100 20 ell -25 15\n80 80\n", 3, side)
        for name, e in p.edges.items():
            f = e.frame("mid", 0)
            inner, outer = f.point(-0.01), f.point(0.01)
            assert p.polygon.contains(Point(inner)) and not p.polygon.contains(Point(outer)), name


def test_corner_between_a_line_and_an_arc():
    _, _, p = built("0 0\n40 0\narc 40 60 r 40\n", 4)
    assert p.polygon.is_valid and p.moments.A == pytest.approx(p.polygon.area, rel=1e-4)
    plain = LineString([(0, 0), (40, 0)]).buffer(2, cap_style="flat").union(
        LineString(Arc(*_arc()).flatten(1e-4)).buffer(2, cap_style="flat", quad_segs=64))
    assert plain.difference(p.polygon).area < 0.05
    assert p.moments.A - plain.area < 4 * 4


def _arc():
    c = 40 - math.sqrt(40**2 - 30**2), 30
    start = math.atan2(-30, 40 - c[0])
    return c, 40, start, -2 * start


def test_sharp_corner_is_cut_off():
    _, _, p = built("0 0\n100 0\n0 20\n", 2)
    assert p.polygon.bounds[2] < 103


@pytest.mark.parametrize("text, t, word", [
    ("0 0\narc 10 0 r 5", 11, "zakřivení"), ("0 0\n10 0\n10 10\n0 10", 30, "zakřivení"),
    ("0 0\n40 0\n40 30\n20 30\n20 -20", 2, "sama sebe"), ("0 0\n10 0\n5 0", 1, "zakřivení"),
    ("0 0\n10 0", 0, "větší než nula")])
def test_impossible_line_is_explained(text, t, word):
    assert word in resolve(doc(line_part("a", text, t))).errors["a"]


def test_offset_path_refuses_what_does_not_fit():
    with pytest.raises(StrokeError):
        offset_path([Line((0, 0), (10, 0)), Line((10, 0), (10, 1)), Line((10, 1), (0, 1))], False, 2)


@pytest.mark.parametrize("mirror", [False, True])
@pytest.mark.parametrize("closed", [False, True])
def test_chain_measures_like_an_edge(mirror, closed):
    arcs = [Arc((0, 0), 50, 0.2 + 0.5 * i, 0.5) for i in range(3)]
    if closed:
        arcs = [Arc((0, 0), 50, 0.2 + 2 * math.pi / 3 * i, 2 * math.pi / 3) for i in range(3)]
    one = Edge(Arc((0, 0), 50, 0.2, sum(a.sweep for a in arcs)))
    chain = Chain(tuple(Edge(a) for a in arcs[::-1]), closed)
    tf = Transform(0.4, 3, 5, mirror)
    one, chain = one.transformed(tf), chain.transformed(tf)
    assert chain.length == pytest.approx(one.length)
    for datum in ("a", "mid", "b"):
        for d1 in (-20, 0, 7, 33.0):
            f, g = one.frame(datum, d1), chain.frame(datum, d1)
            assert f.origin == pytest.approx(g.origin) and f.out == pytest.approx(g.out)
            assert chain.project(f.point(4), datum, d1 + 1) == pytest.approx((d1, 4), abs=1e-9)
        assert one.run(datum, 5) == pytest.approx(chain.run(datum, 5))
        sign, room = one.run(datum, 0)
        assert room == pytest.approx(one.length / (2 if datum == "mid" else 1))
        if not closed:
            ends = one.a, one.b
            assert min(math.dist(one.frame(datum, sign * room).origin, e) for e in ends) < 1e-9


def test_chain_in_the_wedge_of_a_corner():
    _, _, p = built("0 0\n40 0\n40 30\n", 2)
    d1, d2 = p.paths["right"].project((45, -5), "a")
    assert d2 == pytest.approx(math.dist((41, -1), (45, -5)))
    assert p.paths["right"].frame("a", d1).origin == pytest.approx((41, -1))


def test_part_on_the_whole_side_follows_the_line():
    d = doc(line_part("a", Z, 2),
            part("r", "rect", on_edge("a", "left", "bottom.mid", 60, 0, datum="a"), b=4, h=6))
    r = resolve(d)
    assert r.parts["r"].points["bottom.mid"] == pytest.approx((39, 22))
    before = r.parts["r"].points["corner_tl"]
    d.parts["r"].placement = rebase(d, r, "r", target=on_edge("a", "e2_l", "x").target, datum="mid")
    assert resolve(d).parts["r"].points["corner_tl"] == pytest.approx(before)


def test_nodes_can_be_edited():
    d, r, p = built(Z, 2)
    d.parts["r"] = part("r", "rect", on_edge("a", "e2_r", "bottom.mid", 5, 0), b=4, h=6)
    d.parts["s"] = part("s", "rect", on_edge("a", "end", "bottom.mid", 0, 0), b=2, h=6)
    r = resolve(d)
    before = r.parts["r"].points["centroid"]
    split_edge(d, r, "a", "e2", (41, 14))
    after = resolve(d)
    assert after.errors == {} and after.parts["a"].moments.A == pytest.approx(p.moments.A)
    assert after.parts["r"].points["centroid"] == pytest.approx(before)
    assert d.parts["s"].placement.target.name == "end"
    bend_edge(d, after, "a", "e1")
    assert resolve(d).errors == {}
    for node in ("n1", "n4"):
        remove_node(d, resolve(d), "a", node)
        assert resolve(d).errors == {}
    remove_node(d, resolve(d), "a", d.parts["a"].outline.loops[0][0].id)
    with pytest.raises(ValueError, match="dva uzly"):
        remove_node(d, resolve(d), "a", d.parts["a"].outline.loops[0][0].id)


def test_text_and_file_round_trip():
    text = "0 0\narc 40 0 r 30\n40 30\n"
    outline = parse_outline(text, stroke=True)
    assert not outline.closed and format_outline(outline) == text
    ring = parse_outline("0 0\n9 0\n9 9\n0 0", stroke=True)
    assert ring.closed and len(ring.loops[0]) == 3
    assert parse_outline(format_outline(ring), ring, stroke=True) == ring
    for bad in ("0 0", "arc 0 0 r 3\n5 5", "0 0\n5 5\nhole\n1 1"):
        with pytest.raises(TextError):
            parse_outline(bad, stroke=True)
    d, r, _ = built(text, 2, "left")
    assert loads(dumps(d, r)) == d


def test_line_becomes_a_free_outline():
    d, r, p = built("0 0\n40 0\narc 60 20 r 20\narc 100 20 ell -25 15\n", 3)
    d.parts["r"] = part("r", "rect", on_edge("a", "e1_r", "bottom.mid", 5, 0), b=4, h=6)
    r = resolve(d)
    part_to_outline(d, r, "a")
    after = resolve(d)
    assert after.errors == {} and after.parts["a"].moments.A == pytest.approx(p.moments.A, rel=1e-6)
    assert after.parts["r"].points["centroid"] == pytest.approx(r.parts["r"].points["centroid"])
    assert d.parts["r"].placement.kind == "edge"


def test_moving_the_thickness_to_the_other_side_keeps_the_nodes():
    d, r, p = built(Z, 2)
    d.parts["a"].side = "left"
    assert resolve(d).parts["a"].points["n3"] == p.points["n3"]
    replace_outline(d, r, "a", parse_outline(Z + "90 60", d.parts["a"].outline, stroke=True))
    assert resolve(d).errors == {} and at() is not None
