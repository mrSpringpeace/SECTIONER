import math
import time

import pytest
from builders import at, doc, on_edge, part

from sectioner.calc.area import moments_about, section_properties
from sectioner.model.document import Operation
from sectioner.model.resolve import resolve


def props(*parts):
    return section_properties(resolve(doc(*parts)))


def test_rectangle():
    p = props(part("a", "rect", at(100, -50), b=60, h=4))
    assert (p.A, p.cy, p.cz) == pytest.approx((240, 100, -50))
    assert (p.Iy, p.Iz) == pytest.approx((320, 72000)) and p.Iyz == pytest.approx(0, abs=1e-6)
    assert (p.Wy_top, p.Wy_bot, p.Wz_left, p.Wz_right) == pytest.approx((160, 160, 2400, 2400))
    assert (p.Wpl_y, p.Wpl_z) == pytest.approx((240, 3600))
    assert (p.Sy_max, p.Sz_max) == pytest.approx((120, 1800))
    assert (p.z_top, p.z_bot, p.y_left, p.y_right) == pytest.approx((2, -2, -30, 30))
    assert p.perimeter == pytest.approx(128) and p.Ip == pytest.approx(72320)
    assert (p.iy, p.iz) == pytest.approx((math.sqrt(320 / 240), math.sqrt(300)))
    assert (p.I1, p.I2, abs(p.alpha)) == pytest.approx((72000, 320, 90))


def test_rotated_rectangle_signs():
    p = props(part("a", "rect", at(5, 5, 30), b=60, h=4))
    assert (p.Iy, p.Iz, p.Iyz) == pytest.approx((18240, 54080, 31038.3505), rel=1e-8)
    assert (p.I1, p.I2, p.alpha) == pytest.approx((72000, 320, -60))
    assert (p.W1_pos, p.W1_neg, p.W2_pos, p.W2_neg) == pytest.approx((2400, 2400, 160, 160))
    assert moments_about(p, p.cy, p.cz, 30)[:2] == pytest.approx((320, 72000))
    assert moments_about(p, p.cy, p.cz, 30)[2] == pytest.approx(0, abs=1e-6)
    assert props(part("a", "rect", at(0, 0, -30), b=60, h=4)).alpha == pytest.approx(60)


def test_moments_about_a_tilted_axis():
    p = props(part("a", "rect", b=60, h=4))
    assert moments_about(p, 0, 0, 30)[0] == pytest.approx(18240)
    assert moments_about(p, 0, 10, 0)[0] == pytest.approx(320 + 240 * 100)


def test_circle():
    p = props(part("a", "circle", at(3, 4), d=20))
    assert p.z_top == pytest.approx(10, abs=1e-12) and p.y_left == pytest.approx(-10, abs=1e-12)
    assert p.Wpl_y == pytest.approx(20**3 / 6, rel=1e-4)
    assert p.Sy_max == pytest.approx(20**3 / 12, rel=1e-4)
    assert p.alpha is None


def test_mirrored_angle_flips_the_product_of_inertia():
    dims = dict(h=40, b=25, tw=3, tf=3, r1=3)
    p, q = props(part("a", "ext_l", **dims)), props(part("a", "ext_l", at(mirror=True), **dims))
    assert q.Iyz == pytest.approx(-p.Iyz) and q.alpha == pytest.approx(-p.alpha) and p.Iyz < 0
    assert (q.y_left, q.y_right) == pytest.approx((-p.y_right, -p.y_left))
    assert q.A == pytest.approx(p.A)


def test_two_plates_by_parallel_axes():
    p = props(part("a", "rect", b=60, h=2), part("b", "rect", on_edge("a", "top", "bottom.mid"), b=60, h=2))
    assert (p.A, p.Iy) == pytest.approx((240, 320)) and p.perimeter == pytest.approx(128, rel=1e-4)


def test_separated_plates_plastic_modulus():
    p = props(part("a", "rect", at(0, 50), b=10, h=2), part("b", "rect", at(0, -50), b=10, h=2))
    assert p.Wpl_y == pytest.approx(2 * 20 * 50)
    assert p.perimeter == pytest.approx(48)


def test_overlap_and_duplicates_count_once():
    one = props(part("a", "ext_l", h=40, b=25, tw=3, tf=3, r1=3))
    two = props(*(part(n, "ext_l", h=40, b=25, tw=3, tf=3, r1=3) for n in "ab"))
    assert (two.A, two.Iy, two.Iyz) == pytest.approx((one.A, one.Iy, one.Iyz), rel=1e-5)


def test_hole_moves_extreme_fibres_only_when_it_should():
    d = doc(part("p", "rect", b=20, h=10), part("cut", "rect", at(0, 5), b=40, h=4))
    d.operations["o"] = Operation("o", "o", "difference", "p", ["cut"])
    p = section_properties(resolve(d))
    assert (p.A, p.z_top - p.z_bot) == pytest.approx((160, 8))


def test_empty_section_has_no_properties():
    assert section_properties(resolve(doc())) is None


def test_broken_section_has_no_properties():
    assert section_properties(resolve(doc(part("a", "rect", b=1, h=1), part("b", "rect", b="x", h=1)))) is None


def test_two_hundred_parts_are_fast():
    d = doc(*(part(f"p{i}", "ext_l", at(40 * (i % 20), 40 * (i // 20), i), h=20, b=20, tw=2, tf=2, r1=2)
              for i in range(200)))
    section_properties(resolve(d))
    d.parts["p0"].placement.d1 = "1"
    t = time.perf_counter()
    section_properties(resolve(d))
    assert time.perf_counter() - t < 0.2


def test_symmetric_section_has_exact_zeros():
    """Zaokrouhlení po odečtení velkých čísel se nesmí tvářit jako výsledek."""
    p = props(part("a", "rect", at(0.1, 0), b=333.3, h=7.7), part("b", "rect", at(0.1, 77.7), b=0.9, h=147.7),
              part("c", "rect", at(0.1, -77.7), b=0.9, h=147.7))
    assert p.Iyz == 0 and p.cz == 0 and p.cy == pytest.approx(0.1)
    assert moments_about(p, p.cy, 0.0)[2] == 0
