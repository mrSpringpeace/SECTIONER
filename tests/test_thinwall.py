import math

import pytest
from builders import at, doc, line_part, on_edge, part

from sectioner.calc.thinwall import solve_thin, thin_body
from sectioner.calc.torsion import Solid, by_area, compute_torsion, torsion_solids
from sectioner.model.document import Operation
from sectioner.model.resolve import resolve
from sectioner.model.shapes import SHAPES, build_shape


def solid(*parts, joined=True):
    r = resolve(doc(*parts))
    assert r.errors == {}, r.errors
    found = torsion_solids(r)[0 if joined else 1]
    assert len(found) == 1
    return found[0]


def thin(*parts):
    s = solid(*parts)
    body = thin_body(s.parts, s.polygon)
    assert body is not None
    return solve_thin(body), s


def test_every_midline_has_the_area_of_its_shape():
    known = set()
    for kind, shape in SHAPES.items():
        dims = {d.key: d.default for d in shape.dims if d.default is not None}
        if kind == "ellipse":
            dims["t"] = 2
        if kind.startswith("ext_"):              # bez koutů a zaoblení, se kterými střednice nepočítá
            dims |= {d.key: 0 for d in shape.dims if d.key.startswith("r")}
        built = build_shape(kind, dims)
        if built.walls:
            known.add(kind)
            assert sum(s.length * t for s, t in built.walls) == pytest.approx(built.moments.A, rel=1e-9), kind
            for (a, _), (b, _) in zip(built.walls, built.walls[1:], strict=False):
                assert built.joints or a.q == pytest.approx(b.p)
    assert known == set(SHAPES) - {"circle"}
    uneven = build_shape("angle", dict(h=40, b=30, t=2, tf=5))
    assert sum(s.length * t for s, t in uneven.walls) == pytest.approx(uneven.moments.A)


def test_half_circle_skin():
    r, _ = thin(line_part("a", "-600 0\narc 600 0 r 600", 1.2))
    assert r.J == pytest.approx(math.pi * 600 * 1.2**3 / 3, rel=1e-5)
    assert r.cz + r.z_sc == pytest.approx(-4 * 600 / math.pi, rel=1e-5)
    # Iω půlkruhu ke středu smyku
    assert r.Iw == pytest.approx(1.2 * 600**5 * (math.pi**3 / 12 - 8 / math.pi), rel=1e-4)


def test_tube_and_ellipse_ring_follow_bredt():
    r, _ = thin(part("a", "tube", d=402, t=2))
    assert r.J == pytest.approx(2 * math.pi * 200**3 * 2 + 2 * math.pi * 200 * 8 / 3, rel=1e-4)
    assert (r.y_sc, r.z_sc) == pytest.approx((0, 0), abs=1e-6)
    assert r.Asy == pytest.approx(math.pi * 200 * 2, rel=1e-4) and r.Iw < 1e-6 * 200**6
    ring, _ = thin(part("a", "ellipse", b=602, h=302, t=2))
    length = build_shape("ellipse", dict(b=602, h=302, t=2)).walls[0][0].length
    assert ring.J == pytest.approx(4 * (math.pi * 300 * 150) ** 2 * 2 / length, rel=1e-3)


def test_two_plates_in_contact_act_as_one():
    r, _ = thin(part("a", "rect", b=200, h=2), part("b", "rect", on_edge("a", "top", "bottom.mid"), b=200, h=1.2))
    assert r.J == pytest.approx(200 * 3.2**3 / 3, rel=1e-3)
    shorter, _ = thin(part("a", "rect", b=200, h=2),
                      part("b", "rect", on_edge("a", "top", "bottom.mid", 30), b=80, h=1.2))
    assert shorter.J == pytest.approx((80 * 3.2**3 + 120 * 2**3) / 3, rel=1e-3)


def test_channel_shear_centre():
    r, _ = thin(line_part("a", "50 0\n0 0\n0 100\n50 100", 1))
    e = 3 * 50**2 / (100 + 6 * 50)
    assert r.cy + r.y_sc == pytest.approx(-e, rel=1e-4) and r.cz + r.z_sc == pytest.approx(50)
    assert r.Iw == pytest.approx(50**3 * 100**2 / 12 * (3 * 50 + 2 * 100) / (6 * 50 + 100), rel=2e-3)


