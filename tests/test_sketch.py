"""Kóty a vazby obrysu."""
import math
import random
from copy import deepcopy

import pytest
from builders import doc, part

from sectioner.io.sect import SectError, dumps, loads
from sectioner.io.text import format_outline, parse_outline
from sectioner.model.document import LINE, OUTLINE, ModelError, Part, Placement, Rule
from sectioner.model.edit import rename_parameter, replace_outline
from sectioner.model.nodes import (
    add_rule,
    bend_edge,
    delete_rules,
    evaluator,
    find_rules,
    move_node,
    remove_node,
    set_rule_value,
    split_edge,
)
from sectioner.model.resolve import resolve
from sectioner.model.sketch import Sketch, freedom

PLATE = "0 0\n50 0\n50 20\n0 20\n"
# U plech s ohyby r 5 vně a 3 uvnitř a kruhovou dírou
CHANNEL = """5 0
45 0
arc 50 5 via 48.5355339059 1.4644660941
50 30
48 30
48 5
arc 45 2 via 47.1213203436 2.8786796564
5 2
arc 2 5 via 2.8786796564 2.8786796564
2 30
0 30
0 5
arc 5 0 via 1.4644660941 1.4644660941
"""
HOLE = "0 0\n60 0\n60 40\n0 40\nhole\narc 15 20 via 20 15\narc 25 20 via 20 25\n"


def shape(text, kind=OUTLINE, rules=(), **dims):
    p = Part("p1", "tvar", kind, {k: str(v) for k, v in dims.items()}, Placement(ref="origin"),
             outline=parse_outline(text, None, kind == LINE))
    p.outline.rules = [Rule(f"k{i}", *(str(v) for v in r)) for i, r in enumerate(rules, 1)]
    return doc(p)


def good(d):
    r = resolve(d)
    assert r.errors == {}, r.errors
    return r


def at(r, name):
    return pytest.approx(r.parts["p1"].points[name], abs=1e-6)


def rule(d, kind, *refs, value=None):
    return add_rule(d, good(d), "p1", kind, list(refs), value)


def left(d):
    return freedom(evaluator(good(d).values)(d.parts["p1"].outline))


# ── řešení ──────────────────────────────────────────────────────────────────

def test_plate_is_driven_by_two_dimensions():
    d = shape(PLATE)
    assert find_rules(d, good(d), "p1") == 4 and left(d) == 2
    width = rule(d, "dimension", "e1")
    d.parameters["t"] = "12"
    height = rule(d, "dimension", "e2")
    assert left(d) == 0 and [r.value for r in d.parts["p1"].outline.rules[-2:]] == ["50", "20"]
    set_rule_value(d, good(d), "p1", width, "80")
    set_rule_value(d, good(d), "p1", height, "2*t")
    r = good(d)
    assert (0, 0) == at(r, "n1") and (80, 0) == at(r, "n2") and (80, 24) == at(r, "n3") and (0, 24) == at(r, "n4")
    d.parameters["t"] = "5"
    assert good(d).parts["p1"].moments.A == pytest.approx(800, abs=1e-5)


def test_bent_channel_keeps_its_bends():
    """Importovaný obrys: vazby se najdou samy a tloušťka, šířka i rádius jdou přepsat."""
    d = shape(CHANNEL)
    find_rules(d, good(d), "p1")
    names = {r.kind for r in d.parts["p1"].outline.rules}
    assert {"horizontal", "vertical", "tangent", "concentric"} <= names
    rule(d, "gap", "n1", "e7", value="2")
    rule(d, "length", "n1", "n2")
    width = d.parts["p1"].outline.rules[-1].id
    set_rule_value(d, good(d), "p1", width, "60")
    inner = rule(d, "radius", "e6")
    set_rule_value(d, good(d), "p1", inner, "4")
    r = good(d)
    s = Sketch(evaluator(r.values)(d.parts["p1"].outline))
    assert s.measure("radius", "e6", "") == pytest.approx(4) and s.measure("radius", "e2", "") == pytest.approx(6)
    assert s.measure("gap", "n1", "e7") == pytest.approx(2)
    p = r.parts["p1"].polygon
    assert p.is_valid and p.bounds[2] - p.bounds[0] == pytest.approx(60 + 12, abs=1e-4)


