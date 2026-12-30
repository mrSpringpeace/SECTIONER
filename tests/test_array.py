import math

import pytest
from builders import at, doc, line_part, on_edge, part

from sectioner.calc.area import section_properties
from sectioner.calc.torsion import compute_torsion, torsion_solids
from sectioner.geometry.curves import Transform
from sectioner.io.clip import copy_parts, paste_parts
from sectioner.io.sect import SectError, dumps, loads
from sectioner.model.array import change_piece, detach, explode, start_array
from sectioner.model.document import Array, GeomRef, Operation, Piece
from sectioner.model.edit import (
    delete_parameter,
    delete_part,
    move_rigid,
    part_to_outline,
    rename_parameter,
    set_free,
)
from sectioner.model.nodes import split_edge
from sectioner.model.resolve import resolve
from sectioner.model.snapping import Grab, SnapOptions, drag

SKIN = "-200 0\narc 200 0 r 200"


def row(place=None, **array):
    """Potah z půlkruhu a na jeho vnitřní straně řada plechů."""
    d = doc(line_part("a", SKIN, 2, "right"),
            part("s", "rect", place or on_edge("a", "left", "bottom.mid", 30, 0, datum="a"), "Žebro 1", b=2, h=20))
    d.parts["s"].array = Array(**{k: str(v) if k != "pieces" else v for k, v in array.items()})
    return d


def good(d):
    r = resolve(d)
    assert r.errors == {}, r.errors
    return r


def angles(r):
    """Úhlové polohy kusů na potahu."""
    out = []
    for i, b in r.bodies.items():
        if i.startswith("s"):
            y, z = b.points["bottom.mid"]
            assert math.hypot(y, z) == pytest.approx(200)
            out.append(math.atan2(z, y) * 200 % (400 * math.pi) - 200 * math.pi)
    return out


def test_count_alone_spreads_the_pieces_to_the_end():
    r = good(row(count=5, end=50))
    length = 200 * math.pi
    assert angles(r) == pytest.approx([30 + i * (length - 80) / 4 for i in range(5)])
    assert list(r.copies) == ["s#2", "s#3", "s#4", "s#5"]
    for b in r.bodies.values():
        if b.id != "a":                          # kolmo na potah, dovnitř
            y, z = b.points["bottom.mid"]
            assert b.points["top.mid"] == pytest.approx((y * 0.9, z * 0.9))


def test_pitch_alone_fits_as_many_as_possible():
    assert angles(good(row(pitch=100))) == pytest.approx([30, 130, 230, 330, 430, 530])
    assert len(angles(good(row(pitch=100, end="98.4")))) == 5


def test_both_keep_the_pitch_and_report_what_is_missing():
    r = good(row(count=4, pitch=50))
    assert angles(r) == pytest.approx([30, 80, 130, 180]) and r.spreads["s"].missing == 0
    r = good(row(count=9, pitch=100))
    assert len(angles(r)) == 6 and r.spreads["s"].missing == 3


@pytest.mark.parametrize("datum, first, last", [("a", 30, 600), ("b", 200 * math.pi - 30, 28)])
def test_array_runs_away_from_its_datum(datum, first, last):
    d1 = 30 if datum == "a" else -30
    r = good(row(on_edge("a", "left", "bottom.mid", d1, 0, datum=datum), count=2,
                 end=28 if datum == "b" else 200 * math.pi - 600))
    assert angles(r) == pytest.approx([first, last])


def test_closed_track_is_divided_all_around():
    d = doc(part("t", "tube", d=100, t=2), part("s", "rect", on_edge("t", "rim", "bottom.mid", 7), b=2, h=10))
    d.parts["s"].array = Array("6")
    r = good(d)
    pts = [b.points["centroid"] for i, b in r.bodies.items() if i != "t"]
    assert len(pts) == 6
    gaps = [math.dist(p, q) for p, q in zip(pts, pts[1:] + pts[:1], strict=True)]
    assert gaps == pytest.approx([55] * 6)
    for array, n in ((Array(pitch=str(100 * math.pi / 8)), 8), (Array(pitch="50"), 6), (Array("9", "50"), 7)):
        d.parts["s"].array = array
        assert len(good(d).copies) + 1 == n