@pytest.mark.parametrize("parts", [
    (line_part("a", "0 0\n60 0\n60 40\n0 40\n0 0", 1.5),),
    (line_part("a", "0 0\n60 0\n60 40\n0 40\n0 0", 1.5), part("w", "rect", at(25, 20), b=1.5, h=38.5)),
    (line_part("a", "0 0\n60 0\n60 40\n0 40\n0 0", 1.5),
     part("w", "bent_z", at(25, 20), b_top=20, b_bot=20, h=38.5, t=1, r=2)),
    (line_part("a", "-80 0\narc 80 0 r 80", 1.2), part("w", "rect", at(0, -40), b=138.4, h=1.2)),
    (line_part("a", "0 0\n90 0", 1),
     part("w", "bent_hat", on_edge("a", "e1_l", "lip_out_l.a", 18), b_top=25, b_lip=14, h=20, t=1, r=2)),
    (part("a", "bent_u", h=60, b_top=30, b_bot=45, t=1, r=2),),
], ids=["box", "two cells", "z web", "half circle floor", "hat on plate", "channel"])
def test_midline_agrees_with_finite_elements(parts):
    r, s = thin(*parts)
    b, (cy, cz) = by_area(s.polygon)
    size = max(s.polygon.bounds[2] - s.polygon.bounds[0], s.polygon.bounds[3] - s.polygon.bounds[1])
    assert r.J == pytest.approx(b.J, rel=0.04)
    assert (r.cy + r.y_sc, r.cz + r.z_sc) == pytest.approx((cy + b.y_sc, cz + b.z_sc), abs=0.01 * size)
    assert (r.Asy, r.Asz) == pytest.approx((b.Asy, b.Asz), rel=0.05)
    assert r.Iw == pytest.approx(b.Iw, rel=0.05, abs=1e-5 * size**6)


def test_slender_section_takes_the_midline_and_a_stout_one_does_not():
    slender = compute_torsion(*torsion_solids(resolve(doc(line_part("a", "-200 0\narc 200 0 r 200", 1.2)))))
    assert slender.midline and slender.reasons == {}
    assert not compute_torsion(*torsion_solids(resolve(doc(part("a", "bent_l", h=30, b=20, t=2, r=3))))).midline


def test_unknown_midline_or_removed_material_goesby_area():
    skin = line_part("a", "-200 0\narc 200 0 r 200", 1.2)
    d = doc(skin, part("t", "circle", at(0, -200), d=6))
    assert solid(*d.parts.values()).parts is None
    d = doc(skin, part("h", "circle", at(0, -200), d=5))
    d.operations["o"] = Operation("o", "o", "difference", "a", ["h"])
    assert torsion_solids(resolve(d))[0][0].parts is None


def test_union_keeps_the_midline_but_bodies_without_contact_do_not_join():
    d = doc(part("a", "rect", b=300, h=2), part("b", "rect", on_edge("a", "top", "bottom.mid"), b=2, h=60))
    d.operations["o"] = Operation("o", "o", "union", "a", ["b"])
    r = compute_torsion(*torsion_solids(resolve(d)))
    assert r.midline and r.IT_joined == pytest.approx((300 + 61) * 8 / 3, rel=0.01)
    apart = compute_torsion(*torsion_solids(resolve(doc(part("a", "rect", b=400, h=2),
                                                        part("b", "rect", at(0, 50), b=400, h=2)))))
    assert apart.IT_joined == pytest.approx(2 * 400 * 8 / 3, rel=5e-3) and apart.y_sc is None


def test_midline_steps_in_when_the_mesh_fails(monkeypatch):
    import sectioner.calc.torsion as torsion

    def broken(_polygon):
        raise torsion.TorsionError("síť")
    monkeypatch.setattr(torsion, "by_area", broken)
    s = solid(part("a", "bent_l", h=60, b=40, t=2, r=3))
    assert compute_torsion([s], [s]).midline
    assert compute_torsion([Solid(s.polygon)], [Solid(s.polygon)]).IT_joined is None