def test_hole_stays_round_and_is_placed_by_its_center():
    d = shape(HOLE)
    find_rules(d, good(d), "p1")
    rule(d, "dimension", "e5", value="8")
    rule(d, "dimension", "e5", "e4", value="25")
    rule(d, "gap", "e5.c", "e1", value="12")
    r = good(d)
    hole = next(iter(r.parts["p1"].polygon.interiors))
    ys, zs = zip(*hole.coords, strict=True)
    assert (min(ys), max(ys), min(zs), max(zs)) == pytest.approx((17, 33, 4, 20), abs=1e-4)
    assert r.parts["p1"].moments.A == pytest.approx(2400 - math.pi * 64, abs=1e-4)


def angle(a, b, c):
    turn = math.atan2(a[1] - b[1], a[0] - b[0]) - math.atan2(c[1] - b[1], c[0] - b[0])
    return abs(math.degrees(math.remainder(turn, 2 * math.pi)))


@pytest.mark.parametrize("kind, refs, value, check", [
    ("dy", ("n1", "n3"), "70", lambda p: p["n3"][0] - p["n1"][0] == pytest.approx(70)),
    ("dz", ("n4", "n1"), "30", lambda p: p["n4"][1] - p["n1"][1] == pytest.approx(30)),
    ("angle", ("e1", "e2"), "75", lambda p: angle(p["n1"], p["n2"], p["n3"]) == pytest.approx(75)),
    ("angle", ("e1",), "10", lambda p: math.degrees(math.atan2(p["n2"][1], p["n2"][0])) == pytest.approx(10)),
    ("length", ("n1", "n3"), "60", lambda p: math.dist(p["n1"], p["n3"]) == pytest.approx(60)),
    ("gap", ("n3", "e1"), "28", lambda p: math.dist(p["n1"], p["n2"]) * 28 == pytest.approx(
        abs(p["n2"][0] * p["n3"][1] - p["n2"][1] * p["n3"][0]))),
])
def test_dimensions_mean_what_they_say(kind, refs, value, check):
    d = shape(PLATE)
    rule(d, kind, *refs, value=value)
    p = good(d).parts["p1"].points
    assert check(p) and p["n1"] == pytest.approx((0, 0))


@pytest.mark.parametrize("kind, refs, check", [
    ("equal", ("e1", "e2"), lambda s: s.span("e1", s.x0) - s.span("e2", s.x0)),
    ("perpendicular", ("e1", "e3"), lambda s: math.cos(s.direction("e1", s.x0) - s.direction("e3", s.x0))),
    ("parallel", ("e1", "e3"), lambda s: math.sin(s.direction("e1", s.x0) - s.direction("e3", s.x0))),
    ("horizontal", ("n2", "n4"), lambda s: s.point("n2", s.x0)[1] - s.point("n4", s.x0)[1]),
    ("vertical", ("e2",), lambda s: s.point("n2", s.x0)[0] - s.point("n3", s.x0)[0]),
])
def test_relations_hold(kind, refs, check):
    d = shape("0 0\n50 5\n60 40\n30 60\n")
    rule(d, kind, *refs)
    assert check(Sketch(evaluator({})(d.parts["p1"].outline))) == pytest.approx(0, abs=1e-5)


def test_first_node_stays_unless_something_else_is_fixed():
    d = shape(PLATE, rules=[("length", "n1", "n2", 80)])
    assert (0, 0) == at(good(d), "n1")
    d = shape(PLATE, rules=[("length", "n1", "n2", 80), ("horizontal", "e1"), ("fix", "n2")])
    r = good(d)
    assert (50, 0) == at(r, "n2") and (-30, 0) == at(r, "n1")
    d = shape("0 0\nw 0\nw 20\n0 20\n", rules=[("length", "n1", "n2", 80), ("horizontal", "e1")])
    d.parameters["w"] = "50"
    assert (-30, 0) == at(good(d), "n1")


def test_big_change_does_not_flip_the_shape():
    d = shape(CHANNEL)
    find_rules(d, good(d), "p1")
    width = rule(d, "length", "n1", "n2")
    for value in ("400", "3", "40"):
        set_rule_value(d, good(d), "p1", width, value)
        assert good(d).parts["p1"].polygon.bounds[2] == pytest.approx(float(value) + 10, abs=1e-2)
    assert good(d).parts["p1"].moments.A == pytest.approx(good(shape(CHANNEL)).parts["p1"].moments.A, rel=1e-3)