@pytest.mark.parametrize("mirror", [False, True])
def test_mirrored_host_keeps_the_pieces_on_its_edge(mirror):
    d = doc(part("p", "rect", at(3, 4, 20, mirror=mirror), b=100, h=4),
            part("s", "rect", on_edge("p", "top", "bottom.mid", -10 if mirror else 10, 0, datum="a"), b=2, h=10))
    d.parts["s"].array = Array("4", end="10")
    r = good(d)
    edge = r.parts["p"].edges["top"]
    found = [edge.project(b.points["bottom.mid"], "a")[0] for i, b in r.bodies.items() if i != "p"]
    assert found == pytest.approx([(-1 if mirror else 1) * x for x in (10, 110 / 3, 190 / 3, 90)])


def test_straight_array_without_an_edge():
    d = doc(part("s", "rect", at(5, 5), b=2, h=10))
    d.parts["s"].array = Array("3", "20", direction="90")
    assert [b.points["centroid"] for b in good(d).bodies.values()] == [
        pytest.approx(p) for p in ((5, 5), (5, 25), (5, 45))]


@pytest.mark.parametrize("array, word", [
    ({}, "počet nebo rozteč"), ({"count": 0}, "celé číslo"), ({"count": 2.5}, "celé číslo"),
    ({"pitch": -3}, "větší než nula"), ({"count": 3, "end": 700}, "nevejde"), ({"pitch": 0.01}, "celé číslo"),
    ({"count": "x"}, "x")])
def test_wrong_array_is_explained(array, word):
    r = resolve(row(**array))
    assert word in r.errors["s"] and "s" not in r.parts and not r.assembly.top[1:]
    straight = doc(part("s", "rect", b=2, h=10))
    straight.parts["s"].array = Array("3")
    assert "počet i rozteč" in resolve(straight).errors["s"]


def test_exceptions_belong_to_single_pieces():
    d = row(count=5, pitch=50)
    change_piece(d.parts["s"], 3, shift="7")
    change_piece(d.parts["s"], 4, omit=True)
    r = good(d)
    assert angles(r) == pytest.approx([30, 80, 137, 230]) and "s#4" not in r.copies
    change_piece(d.parts["s"], 3, shift="0")
    assert list(d.parts["s"].array.pieces) == ["4"]
    with pytest.raises(ValueError, match="První kus"):
        change_piece(d.parts["s"], 1, omit=True)


def test_shape_changes_every_piece_and_counts_in_the_section():
    d = row(count=5, pitch=50)
    one, five = section_properties(good(row(count=1))), section_properties(good(d))
    assert five.A - one.A == pytest.approx(4 * 40)
    d.parts["s"].dims["h"] = "30"
    assert section_properties(good(d)).A - five.A == pytest.approx(5 * 20)


def test_operation_uses_all_pieces():
    d = doc(part("p", "rect", b=200, h=10), part("h", "circle", at(-80, 0), d=6))
    d.parts["h"].array = Array("5", "40")
    d.operations["o"] = Operation("o", "o", "difference", "p", ["h"])
    r = good(d)
    assert r.assembly.top == ["o"] and r.assembly.outer("h#3") == "o"
    assert section_properties(r).A == pytest.approx(2000 - 5 * math.pi * 9, rel=1e-4)
    d.operations["o"] = Operation("o", "o", "union", "h", ["p"])
    assert section_properties(good(d)).A == pytest.approx(2000, rel=1e-6)


