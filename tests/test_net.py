"""Síť stěn: součet stěn jako v řešiči, skutečné plochy a krut přímo ze sítě."""
import math

import pytest
from builders import at, doc, line_part, net_part, on_edge, part

from sectioner.calc.area import section_properties
from sectioner.calc.torsion import compute_torsion, torsion_solids
from sectioner.model.document import Operation
from sectioner.model.edit import part_to_outline
from sectioner.model.resolve import resolve


def solved(*parts, ops=(), **params):
    d = doc(*parts, **params)
    d.operations = {o.id: o for o in ops}
    r = resolve(d)
    assert r.errors == {}, r.errors
    return r


def by_hand(nodes, walls):
    """Součet obdélníků délka × tloušťka."""
    A = Sy = Sz = Iy = Iz = Iyz = 0.0
    for a, b, t, *off in walls:
        (y1, z1), (y2, z2) = nodes[a], nodes[b]
        L = math.hypot(y2 - y1, z2 - z1)
        c, s = (y2 - y1) / L, (z2 - z1) / L
        d = off[0] if off else 0.0
        y, z, area = (y1 + y2) / 2 - s * d, (z1 + z2) / 2 + c * d, L * t
        long, thick = area * L * L / 12, area * t * t / 12
        A, Sy, Sz = A + area, Sy + area * z, Sz + area * y
        Iy += area * z * z + long * s * s + thick * c * c
        Iz += area * y * y + long * c * c + thick * s * s
        Iyz += area * y * z + (long - thick) * s * c
    cy, cz = Sz / A, Sy / A
    return A, cy, cz, Iy - A * cz * cz, Iz - A * cy * cy, Iyz - A * cy * cz


TEE = {"n1": (-30, 0), "n2": (0, 0), "n3": (30, 0), "n4": (0, 40), "n5": (12, 40)}
TEE_WALLS = [("n1", "n2", 2), ("n2", "n3", 3), ("n2", "n4", 1.5), ("n4", "n5", 1.5, 0.75)]


def test_net_is_the_sum_of_its_walls():
    for tf in ({}, {"d1": "7", "d2": "-3"}):
        p = section_properties(solved(net_part("a", TEE, TEE_WALLS, **tf)))
        A, cy, cz, Iy, Iz, Iyz = by_hand(TEE, TEE_WALLS)
        shift = (7, -3) if tf else (0, 0)
        assert (p.A, p.cy, p.cz) == pytest.approx((A, cy + shift[0], cz + shift[1]))
        assert (p.Iy, p.Iz, p.Iyz) == pytest.approx((Iy, Iz, Iyz))
    turned = section_properties(solved(net_part("a", TEE, TEE_WALLS, angle="90")))
    assert (turned.Iy, turned.Iz, turned.Iyz) == pytest.approx((Iz, Iy, -Iyz))


def test_merged_net_is_the_real_shape():
    nodes = {"n1": (0, 0), "n2": (50, 0), "n3": (50, 30), "n4": (0, 30)}
    ring = [("n1", "n2", 2), ("n2", "n3", 2), ("n3", "n4", 2), ("n4", "n1", 2)]
    r = solved(net_part("a", nodes, ring, merged=True))
    assert section_properties(r).A == pytest.approx(52 * 32 - 48 * 28)
    assert len(r.parts["a"].region.holes) == 1
    tee = [("n1", "n2", 2), ("n2", "n3", 2), ("n2", "n4", 2)]
    summed, real = (section_properties(solved(net_part("a", {**TEE, "n5": (0, 5)}, tee, merged=m)))
                    for m in (False, True))
    assert summed.A == pytest.approx(200) and real.A == pytest.approx(198)     # půl tloušťky pásnice navíc
    assert summed.z_top == pytest.approx(real.z_top + real.cz - summed.cz)


def test_uneven_corner_and_facets_have_no_gap():
    corner = {"n1": (0, 0), "n2": (40, 0), "n3": (40, 25)}
    r = solved(net_part("a", corner, [("n1", "n2", 4), ("n2", "n3", 1)], merged=True))
    assert section_properties(r).A == pytest.approx(40.5 * 4 + 23)
    arc = {f"n{i}": (100 * math.cos(i / 20), 100 * math.sin(i / 20)) for i in range(20)}
    walls = [(f"n{i}", f"n{i + 1}", 1.2) for i in range(19)]
    real = section_properties(solved(net_part("a", arc, walls, merged=True)))
    assert real.A == pytest.approx(by_hand(arc, walls)[0], rel=1e-5)
    assert len(solved(net_part("a", arc, walls)).parts["a"].region.holes) == 0


def test_faulty_nets_say_why():
    def error(*args, **kw):
        return resolve(doc(net_part("a", *args, **kw))).errors["a"]
    assert "nesouvisejí" in error({"n1": (0, 0), "n2": (9, 0), "n3": (0, 5), "n4": (9, 5)},
                                  [("n1", "n2", 1), ("n3", "n4", 1)])
    assert "nulovou délku" in error({"n1": (0, 0), "n2": (0, 0)}, [("n1", "n2", 1)])
    assert "větší než nula" in error(TEE, [("n1", "n2", 0)])
    assert "chybí" in error(TEE, [("n1", "n9", 1)])
    assert "žádné stěny" in error(TEE, [])
    apart = [("n1", "n2", 1, 10), ("n2", "n4", 1)]
    assert "nedoléhají" in error(TEE, apart, merged=True)
    assert section_properties(solved(net_part("a", TEE, apart))).A == pytest.approx(70)