def test_random_plates_meet_their_dimensions():
    rng = random.Random(5)
    for _ in range(25):
        n = rng.randint(4, 9)
        nodes = [(100 * math.cos(2 * math.pi * i / n) * rng.uniform(.7, 1.3),
                  100 * math.sin(2 * math.pi * i / n) * rng.uniform(.7, 1.3)) for i in range(n)]
        d = shape("".join(f"{y:.4f} {z:.4f}\n" for y, z in nodes))
        s = Sketch(evaluator({})(d.parts["p1"].outline))
        wanted = {f"e{i + 1}": s.span(f"e{i + 1}", s.x0) * rng.uniform(.8, 1.25) for i in range(n)}
        for e, value in wanted.items():
            rule(d, "dimension", e, value=f"{value:.6f}")
        r = good(d)
        points = [r.parts["p1"].points[f"n{i + 1}"] for i in range(n)]
        for i, value in enumerate(wanted.values()):
            assert math.dist(points[i], points[(i + 1) % n]) == pytest.approx(value, abs=2e-6)


# ── odmítnutí ───────────────────────────────────────────────────────────────

def test_dimension_that_already_follows_is_refused():
    d = shape(PLATE)
    find_rules(d, good(d), "p1")
    rule(d, "dimension", "e1")
    with pytest.raises(ModelError, match="plyne"):
        rule(d, "dimension", "e3")
    with pytest.raises(ModelError, match="plyne"):
        rule(d, "parallel", "e1", "e3")


def test_conflicting_rules_say_which_one():
    d = shape(PLATE, rules=[("length", "n1", "n2", 50), ("length", "n2", "n3", 20), ("length", "n1", "n3", 90)])
    assert "vzdálenost: uzel 1, uzel 3" in resolve(d).errors["p1"]


@pytest.mark.parametrize("kind, refs, value", [
    ("length", ("n1",), None), ("radius", ("e1",), None), ("parallel", ("e1", "n1"), None),
    ("tangent", ("e1", "e2"), None), ("gap", ("n1", "e1"), None), ("fix", ("e1",), None),
    ("length", ("n1", "n2"), "0"), ("length", ("n1", "n2"), "-5"), ("angle", ("e1", "e2"), "200"),
    ("gap", ("n3", "e1"), "-1"), ("dimension", ("n1",), None), ("horizontal", ("n1", "n2", "n3"), None),
    ("concentric", ("e1", "e2"), None), ("equal", ("e1", "n2"), None)])
def test_nonsense_is_refused_with_a_reason(kind, refs, value):
    d = shape(PLATE)
    with pytest.raises(ModelError, match="Vyberte|Hodnota|Úhel"):
        rule(d, kind, *refs, value=value)


# ── úpravy ──────────────────────────────────────────────────────────────────

def test_dragged_node_takes_the_others_along():
    d = shape(PLATE)
    find_rules(d, good(d), "p1")
    move_node(d, good(d), "p1", "n3", (70, 30))
    r = good(d)
    assert (70, 30) == at(r, "n3") and (70, 0) == at(r, "n2") and (0, 30) == at(r, "n4") and (0, 0) == at(r, "n1")
    rule(d, "dimension", "e1")
    move_node(d, good(d), "p1", "n3", (90, 45))
    assert (70, 45) == at(good(d), "n3")
    rule(d, "fix", "n1")
    with pytest.raises(ModelError, match="pevný"):
        move_node(d, good(d), "p1", "n1", (1, 1))


def test_rules_leave_with_what_they_hold():
    d = shape(PLATE)
    find_rules(d, good(d), "p1")
    rule(d, "dimension", "e1")
    bend_edge(d, good(d), "p1", "e2")
    assert [r.kind for r in d.parts["p1"].outline.rules] == ["horizontal", "horizontal", "vertical", "length"]
    new = split_edge(d, good(d), "p1", "e1", (30, 0))
    assert len(d.parts["p1"].outline.rules) == 4
    remove_node(d, good(d), "p1", "n2")
    assert {r.kind for r in d.parts["p1"].outline.rules} == {"horizontal", "vertical"} and new
    good(d)


