"""Úhelník, tuhý pohyb celku a volný pohyb – model bez oken."""
import math

import pytest
from builders import at, doc, on_edge, on_point, part

from sectioner.geometry.curves import Transform
from sectioner.io.clip import copy_parts, paste_parts
from sectioner.io.sect import dumps, loads
from sectioner.model.document import ModelError, Operation
from sectioner.model.edit import members, move_rigid, set_free, set_placement
from sectioner.model.resolve import resolve
from sectioner.model.shapes import ShapeError, build_shape
from sectioner.model.snapping import Grab, SnapOptions, drag


def union(d, *items, oid="o1", kind="union"):
    d.operations[oid] = Operation(oid, oid, kind, items[0], list(items[1:]))
    return d


def corners(d, *ids):
    r = resolve(d)
    assert r.errors == {}
    return {i: [r.parts[i].transform.apply(p) for p in ((0, 0), (1, 0), (0, 1))] for i in ids or r.parts}


def stays(d, before):
    """Nic se nepohnulo."""
    after = corners(d)
    for i, points in before.items():
        for p, q in zip(points, after[i], strict=True):
            assert q == pytest.approx(p, abs=1e-9), i


def moved(d, ids, tf):
    """Posune celek a ověří, že se všechny díly pohnuly stejně."""
    before = corners(d, *ids)
    move_rigid(d, resolve(d), ids, tf)
    after = corners(d, *ids)
    for i in ids:
        for p, q in zip(before[i], after[i], strict=True):
            assert q == pytest.approx(tf.apply(p), abs=1e-7), i


# ── úhelník ─────────────────────────────────────────────────────────────────

def test_sharp_angle():
    s = build_shape("angle", dict(h=30, b=20, t=3))
    assert s.moments.A == pytest.approx(3 * (30 + 20 - 3))
    assert s.moments.centroid == pytest.approx(((3 * 30 * 1.5 + 17 * 3 * 11.5) / 141,
                                                (3 * 30 * 15 + 17 * 3 * 1.5) / 141))
    assert set(s.edges) == {"flange_out", "flange_end", "flange_in", "web_in", "web_end", "web_out"}
    thick = build_shape("angle", dict(h=30, b=20, t=3, tf=5))
    assert thick.moments.A == pytest.approx(3 * 30 + 17 * 5)


@pytest.mark.parametrize("dims, dim", [(dict(h=30, b=3, t=3), "b"), (dict(h=3, b=30, t=3), "h"),
                                       (dict(h=30, b=20, t=3, tf=30), "h")])
def test_impossible_angle_names_the_dimension(dims, dim):
    with pytest.raises(ShapeError) as e:
        build_shape("angle", dims)
    assert e.value.dim == dim


# ── tuhý pohyb ──────────────────────────────────────────────────────────────

MOVES = [Transform(0, 12.5, -7), Transform(math.radians(35), 4, 9), Transform(0, 6, 0, True)]


@pytest.mark.parametrize("tf", MOVES)
def test_group_keeps_its_shape(tf):
    d = doc(part("a", "angle", at(3, 4, 20), h=30, b=20, t=3),
            part("e", "rect", on_edge("a", "web_out", "bottom.a", 2, 1, angle="10"), b=8, h=2),
            part("p", "circle", on_point("a", "tip_h", "centroid", 5, 1), d=4),
            part("m", "angle", at(-20, 5, 15, mirror=True), h=10, b=12, t=2),
            part("n", "rect", on_point("m", "heel", "corner_bl", 1, 2), b=3, h=5))
    moved(d, ["a", "e", "p", "m", "n"], tf)
    assert d.parts["p"].placement.kind == "point" and d.parts["e"].placement.kind == "edge"


def test_member_carried_through_a_foreign_part_moves_once():
    d = doc(part("a", "rect", b=60, h=4), part("x", "rect", on_edge("a", "top", "bottom.mid"), b=10, h=5),
            part("b", "rect", on_edge("x", "top", "bottom.mid"), b=6, h=2))
    before = corners(d)
    moved(d, ["a", "b"], Transform(0, 10, 3))
    assert corners(d)["x"][0] == pytest.approx((before["x"][0][0] + 10, before["x"][0][1] + 3))
    assert d.parts["b"].placement == on_edge("x", "top", "bottom.mid")


@pytest.mark.parametrize("tf", MOVES[:2])
def test_group_anchored_on_a_foreign_arc_does_not_turn(tf):
    d = doc(part("host", "circle", d=50), part("a", "rect", on_edge("host", "rim", "bottom.mid", 5), b=10, h=2),
            part("b", "rect", at(0, 40), b=5, h=5))
    moved(d, ["a", "b"], tf)
    assert d.parts["a"].placement.kind == "edge"