def test_part_can_be_anchored_to_one_piece():
    d = row(count=5, pitch=50)
    d.parts["t"] = part("t", "rect", on_edge("s", "top", "bottom.mid"), b=10, h=2)
    d.parts["t"].placement.target = GeomRef("s", "top", "4")
    r = good(d)
    assert r.parts["t"].points["bottom.mid"] == pytest.approx(r.copies["s#4"].points["top.mid"])
    assert loads(dumps(d, r)) == d
    d.parts["s"].array.count = "3"
    assert "Kus 4" in resolve(d).errors["t"]


def test_detached_piece_stays_and_takes_its_guests():
    d = row(count=5, pitch=50)
    d.parts["t"] = part("t", "rect", on_edge("s", "top", "bottom.mid"), b=10, h=2)
    d.parts["t"].placement.target = GeomRef("s", "top", "4")
    d.accepted = [("a", "s")]
    before = good(d)
    new = detach(d, before, "s", 4)
    after = good(d)
    assert d.parts[new].name == "Žebro 2" and d.parts[new].array is None and ("a", new) in d.accepted
    assert after.parts[new].points["top.mid"] == pytest.approx(before.copies["s#4"].points["top.mid"])
    assert after.parts["t"].points["centroid"] == pytest.approx(before.parts["t"].points["centroid"])
    assert "s#4" not in after.copies and section_properties(after).A == pytest.approx(section_properties(before).A)
    d.parts[new].dims["h"] = "40"
    assert good(d).copies["s#3"].shape.moments.A == pytest.approx(40)


def test_detaching_inside_an_operation():
    d = doc(part("p", "rect", b=200, h=10), part("h", "circle", at(-80, 0), d=6))
    d.parts["h"].array = Array("5", "40")
    d.operations["o"] = Operation("o", "o", "difference", "p", ["h"])
    area = section_properties(good(d)).A
    new = detach(d, good(d), "h", 2)
    assert d.operations["o"].tools == ["h", new] and section_properties(good(d)).A == pytest.approx(area)
    d.operations["o"] = Operation("o", "o", "difference", "h", ["p"])
    d.parts["p"].placement.d1 = "160"
    with pytest.raises(ValueError, match="osamostatnit"):
        detach(d, good(d), "h", 3)


def places(r):
    return sorted((round(b.points["centroid"][0], 6), round(b.points["centroid"][1], 6))
                  for i, b in r.bodies.items() if i != "a")


@pytest.mark.parametrize("how", ["explode", "delete", "free", "convert", "copy"])
def test_pieces_stay_when_the_array_loses_its_track(how):
    d = row(count=5, pitch=50)
    change_piece(d.parts["s"], 3, shift="7")
    before = good(d)
    if how == "explode":
        assert len(explode(d, before, "s")) == 5
    elif how == "delete":
        delete_part(d, before, "a")
    elif how == "free":
        set_free(d, before, "s", True)
    elif how == "convert":
        part_to_outline(d, before, "a")
    else:
        from sectioner.model.document import Document
        text, d = copy_parts(d, before, ["s"]), Document()
        assert len(paste_parts(d, text)) == 5
    assert places(good(d)) == places(before)


def test_split_of_the_host_edge_does_not_move_the_pieces():
    d = row(on_edge("a", "e1_l", "bottom.mid", 30, 0, datum="a"), count=5)
    before = good(d)
    split_edge(d, before, "a", "e1", (0, -200))
    assert places(good(d)) == places(before)
    whole = row(count=5)
    before = good(whole)
    split_edge(whole, before, "a", "e1", (0, -200))
    assert whole.parts["s"].array is not None
    for p, q in zip(places(good(whole)), places(before), strict=True):
        assert p == pytest.approx(q, abs=1e-5)


