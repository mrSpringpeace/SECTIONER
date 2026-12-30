"""Přijímací zkouška verze 0.2: vana trupu s potahem, podlahou a řadami výztuh."""
import math
from pathlib import Path

import pytest

from sectioner.calc.area import section_properties
from sectioner.calc.torsion import _by_area, compute_torsion, torsion_solids
from sectioner.io.sect import load_sect
from sectioner.model.resolve import resolve

EXAMPLE = Path(__file__).parent.parent / "examples" / "fuselage_tub.sect"


def tub(*without, **parameters):
    d = load_sect(EXAMPLE)
    for pid in without:
        del d.parts[pid]
    d.parameters.update(parameters)
    r = resolve(d)
    assert r.errors == {}
    return r


def test_example_is_complete():
    r = tub()
    assert len(r.bodies) == 18 and r.assembly.warnings == [] and r.assembly.unsupported == []
    t = compute_torsion(*torsion_solids(r))
    assert t.midline and t.reasons == {}


def half_ellipse(a, b, n=20000):
    pts = [(a * math.cos(math.pi * i / n), b * math.sin(math.pi * i / n)) for i in range(n + 1)]
    return sum(math.dist(p, q) for p, q in zip(pts, pts[1:], strict=False))


def test_skin_and_floor_against_bredt():
    """Komora mezi potahem a podlahou, po střednicích: 4 A² / ∮ ds/t. Od z = 20 bok zdvojuje příruba podlahy."""
    a, b, level = 599.4, 449.4, 49.25
    area = math.pi / 2 * a * b + 2 * a * level
    flow = (half_ellipse(a, b) + 2 * 20) / 1.2 + 2 * (level - 20) / 2.7 + 2 * a / 1.5
    t = compute_torsion(*torsion_solids(tub("p3", "p4", "p5", "p6")))
    assert t.IT_joined == pytest.approx(4 * area**2 / flow, rel=0.005)
    assert t.y_sc == pytest.approx(0, abs=0.01)


def test_symmetric_tub_agrees_with_finite_elements():
    solids = torsion_solids(tub("p4"))
    t = compute_torsion(*solids)
    fine, (cy, cz) = _by_area(solids[0][0].polygon)
    assert t.midline and t.y_sc == pytest.approx(0, abs=0.01)
    assert t.IT_joined == pytest.approx(fine.J, rel=0.01)
    assert t.z_sc == pytest.approx(cz + fine.z_sc, abs=1) and abs(cy + fine.y_sc) < 1
    assert t.Iw == pytest.approx(fine.Iw, rel=0.03)
    assert (t.Asy, t.Asz) == pytest.approx((fine.Asy, fine.Asz), rel=0.02)


def test_one_parameter_changes_the_whole_tub():
    one, two = tub(), tub(w="700")
    assert two.parts["p1"].polygon.bounds[2] == pytest.approx(700)
    assert len(two.bodies) == 18
    for r in (one, two):
        hats = [b.points["base"] for i, b in r.bodies.items() if i.startswith("p3")]
        assert [y for y, _ in hats] == pytest.approx([-y for y, _ in hats[::-1]])
    assert section_properties(two).Iz > section_properties(one).Iz