def test_thickness_is_an_expression():
    r = solved(net_part("a", TEE, [("n1", "n2", "t1"), ("n2", "n3", "t1", "t1/2")]), t1=2)
    assert section_properties(r).A == pytest.approx(120)
    assert section_properties(solved(net_part("a", TEE, [("n1", "n2", "t1")]), t1=3)).A == pytest.approx(90)


def torsion(*parts, **kw):
    r = solved(*parts, **kw)
    t = compute_torsion(*torsion_solids(r))
    assert t.reasons == {}, t.reasons
    return t


def same(a, b, rel=1e-4):
    for key in ("IT_joined", "Iw", "y_sc", "z_sc", "Asy", "Asz"):
        assert getattr(a, key) == pytest.approx(getattr(b, key), rel=rel, abs=1e-3), key


def test_torsion_of_a_net_matches_the_same_line():
    u = net_part("a", {"n1": (40, 0), "n2": (0, 0), "n3": (0, 80), "n4": (30, 80)},
                 [("n1", "n2", 1), ("n2", "n3", 1), ("n3", "n4", 1)])
    line = line_part("a", "40 0\n0 0\n0 80\n30 80", 1)
    a, b = torsion(u), torsion(line)
    assert a.midline and b.midline
    same(a, b)


def test_two_cells_share_their_wall():
    """Dvě stejné komory: společnou stěnou při krutu nic neteče, platí Bredt pro obvod."""
    nodes = {"n1": (0, 0), "n2": (100, 0), "n3": (200, 0), "n4": (200, 100), "n5": (100, 100), "n6": (0, 100)}
    rim = [("n1", "n2", 1), ("n2", "n3", 1), ("n3", "n4", 1), ("n4", "n5", 1), ("n5", "n6", 1), ("n6", "n1", 1)]
    t = torsion(net_part("a", nodes, [*rim, ("n2", "n5", 1)]))
    assert t.IT_joined == pytest.approx(4 * 20000**2 / 600 + 700 / 3, rel=1e-6)
    assert (t.y_sc, t.z_sc) == pytest.approx((100, 50), abs=1e-6)


def test_offset_walls_hold_together():
    """Pásnice celá posunutá o půl tloušťky dá skoro totéž co neposunutá, jen o kousek jinde."""
    nodes = {"n1": (-50, 0), "n2": (0, 0), "n3": (50, 0), "n4": (0, 100), "n5": (50, 100), "n6": (-50, 100)}
    walls = [("n1", "n2", 1), ("n2", "n3", 1), ("n2", "n4", 1), ("n4", "n5", 1), ("n6", "n4", 1)]
    moved = [(a, b, t, 0.5 if a != "n2" or b == "n3" else 0) for a, b, t in walls]
    a, b = torsion(net_part("a", nodes, walls)), torsion(net_part("a", nodes, moved))
    same(a, b, rel=0.02)


def test_stringer_on_a_net_skin_joins_it():
    skin = net_part("a", {"n1": (-100, 0), "n2": (0, 0), "n3": (100, 0)}, [("n1", "n2", 1), ("n2", "n3", 1)])
    l_shape = part("b", "angle", on_edge("a", "w1_l", "flange_out.mid", 0, 0), h=30, b=30, t=1)
    t = torsion(skin, l_shape)
    whole = torsion(line_part("a", "-100 0\n100 0", 1), part(
        "b", "angle", on_edge("a", "e1_l", "flange_out.mid", -50, 0), h=30, b=30, t=1))
    assert t.midline
    same(t, whole, rel=1e-3)


def test_overlap_with_another_part_is_counted_twice_and_said():
    r = solved(net_part("a", TEE, [("n1", "n2", 2)]), part("b", "rect", at(-15, 0), b=4, h=4))
    assert section_properties(r).A == pytest.approx(60 + 16)
    assert [c.kind for c in r.assembly.warnings] == ["overlap"]
    merged = solved(net_part("a", TEE, [("n1", "n2", 2)], merged=True), part("b", "rect", at(-15, 0), b=4, h=4))
    assert section_properties(merged).A == pytest.approx(60 + 8)


def test_operation_works_with_real_areas():
    cross = {"n1": (-20, 0), "n2": (0, 0), "n3": (20, 0), "n4": (0, 20), "n5": (0, -20)}
    walls = [(a, "n2", 2) for a in ("n1", "n3", "n4", "n5")]
    cut = Operation("o", "o", "difference", "a", ["b"])
    r = solved(net_part("a", cross, walls), part("b", "rect", at(15, 0), b=4, h=9), ops=[cut])
    assert section_properties(r).A == pytest.approx(160 - 4 - 8)


def test_net_converts_to_an_outline_in_place():
    d = doc(net_part("a", TEE, TEE_WALLS[:3], merged=True),
            part("b", "rect", on_edge("a", "w1_r", "top.mid", 0, 0), b=6, h=3))
    r = resolve(d)
    before = section_properties(r)
    part_to_outline(d, r, "a")
    after = resolve(d)
    assert after.errors == {} and d.parts["a"].net is None
    p = section_properties(after)
    assert (p.A, p.cy, p.Iy) == pytest.approx((before.A, before.cy, before.Iy), rel=1e-5)
    assert after.parts["b"].points["centroid"] == pytest.approx(r.parts["b"].points["centroid"], abs=1e-5)