def test_host_with_its_array_moves_as_one_body():
    d = row(count=4, pitch=50)
    d.parts["f"] = part("f", "rect", at(0, 0), b=2, h=10)
    d.parts["f"].array = Array("3", "20", direction="30")
    before = good(d)
    for tf in (Transform(0.4, 5, -7), Transform(0.3, 2, 1, True)):
        copy = loads(dumps(d, before))
        move_rigid(copy, before, ["a", "s", "f"], tf)
        after = good(copy)
        for i, b in before.bodies.items():
            assert after.bodies[i].points["centroid"] == pytest.approx(tf.apply(b.points["centroid"]), abs=1e-6), i
    with pytest.raises(ValueError, match="mimo něj"):
        move_rigid(d, before, ["s", "f"], Transform(0, 5, 0))


def test_parameters_reach_into_the_array():
    d = row(count="n", pitch="p", pieces={"2": Piece("p/10")})
    d.parameters = {"n": "4", "p": "50"}
    rename_parameter(d, "p", "krok")
    assert angles(good(d)) == pytest.approx([30, 85, 130, 180])
    with pytest.raises(ValueError, match="Žebro"):
        delete_parameter(d, "krok")


def test_file_format():
    d = row(count=4, pieces={"3": Piece("5", True)})
    text = dumps(d, good(d))
    assert loads(text) == d and '"version": 2' in text
    plain = doc(part("s", "rect", b=2, h=10))
    assert '"version": 1' in dumps(plain, good(plain))
    for a, b in (('"3": {', '"x": {'), ('"version": 2', '"version": 99'), ('"id": "s"', '"id": "s#2"')):
        with pytest.raises(SectError):
            loads(text.replace(a, b))


def test_accepted_contact_covers_the_whole_row():
    d = row(on_edge("a", "left", "bottom.mid", 30, 0.05, datum="a"), count=5)
    assert len(good(d).assembly.warnings) == 5
    d.accepted = [("a", "s")]
    assert good(d).assembly.warnings == []


def test_dragged_array_stays_on_its_track_and_offers_its_pieces():
    d = row(count=5, pitch=50)
    r = good(d)
    start = r.parts["s"].points["bottom.mid"]
    turned = Transform(0.1).apply(start)                   # o 0,1 rad po potahu
    p, _ = drag(d, r, Grab("s", start, "bottom.mid"), turned, SnapOptions(reach=2))
    assert p.target == GeomRef("a", "left") and float(p.d1) == pytest.approx(50) and p.d2 == "0"
    d.parts["x"] = part("x", "rect", at(0, 100), b=4, h=4)
    r = good(d)
    goal = r.copies["s#3"].points["corner_tl"]
    p, snap = drag(d, r, Grab("x", r.parts["x"].points["centroid"], "centroid"), goal, SnapOptions(reach=2))
    assert snap.target == GeomRef("s", "corner_tl", "3")
    d.parts["x"].placement = p
    assert good(d).parts["x"].points["centroid"] == pytest.approx(goal)


def test_tub_with_an_array_of_stringers():
    d = doc(line_part("a", "-600 0\narc 600 0 r 600", 1.2, "right"),
            part("s", "bent_hat", on_edge("a", "left", "base", 60, 0, datum="a"),
                 h=25, b_top=30, b_lip=15, t=1.5, r=3))
    d.parts["s"].array = Array("12", end="60")
    r = good(d)
    t = compute_torsion(*torsion_solids(r))
    assert t.midline and t.reasons == {} and t.y_sc == pytest.approx(0, abs=0.1)
    assert t.z_sc < section_properties(r).cz - 100


def test_new_array_is_symmetric_on_the_whole_side():
    for d1 in (-250, 250):
        d = row(on_edge("a", "e1_l", "bottom.mid", d1))
        d.parts["s"].array = None
        before = good(d)
        start_array(d, before, "s")
        r = good(d)
        assert d.parts["s"].placement.target.name == "left" and len(r.copies) == 4
        assert r.parts["s"].points["centroid"] == pytest.approx(before.parts["s"].points["centroid"])
        assert sum(angles(r)) == pytest.approx(5 * 100 * math.pi)
    d = doc(part("s", "rect", b=30, h=10))
    start_array(d, good(d), "s")
    assert d.parts["s"].array == Array("3", "50")