def test_expression_stops_the_group_only_when_it_would_change():
    d = doc(part("a", "rect", at("2*t", 0), b=10, h=2), part("b", "rect", at(0, 9), b=5, h=5, name="Bok"), t=4)
    moved(d, ["a", "b"], Transform(0, 0, 5))
    assert d.parts["a"].placement.d1 == "2*t"
    with pytest.raises(ModelError, match="„a“"):
        move_rigid(d, resolve(d), ["a", "b"], Transform(0, 1, 0))
    carried = doc(part("a", "rect", b=10, h=2),
                  part("b", "rect", on_edge("a", "top", "bottom.mid", "t/3"), b=5, h=5), t=4)
    moved(carried, ["a", "b"], Transform(1.0, 3, 5))
    assert carried.parts["b"].placement.d1 == "t/3"


def test_repeated_moves_do_not_drift():
    d = doc(part("a", "rect", at(0, 0, 33), b=10, h=2),
            part("b", "rect", on_point("a", "centroid", "corner_bl", 1, 2), b=5, h=5))
    before = corners(d)
    for _ in range(72):
        move_rigid(d, resolve(d), ["a", "b"], Transform(math.radians(5)))
    for i, pts in corners(d).items():
        assert [c for p in pts for c in p] == pytest.approx([c for p in before[i] for c in p], abs=1e-6)


def test_members_go_through_nested_operations():
    d = doc(*(part(i, "rect", b=5, h=5) for i in "abcd"))
    union(d, "a", "b")
    union(d, "o1", "c", oid="o2")
    assert members(d, "o2") == ["a", "b", "c"] and members(d, "o1") == ["a", "b"] and members(d, "d") == ["d"]
    union(d, "o3", "o3", oid="o3")
    assert members(d, "o3") == []
    asm = resolve(union(doc(*(part(i, "rect", b=5, h=5) for i in "abc")), "a", "b")).assembly
    assert [asm.outer(i) for i in "abc"] == ["o1", "o1", "c"]


# ── volný pohyb ─────────────────────────────────────────────────────────────

def chain():
    return doc(part("a", "rect", b=60, h=4), part("b", "rect", on_edge("a", "top", "bottom.mid", 3), b=20, h=3),
               part("c", "rect", on_edge("b", "top", "bottom.mid", 1), b=9, h=2))


def test_freeing_cuts_both_directions_and_moves_nothing():
    d = chain()
    before = corners(d)
    set_free(d, resolve(d), "b", True)
    assert d.parts["b"].free and not d.parts["a"].free
    assert [p.placement.kind for p in d.parts.values()] == ["origin"] * 3
    stays(d, before)
    set_free(d, resolve(d), "b", False)
    assert not d.parts["b"].free


def test_freeing_an_operation_keeps_its_inner_anchors():
    d = union(chain(), "b", "c")
    d.parts["x"] = part("x", "rect", on_edge("c", "top", "bottom.mid"), b=4, h=1)
    before = corners(d)
    set_free(d, resolve(d), "o1", True)
    assert d.operations["o1"].free
    assert [d.parts[i].placement.kind for i in "abcx"] == ["origin", "origin", "edge", "origin"]
    stays(d, before)


def test_freeing_works_next_to_a_broken_part():
    d = chain()
    d.parts["b"].dims["h"] = "0"
    set_free(d, resolve(d), "b", True)
    assert {p.placement.kind for p in d.parts.values()} == {"origin"}


def test_anchoring_ends_free_movement():
    d = union(chain(), "b", "c")
    set_free(d, resolve(d), "a", True)
    set_free(d, resolve(d), "o1", True)
    set_placement(d, "c", on_edge("b", "top", "bottom.mid", 2))
    assert d.operations["o1"].free                      # kotva uvnitř celku nevadí
    set_placement(d, "b", on_edge("a", "top", "bottom.mid"))
    assert not d.operations["o1"].free and d.parts["a"].free
    set_placement(d, "a", at(1, 1))
    assert d.parts["a"].free


def test_free_object_neither_snaps_nor_catches():
    o = SnapOptions(reach=2, tidy=0.5)
    d = doc(part("a", "rect", b=60, h=4), part("s", "rect", at(0, 25), b=30, h=3))
    grab = Grab("s", (5, 25))
    assert drag(d, resolve(d), grab, (5, 4), o)[0].kind == "edge"
    for who in ("s", "a"):
        d.parts["s"].free = d.parts["a"].free = False
        set_free(d, resolve(d), who, True)
        p, snap = drag(d, resolve(d), grab, (5, 4), o)
        assert p.kind == "origin" and snap is None, who
    d.parts["a"].free = False
    d.parts["h"] = part("h", "circle", d=2)
    union(d, "a", "h", kind="difference")
    set_free(d, resolve(d), "o1", True)
    assert drag(d, resolve(d), grab, (5, 4), o)[0].kind == "origin"


def test_free_is_saved_and_copied():
    d = union(chain(), "b", "c")
    set_free(d, resolve(d), "o1", True)
    d.parts["a"].free = True
    text = dumps(d, resolve(d))
    assert loads(text) == d
    old = loads(text.replace('"free": true', '"unknown": 1').replace('"free": false', '"unknown": 1'))
    assert not any(x.free for x in (*old.parts.values(), *old.operations.values()))
    paste_parts(d, copy_parts(d, resolve(d), ["a", "b", "c"]))
    assert [o.free for o in d.operations.values()] == [True, True] and sum(p.free for p in d.parts.values()) == 2
