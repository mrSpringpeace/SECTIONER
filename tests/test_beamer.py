"""Přenos do BEAMERu. Porovnání se skutečným programem běží jen s proměnnou BEAMER_PATH."""
import json
import math
import os
import sys
from pathlib import Path

import pytest
from builders import at, doc, line_part, on_edge, outline_part, part

from sectioner.calc.area import section_properties
from sectioner.io.beamer import beamer_section, save_beamer
from sectioner.io.sect import load_sect, save_sect
from sectioner.model.document import Operation
from sectioner.model.resolve import resolve


def plates(joint=0.0):
    return doc(part("a", "rect", b=60, h=2),
               part("b", "rect", on_edge("a", "top", "bottom.mid", 0, joint), b=60, h=2))


def test_bodies_joined_or_separate():
    r = resolve(plates())
    assert len(beamer_section(r)["bodies"]) == 1
    assert len(beamer_section(r, joined=False)["bodies"]) == 2


def test_overlapping_parts_are_always_one_body():
    assert len(beamer_section(resolve(plates(-1)), joined=False)["bodies"]) == 1


def test_holes_and_small_circles():
    d = doc(part("p", "rect", b=20, h=10), part("h", "circle", d=2))
    d.operations["o"] = Operation("o", "o", "difference", "p", ["h"])
    body, = beamer_section(resolve(d))["bodies"]
    assert len(body["points"]) == 4 and len(body["holes"]) == 1
    ring = [(q["y"], q["z"]) for q in body["holes"][0]]
    a = abs(sum(p[0] * q[1] - q[0] * p[1] for p, q in zip(ring, ring[1:] + ring[:1], strict=True))) / 2
    assert a == pytest.approx(math.pi, rel=5e-4) and len(ring) < 400


CASES = {
    "úhelník": doc(part("a", "ext_l", at(5, 9, 25, mirror=True), h=40, b=25, tw=3, tf=2, r1=3)),
    "malý kruh": doc(part("a", "circle", d=2)),
    "plechy": plates(),
    "podélník": load_sect(Path(__file__).parent.parent / "examples" / "stringer.sect"),
    "vana": load_sect(Path(__file__).parent.parent / "examples" / "fuselage_tub.sect"),
    "spline": doc(outline_part("a", "0 0\n40 0\narc 0 20 bez 45 25 10 5\n"),
                  line_part("b", "0 40\narc 60 40 bez 20 60 40 60", 2)),
}


@pytest.mark.skipif("BEAMER_PATH" not in os.environ, reason="BEAMER_PATH není nastavená")
@pytest.mark.parametrize("name", CASES)
@pytest.mark.parametrize("ext", ["sect", "json"])
def test_beamer_reads_the_same_section(tmp_path, monkeypatch, name, ext):
    monkeypatch.setattr(sys, "dont_write_bytecode", True)
    monkeypatch.syspath_prepend(os.environ["BEAMER_PATH"])
    from beamer.library import import_profile
    from beamer.section import build_section
    d, path = CASES[name], tmp_path / f"x.{ext}"
    r, d.name = resolve(d), name
    (save_sect if ext == "sect" else lambda p, _d, _r: save_beamer(p, name, _r))(path, d, r)
    got_name, sdef = import_profile(str(path))
    c, p = build_section(sdef, fem=False), section_properties(r)
    assert got_name == name and json.loads(path.read_text(encoding="utf-8"))["section"]
    scale = p.Iy + p.Iz
    assert c.A == pytest.approx(p.A, rel=1e-3)
    assert (c.Iy, c.Iz, c.Iyz) == pytest.approx((p.Iy, p.Iz, p.Iyz), rel=1e-3, abs=1e-6 * scale)
    if p.alpha is not None:
        assert math.remainder(c.alpha - p.alpha, 180) == pytest.approx(0, abs=0.05)
