import math

import pytest
from builders import at, doc, on_edge, part

from sectioner.model.array import nice_step
from sectioner.model.edit import set_placement
from sectioner.model.resolve import resolve
from sectioner.model.snapping import Grab, SnapOptions, drag

FREE = SnapOptions(reach=1.0, tidy=0.5)


def run(d, grab, pos, options=FREE, moving=()):
    p, snap = drag(d, resolve(d), grab, pos, options, moving)
    set_placement(d, grab.part, p)
    r = resolve(d)
    assert r.errors == {}
    return r, snap


def two(place=None, **dims):
    return doc(part("base", "rect", b=60, h=4),
               part("s", "rect", place or at(0, 20), **(dims or {"b": 30, "h": 3})))


def test_strap_dropped_on_the_top_face_is_anchored():
    d = two()
    r, snap = run(d, Grab("s", (0, 20)), (0.3, 3.9))
    assert snap.kind == "edge_edge" and (snap.target.part, snap.target.name) == ("base", "top")
    assert r.parts["s"].points["bottom.mid"] == pytest.approx((0, 2))     # středy se srovnaly
    d.parts["base"].dims["h"] = "8"
    assert resolve(d).parts["s"].points["bottom.mid"] == pytest.approx((0, 4))


def test_ends_line_up():
    r, _ = run(two(), Grab("s", (0, 20)), (14.6, 3.9))
    assert r.parts["s"].points["corner_br"] == pytest.approx((30, 2))
    r, _ = run(two(), Grab("s", (0, 20)), (-14.6, 3.9))
    assert r.parts["s"].points["corner_bl"] == pytest.approx((-30, 2))
    r, _ = run(two(), Grab("s", (0, 20)), (7.3, 3.9))
    assert r.parts["s"].points["bottom.mid"] == pytest.approx((7.5, 2))   # jinak zaokrouhleně


@pytest.mark.parametrize("mirror_base", [False, True])
@pytest.mark.parametrize("mirror", [False, True])
def test_mirrored_parts_line_up_too(mirror_base, mirror):
    d = doc(part("base", "rect", at(mirror=mirror_base), b=60, h=4),
            part("s", "rect", at(0, 20, mirror=mirror), b=30, h=3))
    r, snap = run(d, Grab("s", (0, 20)), (14.6, 3.9))
    ys = [r.parts["s"].points[n][0] for n in ("corner_bl", "corner_br")]
    assert snap.kind == "edge_edge" and max(ys) == pytest.approx(30)
    assert r.parts["s"].points["bottom.mid"][1] == pytest.approx(2)


def test_almost_parallel_edges_become_parallel():
    d = two(at(0, 20, 0.8))
    r, snap = run(d, Grab("s", (0, 20)), (3, 3.6))
    assert snap.kind == "edge_edge"
    a, b = (r.parts["s"].points[n] for n in ("corner_bl", "corner_br"))
    assert a[1] == pytest.approx(2, abs=1e-9) and b[1] == pytest.approx(2, abs=1e-9)
    _, snap = run(two(at(0, 20, 1.5)), Grab("s", (0, 20)), (3, 3.6))
    assert snap is None


def test_point_wins_over_edge_and_keeps_the_rotation():
    d = two(at(0, 20, 30))
    start = resolve(d).parts["s"].points["corner_bl"]
    r, snap = run(d, Grab("s", start, "corner_bl"), (29.7, 2.2))
    assert snap.kind == "point" and r.parts["s"].points["corner_bl"] == pytest.approx((30, 2))
    assert r.parts["s"].transform.angle == pytest.approx(math.radians(30))
    d = two(at(0, 20, 30))
    r, snap = run(d, Grab("s", start, "corner_bl"), (12.2, 2.4))
    assert snap.kind == "edge" and r.parts["s"].points["corner_bl"] == pytest.approx((12, 2))
    assert r.parts["s"].transform.angle == pytest.approx(math.radians(30))
    d.parts["base"].placement.angle = "10"
    assert resolve(d).parts["s"].transform.angle == pytest.approx(math.radians(40))


def test_point_on_an_arc_keeps_the_rotation():
    d = doc(part("c", "circle", d=100), part("s", "rect", at(80, 0, 15), b=20, h=2))
    start = resolve(d).parts["s"].points["bottom.mid"]
    goal = (50.4 * math.cos(0.7), 50.4 * math.sin(0.7))
    r, snap = run(d, Grab("s", start, "bottom.mid"), goal)
    assert snap.kind == "edge" and math.hypot(*r.parts["s"].points["bottom.mid"]) == pytest.approx(50)
    turned = r.parts["s"].transform.angle - math.radians(15)
    assert math.remainder(turned, 2 * math.pi) == pytest.approx(0, abs=1e-8)


def test_reach_limits_the_search():
    assert run(two(), Grab("s", (0, 20)), (0, 4.6))[1] is None
    assert run(two(), Grab("s", (0, 20)), (0, 4.6), SnapOptions(2.0))[1].kind == "edge_edge"
    assert run(two(), Grab("s", (0, 20)), (0, 3.6), SnapOptions(2.0, targets=False))[1] is None


def test_origin_is_a_target():
    r, snap = run(doc(part("s", "rect", at(9, 9), b=4, h=2)), Grab("s", (9, 9), "centroid"), (0.3, 0.4))
    assert snap.kind == "point" and r.parts["s"].points["centroid"] == pytest.approx((0, 0))


def test_dependents_are_not_offered():
    d = two(on_edge("base", "top", "bottom.mid"))
    _, snap = run(d, Grab("base", (0, 0)), (0.1, -0.1))
    assert snap is None
    d = two()
    _, snap = run(d, Grab("s", (0, 20)), (0, 3.6), moving=["base"])
    assert snap is None


def test_grid_places_the_grabbed_point():
    d = doc(part("s", "rect", at(0, 0), b=7, h=3))
    r, snap = run(d, Grab("s", (3.5, 1.5), "corner_tr"), (11.2, 8.7), SnapOptions(0.5, grid=5))
    assert snap.kind == "grid" and r.parts["s"].points["corner_tr"] == pytest.approx((10, 10))


def test_shift_keeps_the_other_coordinate():
    d = doc(part("s", "rect", at(0, 1.3), b=7, h=3))
    r, _ = run(d, Grab("s", (0, 0)), (11.2, 0), SnapOptions(0.5, grid=5, targets=False))
    assert r.parts["s"].points["centroid"] == pytest.approx((10, 1.3))


def test_anchored_part_slides_and_sticks():
    d = two(on_edge("base", "top", "bottom.mid", 5))
    r, _ = run(d, Grab("s", (0, 0)), (-10.2, 0.7), SnapOptions(1.0, tidy=0.5, targets=False))
    assert r.parts["s"].points["bottom.mid"] == pytest.approx((-5, 2))
    assert d.parts["s"].placement.target.name == "top"
    r, _ = run(d, Grab("s", (0, 0)), (0, 6), SnapOptions(1.0, tidy=0.5, targets=False))
    assert r.parts["s"].points["bottom.mid"] == pytest.approx((-5, 8))


def test_expression_is_never_dragged_away():
    d = two(at("w", 20))
    d.parameters["w"] = "7"
    r, snap = run(d, Grab("s", (0, 20)), (3, 3.6))
    assert snap is None and d.parts["s"].placement.d1 == "w"
    assert r.parts["s"].points["centroid"] == pytest.approx((7, 3.5))


def test_nice_step():
    assert [nice_step(v) for v in (0.03, 0.2, 0.21, 1, 3, 7, 60)] == pytest.approx([0.05, 0.2, 0.5, 1, 5, 10, 100])
