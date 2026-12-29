"""Chyby nalezené při kontrole jádra; každá má svůj původní vstup."""
import math
import time

import pytest
from builders import at, doc, on_edge, on_point, part
from shapely.geometry import box

from sectioner.calc.area import section_properties
from sectioner.calc.torsion import compute_torsion, torsion_solids
from sectioner.calc.torsion_worker import TorsionWorker
from sectioner.io.beamer import beamer_section
from sectioner.io.sect import SectError, loads
from sectioner.io.text import parse_outline
from sectioner.model.document import CustomPoint, Document, Operation, Part, Placement
from sectioner.model.edit import move_by, rebase, replace_outline
from sectioner.model.resolve import resolve


def outline(text, *others):
    p = Part("o", "O", "outline", placement=Placement(ref="origin"), outline=parse_outline(text))
    return Document(parts={x.id: x for x in (p, *others)})


@pytest.mark.parametrize("p", [
    part("a", "ext_t", b=60, h=20, tw=3, tf=3, r1=1),
    part("a", "ext_t", at(angle=90), b=60, h=20, tw=3, tf=3, r1=1),
    part("a", "ext_u", at(mirror=True), h=60, b=20, tw=3, tf=3, r1=1),
    part("a", "ext_u", h=60, b=20, tw=3, tf=3, r1=1),
    part("a", "ext_l", at(angle=77), h=60, b=20, tw=3, tf=3, r1=1)])
def test_principal_moduli_match_the_reported_angle(p):
    r = resolve(doc(p))
    q = section_properties(r)
    a = math.radians(q.alpha)
    pts = [(y - q.cy, z - q.cz) for y, z in r.parts["a"].region.outer.flatten(lambda _r: 1e-6)]
    e1 = [-y * math.sin(a) + z * math.cos(a) for y, z in pts]
    e2 = [y * math.cos(a) + z * math.sin(a) for y, z in pts]
    assert (q.W1_pos, q.W1_neg) == pytest.approx((q.I1 / max(e1), -q.I1 / min(e1)), rel=1e-6)
    assert (q.W2_pos, q.W2_neg) == pytest.approx((q.I2 / max(e2), -q.I2 / min(e2)), rel=1e-6)


@pytest.mark.parametrize("d", [
    doc(part("a", "rect", b=60, h=4),
        part("b", "rect", on_point("a", "top.mid", "corner_bl", angle="10"), b=10, h=4)),
    doc(part("a", "circle", at(-10, 0), d=20), part("b", "circle", at(10, 0, 0.3), d=20)),
    doc(part("a", "circle", at(-0.5, 0), d=1), part("b", "circle", at(0.5, 0, 0.3), d=1)),
    doc(part("a", "rect", b=60, h=4), part("b", "circle", at(0, 12), d=20))])
def test_point_contact_does_not_join(d):
    r = resolve(d)
    assert [c.kind for c in r.assembly.contacts] == ["point"] == [c.kind for c in r.assembly.warnings]
    assert len(r.assembly.joined) == 2 and len(beamer_section(r)["bodies"]) == 2


def test_web_on_a_flange_is_a_real_joint():
    r = resolve(doc(part("a", "rect", b=60, h=10),
                    part("b", "rect", on_edge("a", "top", "bottom.mid"), b=1, h=30)))
    assert [c.kind for c in r.assembly.contacts] == ["touch"] and len(r.assembly.joined) == 1


@pytest.mark.parametrize("bore", [40.0, 40.0098, 39.996])
def test_concentric_parts_have_no_false_holes(bore):
    r = resolve(doc(part("a", "circle", d=40), part("b", "tube", at(angle=0.2), d=bore + 4, t=2)))
    body, = r.assembly.joined
    assert not body.interiors and section_properties(r).perimeter == pytest.approx(math.pi * (bore + 4), rel=1e-3)
    assert not beamer_section(r)["bodies"][0]["holes"]


def test_subtracting_the_same_circle_leaves_nothing():
    d = doc(part("a", "circle", d=20), part("b", "circle", at(angle=90), d=20))
    d.operations["o"] = Operation("o", "o", "difference", "a", ["b"])
    assert "o" in resolve(d).errors


def test_torsion_of_an_invalid_or_empty_section():
    for d in (doc(part("a", "rect", b=10, h=0), part("b", "rect", b=10, h=2)), doc()):
        r = compute_torsion(*torsion_solids(resolve(d)))
        assert r.IT_joined is None and r.IT_separate is None
        assert {"IT_joined", "IT_separate", "y_sc"} <= set(r.reasons)


@pytest.mark.parametrize("hole", ["2 0\n8 0\n8 3\n2 3", "0 0\n10 0\n10 10\n0 10"])
def test_hole_on_the_boundary_is_refused(hole):
    assert "o" in resolve(outline("0 0\n10 0\n10 10\n0 10\nhole\n" + hole)).errors


BOW = "10 0\narc -10 0 via 0 10\n0 -5"


def test_splitting_an_arc_does_not_move_what_is_on_it():
    d = outline(BOW, part("s", "rect", on_edge("o", "e1", "bottom.mid", -4), b=2, h=1))
    before = resolve(d).parts["s"].points["centroid"]
    split = parse_outline("10 0\narc 0 10 r 10\narc -10 0 r 10\n0 -5", d.parts["o"].outline)
    replace_outline(d, resolve(d), "o", split)
    assert resolve(d).parts["s"].points["centroid"] == pytest.approx(before)
    assert d.parts["s"].placement.kind == "edge"


