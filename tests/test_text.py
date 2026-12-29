import math

import pytest
from builders import at, on_edge, on_point, part

from sectioner.calc.area import section_properties
from sectioner.io.text import TextError, format_outline, parse_outline
from sectioner.model.document import CustomPoint, Document, ModelError, Part, Placement
from sectioner.model.edit import replace_outline
from sectioner.model.resolve import resolve

SAMPLE = """0 0
50 0
arc 60 10 r 10
60 40
0 40
hole
10 10
20 10
20 20
"""


def outline_doc(text, *others, **parameters):
    p = Part("o", "Obrys", "outline", placement=Placement(ref="origin"), outline=parse_outline(text))
    return Document(parameters=parameters, parts={x.id: x for x in (p, *others)})


def area(text, **parameters):
    r = resolve(outline_doc(text, **parameters))
    assert r.errors == {}
    return section_properties(r).A


def test_format_round_trip():
    o = parse_outline(SAMPLE)
    assert format_outline(o) == SAMPLE
    assert parse_outline(format_outline(o), o) == o


def test_area_with_a_fillet_and_a_hole():
    assert area(SAMPLE) == pytest.approx(60 * 40 - 100 * (1 - math.pi / 4) - 50)


@pytest.mark.parametrize("line", ["10,5 20", "10,5;20", "10.5\t20", "  10,5   20  # poznámka"])
def test_separators(line):
    n = parse_outline(f"0 0\n{line}\n0 20").loops[0][1]
    assert (n.y.replace(",", "."), n.z) == ("10.5", "20")


def test_expressions_and_direction_do_not_matter():
    assert area("0 0\n0 h\n2*h h\n2*h 0", h="10") == pytest.approx(200)


def test_arc_through_a_point_and_closing_arc():
    half = area("10 0\narc -10 0 via 0 10")
    assert half == pytest.approx(math.pi * 50)
    assert area("arc 10 0 via 0 -10\narc -10 0 via 0 10") == pytest.approx(math.pi * 100)


def test_negative_radius_cuts_in():
    assert area("0 0\n10 0\narc 0 10 r -10") == pytest.approx(100 - math.pi * 25)


def test_triangle_moduli():
    p = section_properties(resolve(outline_doc("0 0\n10 0\n5 20")))
    assert p.Iy == pytest.approx(10 * 20**3 / 36)
    assert sorted((p.W1_pos, p.W1_neg)) == pytest.approx([10 * 400 / 24, 10 * 400 / 12])


@pytest.mark.parametrize("text, line", [
    ("0 0\n1\n2 2", 2), ("0 0\n1 1 1\n2 2", 2), ("0 0\n5 0\narc 2 2\n0 1", 3),
    ("0 0\n5 0\narc 2 2 q 3\n0 1", 3), ("0 0\n1+ 2\n3 3", 2), ("hole\n0 0\n1 1\n2 0", 1), ("0 0\n1 1", 2), ("", 1),
    ("0 0\n9 0\n9 9\nhole\n1 1\n2 1", 6),
])
def test_text_errors_name_the_line(text, line):
    with pytest.raises(TextError) as e:
        parse_outline(text)
    assert e.value.line == line


@pytest.mark.parametrize("text", [
    "0 0\n10 10\n10 0\n0 10",                               # protíná se
    "0 0\n10 0\n10 10\n0 10\nhole\n20 20\n21 20\n21 21",    # díra mimo
    "0 0\n10 0\n10 10\n0 10\nhole\n5 5\n15 5\n15 6",        # díra přes okraj
    "0 0\n10 0\narc 10 10 r 4\n0 10",                       # rádius menší než půlka tětivy
    "0 0\n10 0\n10 0\n0 10",                                # dva stejné uzly
    "0 0\n10 0\n20 0",                                      # nulová plocha
])
def test_impossible_outlines_are_explained(text):
    assert resolve(outline_doc(text)).errors["o"]


def test_inserted_row_keeps_other_identities():
    old = parse_outline("0 0\n60 0\n60 4\n0 4")
    new = parse_outline("0 0\n20 0\n60 0\n60 4\n0 5", old)
    ids = [n.id for n in old.loops[0]]
    got = [n.id for n in new.loops[0]]
    assert [got[0], *got[2:]] == ids and got[1] not in ids
    assert len({n.edge for n in new.loops[0]}) == 5


BASE = "0 0\n60 0\n60 4\n0 4"


def edited(d, text):
    new = parse_outline(text, d.parts["o"].outline)
    replace_outline(d, resolve(d), "o", new)
    r = resolve(d)
    assert r.errors == {}
    return r


def test_splitting_an_edge_does_not_move_what_is_anchored_on_it():
    edge = parse_outline(BASE).loops[0][0].edge
    d = outline_doc(BASE, part("s", "rect", on_edge("o", edge, "bottom.mid", 3), b=5, h=1))
    before = resolve(d).parts["s"].points["centroid"]
    assert before == pytest.approx((27, -0.5))
    r = edited(d, "0 0\n20 0\n60 0\n60 4\n0 4")
    assert r.parts["s"].points["centroid"] == pytest.approx(before)
    assert d.parts["s"].placement.kind == "edge" and d.parts["s"].placement.target.name != edge


def test_moving_a_node_carries_the_anchored_part():
    edge = parse_outline(BASE).loops[0][2].edge
    d = outline_doc(BASE, part("s", "rect", on_edge("o", edge, "bottom.mid"), b=5, h=1))
    r = edited(d, "0 0\n60 0\n60 6\n0 6")
    assert r.parts["s"].points["bottom.mid"] == pytest.approx((30, 6))


def test_removed_node_leaves_the_part_in_place():
    o = parse_outline("0 0\n60 0\n60 4\n30 9\n0 4").loops[0]
    d = outline_doc("0 0\n60 0\n60 4\n30 9\n0 4", part("s", "circle", on_point("o", o[3].id, "centroid"), d=1),
                    part("t", "rect", on_edge("o", o[3].edge, "bottom.mid"), b=5, h=1))
    before = {n: resolve(d).parts[n].points["centroid"] for n in "st"}
    r = edited(d, BASE)
    for n in "st":
        assert r.parts[n].points["centroid"] == pytest.approx(before[n])
        assert d.parts[n].placement.kind == "origin"


def test_own_reference_to_a_removed_node():
    d = outline_doc("0 0\n60 0\n60 4\n30 9\n0 4")
    node = d.parts["o"].outline.loops[0][3].id
    d.parts["o"].points.append(CustomPoint("x", node, "1", "0"))
    d.parts["o"].placement = Placement(ref=node, d1="100", d2="50", angle="30")
    before = resolve(d).parts["o"].points
    r = edited(d, BASE)
    assert r.parts["o"].points["x"] == pytest.approx(before["x"])
    assert r.parts["o"].points["origin"] == pytest.approx(before["origin"])


def test_invalid_replacement_is_refused():
    d = outline_doc(BASE)
    with pytest.raises(ModelError):
        replace_outline(d, resolve(d), "o", parse_outline("0 0\n10 10\n10 0\n0 10"))
    assert format_outline(d.parts["o"].outline).split() == BASE.split()


def test_mirrored_outline_keeps_node_names():
    d = outline_doc(BASE)
    d.parts["o"].placement = at(ref="origin", mirror=True)
    n = d.parts["o"].outline.loops[0][1].id
    assert resolve(d).parts["o"].points[n] == pytest.approx((-60, 0))