def test_arc_given_by_radius_gets_a_dimension():
    d = shape("0 0\n50 0\narc 60 10 r R\n60 40\n0 40\n")
    d.parameters["R"] = "10"
    rule(d, "tangent", "e1", "e2")
    rules = d.parts["p1"].outline.rules
    assert [(r.kind, r.value) for r in rules] == [("radius", "R"), ("tangent", "")]
    d.parameters["R"] = "14"
    good(d)
    d = shape("0 0\n50 0\narc 60 10 r 10\n60 40\n0 40\n")
    rule(d, "dimension", "e2")
    assert [(r.kind, r.value) for r in d.parts["p1"].outline.rules] == [("radius", "10")]


def test_spline_joins_a_line_smoothly():
    d = shape("0 0\n50 0\n50 20\narc 0 20 bez 40 35 10 40\n")
    rule(d, "tangent", "e2", "e3")
    s = Sketch(evaluator({})(d.parts["p1"].outline))
    assert math.sin(s.direction("e2", s.x0, "n3") - s.direction("e3", s.x0, "n3")) == pytest.approx(0, abs=1e-6)


def test_line_with_thickness_has_dimensions_too():
    d = shape("0 0\n40 0\n40 25\n", LINE, t=2)
    find_rules(d, good(d), "p1")
    rule(d, "dimension", "e1", value="60")
    assert good(d).parts["p1"].moments.A == pytest.approx(170)


def test_text_and_replacement_keep_the_rules():
    d = shape(PLATE)
    find_rules(d, good(d), "p1")
    old = d.parts["p1"].outline
    new = parse_outline(format_outline(old).replace("50 20", "50 25").replace("0 20", "0 25"), old)
    replace_outline(d, good(d), "p1", new)
    assert len(d.parts["p1"].outline.rules) == 4 and good(d).parts["p1"].moments.A == pytest.approx(1250)


def test_renamed_parameter_and_deleted_rule():
    d = shape(PLATE, rules=[("length", "n1", "n2", "2*w")])
    d.parameters["w"] = "30"
    rename_parameter(d, "w", "šířka")
    assert d.parts["p1"].outline.rules[0].value == "2*šířka" and good(d)
    delete_rules(d, "p1", ["k1"])
    assert d.parts["p1"].outline.rules == [] and (50, 0) == at(good(d), "n2")


# ── soubor a relace s oknem ─────────────────────────────────────────────────

def test_file_format():
    d = shape(PLATE, rules=[("length", "n1", "n2", "60"), ("horizontal", "e1")])
    text = dumps(d, good(d))
    assert '"version": 5' in text and loads(text) == d
    assert '"rules"' not in dumps(shape(PLATE), good(shape(PLATE)))
    for a, b in (('"horizontal"', '"sideways"'), ('"k2"', '"k1"')):
        with pytest.raises(SectError):
            loads(text.replace(a, b))


def test_session_writes_the_solved_coordinates(session):
    session.change("", lambda d: d.parts.update(shape(PLATE).parts))
    session.change("", lambda d: find_rules(d, session.resolved, "p1"))
    session.change("", lambda d: d.parameters.__setitem__("w", "70"))
    session.change("", lambda d: add_rule(d, session.resolved, "p1", "dimension", ["e1"], "w"))
    assert format_outline(session.document.parts["p1"].outline) == "0 0\n70 0\n70 20\n0 20\n"
    session.change("", lambda d: d.parameters.__setitem__("w", "90"))
    nodes = session.document.parts["p1"].outline.loops[0]
    assert [n.y for n in nodes] == ["0", "90", "90", "0"]
    before = deepcopy(session.document)
    session.change("", lambda d: d.parts.__setitem__("x", part("x", "rect", b=1, h=1)))
    assert session.document.parts["p1"] == before.parts["p1"]
    assert "vzdálenost" in session.change("", lambda d: d.parameters.__setitem__("w", "0"))


def test_two_hundred_nodes_are_quick():
    import time
    n = 200
    text = "".join(f"{1000 * math.cos(2 * math.pi * i / n):.6f} {1000 * math.sin(2 * math.pi * i / n):.6f}\n"
                   for i in range(n))
    d = shape(text)
    start = time.perf_counter()
    for i in range(1, n, 2):
        d.parts["p1"].outline.rules.append(Rule(f"k{i}", "length", f"n{i}", f"n{i + 1}", "31.5"))
    good(d)
    assert time.perf_counter() - start < 2.0
