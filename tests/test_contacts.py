import math

import pytest
from builders import at, doc, on_edge, part

from sectioner.model.resolve import resolve


def two_plates(gap=0.0, angle=0.0):
    c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    z = 3 + gap
    return doc(part("a", "rect", at(0, 0, angle), b=60, h=2),
               part("b", "rect", at(-s * z, c * z, angle), b=60, h=4))


def outcome(d):
    r = resolve(d)
    assert r.errors == {}
    return [(c.kind, c.size) for c in r.assembly.contacts], r.assembly.joined


@pytest.mark.parametrize("gap", [0.0, 0.0005, 0.0049, -0.004])
@pytest.mark.parametrize("angle", [0, 17, 45, 90, 123.4])
def test_touching_plates_are_one_body(angle, gap):
    contacts, joined = outcome(two_plates(gap, angle))
    assert [k for k, _ in contacts] == ["touch"]
    assert contacts[0][1] == pytest.approx(60, rel=0.01)
    assert len(joined) == 1 and joined[0].area == pytest.approx(360, abs=0.4)
    assert not joined[0].interiors


def test_small_gap_is_reported_and_not_joined():
    contacts, joined = outcome(two_plates(0.05, 17))
    assert contacts == [("gap", pytest.approx(0.05))] and len(joined) == 2


def test_gap_just_over_the_joining_limit():
    contacts, joined = outcome(two_plates(0.0055))
    assert contacts[0][0] == "gap" and len(joined) == 2


def test_distant_parts_are_not_reported():
    assert outcome(two_plates(0.2))[0] == []


def test_overlap_counts_once():
    contacts, joined = outcome(two_plates(-0.05, 17))
    assert contacts == [("overlap", pytest.approx(3.0, rel=1e-3))]
    assert len(joined) == 1 and joined[0].area == pytest.approx(357, abs=0.01)
    assert len(resolve(two_plates(-0.05)).assembly.separate) == 1


def test_corner_touch_stays_two_bodies():
    d = doc(part("a", "rect", b=10, h=2), part("b", "rect", at(10, 2), b=10, h=2))
    contacts, joined = outcome(d)
    assert len(joined) == 2 and [k for k, _ in contacts] == ["point"]


@pytest.mark.parametrize("d", [80.0, 200.0])
def test_strap_on_a_curved_face(d):
    # trubka navlečená na kruhu: společná kružnice rozdělená pokaždé jinak
    contacts, joined = outcome(doc(part("a", "circle", d=d), part("b", "tube", at(angle=0.37), d=d + 4, t=2)))
    assert [k for k, _ in contacts] == ["touch"]
    assert len(joined) == 1 and joined[0].area == pytest.approx(math.pi * (d / 2 + 2)**2, rel=1e-4)
    assert not joined[0].interiors


def test_tangent_circles_touch_in_a_point():
    contacts, joined = outcome(doc(part("a", "circle", at(angle=0.2), d=200),
                              part("b", "circle", at(200, 0, 0.7), d=200)))
    assert [k for k, _ in contacts] == ["point"] and len(joined) == 2


def test_accepted_pairs_are_silent():
    d = two_plates(0.05)
    assert len(resolve(d).assembly.warnings) == 1
    d.accepted.append(("b", "a"))
    assert resolve(d).assembly.warnings == []
    assert resolve(two_plates()).assembly.warnings == []


def test_bent_angle_sits_on_a_strap():
    d = doc(part("s", "rect", at(3, 4, 31), b=40, h=2),
            part("l", "bent_l", on_edge("s", "top", "flange_out.mid"), h=20, b=20, t=1.5, r=3))
    contacts, joined = outcome(d)
    assert contacts[0] == ("touch", pytest.approx(20 - 4.5, rel=0.03)) and len(joined) == 1