def test_arc_centre_disappears_with_the_arc():
    d = outline(BOW, part("s", "rect", on_point("o", "e1.center", "bottom.mid", 1), b=2, h=1))
    d.parts["o"].points.append(CustomPoint("x", "e1.center", "1", "2"))
    before = resolve(d)
    replace_outline(d, before, "o", parse_outline("10 0\n-10 0\n0 -5", d.parts["o"].outline))
    after = resolve(d)
    assert after.errors == {}
    for pid, name in (("s", "centroid"), ("o", "x")):
        assert after.parts[pid].points[name] == pytest.approx(before.parts[pid].points[name])


@pytest.mark.parametrize("d1", ["0", "t", "1"])
def test_offset_beyond_the_centre_of_a_fillet(d1):
    d = doc(part("a", "ext_l", at(ref="heel"), h=40, b=30, tw=3, tf=3, r1=3),
            part("s", "rect", on_edge("a", "fillet", "bottom.mid", d1, 5), b=4, h=2), t=0)
    before = resolve(d)
    d.parts["s"].placement = move_by(d, before, "s", 0, 0)
    assert d.parts["s"].placement.d1 == d1
    assert resolve(d).parts["s"].points["corner_tr"] == pytest.approx(before.parts["s"].points["corner_tr"])
    d.parts["s"].placement = rebase(d, before, "s", ref="centroid")
    assert d.parts["s"].placement.d1 == d1
    assert resolve(d).parts["s"].points["corner_tr"] == pytest.approx(before.parts["s"].points["corner_tr"])


def test_custom_point_cannot_hide_a_built_in_one():
    d = doc(part("a", "rect", points=[CustomPoint("centroid", "centroid", "7", "0")], b=60, h=4))
    assert "a" in resolve(d).errors
    d = doc(part("a", "rect", points=[CustomPoint("x"), CustomPoint("x", dy="1")], b=60, h=4))
    assert "a" in resolve(d).errors


@pytest.mark.parametrize("p", [
    part("a", "rect", b=20, h=1e-10), part("a", "tube", d=20, t="10^-16"), part("a", "circle", d="10^200"),
    part("a", "rect", at("10^200", 0), b=20, h=1), part("a", "rect", at(0, 0, "10^300"), b=20, h=1),
    part("a", "ext_l", b=20, h="10^9", tw=1, tf=1, r1="10^8")])
def test_extreme_numbers_give_a_message(p):
    r = resolve(doc(p))
    assert r.errors["a"] and section_properties(r) is None


def test_worker_does_not_block_and_survives_a_crash():
    worker = TorsionWorker()
    try:
        body = [box(0, 0, 60, 4).buffer(5, quad_segs=2000)]
        t = time.perf_counter()
        worker.submit("a", body, body)
        assert time.perf_counter() - t < 0.4
        worker.process.kill()
        worker.process.join()
        worker.submit("b", body, body)
        end = time.monotonic() + 40
        while not (done := worker.poll()) and time.monotonic() < end:
            time.sleep(0.02)
        assert done and done[0] == "b"
    finally:
        worker.close()


def test_other_units_are_refused():
    with pytest.raises(SectError):
        loads('{"format":"sect","version":1,"units":"in","model":{}}')


@pytest.mark.parametrize("z", [1e6, 9e6])
def test_position_does_not_spoil_the_moments(z):
    p = section_properties(resolve(doc(part("a", "rect", at(0, z), b=60, h=0.2))))
    assert p.Iy == pytest.approx(0.04, rel=1e-6) and p.Wy_top == pytest.approx(0.4, rel=1e-3)
    q = section_properties(resolve(outline(f"0 {z:.0f}\n60 {z:.0f}\n60 {z + 0.2:.1f}\n0 {z + 0.2:.1f}")))
    assert q.Iy == pytest.approx(0.04, rel=1e-5)


def test_two_hundred_connected_parts_drag_smoothly():
    d = doc(part("skin", "rect", b=8000, h=2),
            *(part(f"p{i}", "ext_l", on_edge("skin", "top", "flange_out.mid", 40 * i - 3980),
                   h=20, b=20, tw=2, tf=2, r1=2) for i in range(199)))
    section_properties(resolve(d), perimeter=False)
    d.parts["p7"].placement.d1 = "-3699"
    t = time.perf_counter()
    q = section_properties(resolve(d), perimeter=False)
    assert time.perf_counter() - t < 0.25 and q.perimeter is None
    assert section_properties(resolve(d)).perimeter > 16000


def test_union_does_not_bridge_a_point_contact():
    d = doc(part("a", "circle", at(-10, 0), d=20), part("b", "circle", at(10, 0, 0.3), d=20))
    d.operations["o"] = Operation("o", "o", "union", "a", ["b"])
    assert len(resolve(d).assembly.joined) == 2


def test_long_drag_around_a_circle_keeps_its_side():
    d = doc(part("a", "circle", d=20), part("s", "rect", on_edge("a", "rim", "bottom.mid", 0, -15), b=4, h=2))
    before = resolve(d)
    name = d.parts["s"].placement
    d.parts["s"].placement = move_by(d, before, "s", 0.1, 0.1)
    assert float(d.parts["s"].placement.d1) == pytest.approx(0, abs=1) and name.d2 == "-15"
