import math

import pytest
from builders import on_edge, part

from sectioner.calc.area import section_properties
from sectioner.io.text import parse_outline
from sectioner.model.document import Document, ModelError, Part, Placement
from sectioner.model.nodes import bend_edge, make_loop, move_node, remove_node, split_edge
from sectioner.model.resolve import resolve

BOX = "0 0\n60 0\n60 10\n0 10"


def shape(text, *others, **place):
    p = Part("o", "O", "outline", placement=Placement(ref="origin", **place), outline=parse_outline(text))
    return Document(parts={x.id: x for x in (p, *others)})


def area(d):
    r = resolve(d)
    assert r.errors == {}
    return section_properties(r).A


@pytest.mark.parametrize("text, edge, at", [
    (BOX, "e1", (20, 3)), (BOX, "e3", (20, 12)), ("0 0\n0 10\n60 10\n60 0", "e1", (1, 4)),
    ("10 0\narc -10 0 via 0 10", "e1", (3, 30)), ("10 0\narc -10 0 via 0 10", "e2", (4, 1)),
    ("0 0\n10 0\narc 0 10 r -10", "e2", (4, 4)), (BOX + "\nhole\n10 3\n20 3\narc 10 8 r 20", "e6", (15, 5))])
@pytest.mark.parametrize("mirror", [False, True])
def test_split_does_not_change_the_shape(text, edge, at, mirror):
    d = shape(text, mirror=mirror, angle="30", d1="5")
    before, r = area(d), resolve(d)
    n = split_edge(d, r, "o", edge, r.parts["o"].transform.apply(at))
    assert area(d) == pytest.approx(before, rel=1e-6)
    p = resolve(d).parts["o"].local_points[n]
    assert math.dist(p, at) < 25 and len(resolve(d).parts["o"].edges) == len(r.parts["o"].edges) + 1


def test_split_keeps_anchored_parts():
    d = shape(BOX, part("s", "rect", on_edge("o", "e3", "bottom.mid", 5), b=5, h=1))
    before = resolve(d).parts["s"].points["centroid"]
    split_edge(d, resolve(d), "o", "e3", (30, 10))
    assert resolve(d).parts["s"].points["centroid"] == pytest.approx(before)
    assert d.parts["s"].placement.kind == "edge"


def test_moving_respects_expressions():
    d = shape("0 0\nb 0\nb 10\n0 10")
    d.parameters["b"] = "60"
    move_node(d, resolve(d), "o", "n2", (70, -5))
    n = d.parts["o"].outline.loops[0][1]
    assert (n.y, n.z) == ("b", "-5")


def test_removing_nodes():
    d = shape("0 0\n60 0\n60 10\n30 20\n0 10\nhole\n10 3\n20 3\n20 8")
    remove_node(d, resolve(d), "o", "n4")
    assert area(d) == pytest.approx(600 - 25)
    remove_node(d, resolve(d), "o", "n6")
    assert area(d) == pytest.approx(600) and len(d.parts["o"].outline.loops) == 1
    remove_node(d, resolve(d), "o", "n1")
    with pytest.raises(ModelError):
        remove_node(d, resolve(d), "o", "n2")


@pytest.mark.parametrize("text", [BOX, "0 0\n0 10\n60 10\n60 0"])
def test_bending_bulges_outwards_and_back(text):
    d = shape(text)
    bend_edge(d, resolve(d), "o", "e1")
    assert area(d) > 600
    bend_edge(d, resolve(d), "o", "e1")
    assert area(d) == pytest.approx(600)


def test_loop_from_points():
    d = shape(BOX)
    d.parts["o"].outline = make_loop([((10, 0), (0, -10)), ((-10, 0), (0, 10))])
    assert area(d) == pytest.approx(100 * math.pi)
    more = make_loop([((10, 10), None), ((20, 10), None), ((20, 20), None)],
                     parse_outline("0 0\n50 0\n50 30\n0 30"))
    d.parts["o"].outline = more
    assert area(d) == pytest.approx(1450)
