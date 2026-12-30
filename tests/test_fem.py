"""Řez modelem z Nastranu a Abaqusu proti ručnímu součtu prvků."""
import math
from pathlib import Path

import numpy as np
import pytest
from femfiles import Barrel, i_rectangles, sum_of

from sectioner.calc.area import section_properties
from sectioner.calc.torsion import compute_torsion, torsion_solids
from sectioner.io.cad import make_plane
from sectioner.io.femfile import FemError, read_fem
from sectioner.io.sections import NASTRAN
from sectioner.model.document import Document
from sectioner.model.femcut import CutPlane, cut, to_parts
from sectioner.model.resolve import resolve


def plane(axis="X", offset=0.0):
    normal = tuple(float(a == axis) for a in "XYZ") if isinstance(axis, str) else axis
    p = make_plane(normal, offset)
    return CutPlane(np.array(p.normal), offset, np.array(p.across), np.array(p.up))


def load(tmp_path, text, name="model.bdf"):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return read_fem(path)


def section(model, at, axis="X"):
    found = cut(model, plane(axis, at))
    doc = Document()
    to_parts(doc, found, found.used)
    resolved = resolve(doc)
    assert resolved.errors == {}, resolved.errors
    return found, doc, resolved


def check(p, expected, rel=1e-6):
    A, cy, cz, Iy, Iz, Iyz = expected
    assert p.A == pytest.approx(A, rel=rel)
    assert (p.cy, p.cz) == pytest.approx((cy, cz), abs=1e-3)
    assert (p.Iy, p.Iz) == pytest.approx((Iy, Iz), rel=rel)
    assert p.Iyz == pytest.approx(Iyz, abs=rel * Iy)


@pytest.mark.parametrize("kind", ["nastran", "abaqus"])
@pytest.mark.parametrize("at", [330.0, 500.0])
def test_fuselage_equals_the_sum_of_its_elements(tmp_path, kind, at):
    """Hlavní zkouška verze 0.4, mezi uzly i přesně v rovině přepážky."""
    b = Barrel()
    model = load(tmp_path, getattr(b, kind)(), "a.bdf" if kind == "nastran" else "a.inp")
    found, doc, r = section(model, at)
    beams = [x for y in (-300, 300) for x in i_rectangles(y, -200, b.BEAM)]
    check(section_properties(r), sum_of(b.strips(), beams), rel=1e-5)
    assert found.on_nodes == (at == 500.0) and found.tilt < 1e-3 and found.missed == []
    assert [p.kind for p in doc.parts.values()] == ["net", "ext_i", "ext_i"]
    assert {float(v) for v in doc.parameters.values()} == {b.SKIN, b.WEB}
    names = {p.name.rsplit(" ", 1)[0].upper() for p in doc.parts.values()}
    assert "SKIN" in names


def test_closed_skin_twists_like_a_tube(tmp_path):
    b = Barrel()
    b.quads = [q for q in b.quads if q[0] == 101]
    b.bars = []
    _, _, r = section(load(tmp_path, b.nastran()), 330.0)
    t = compute_torsion(*torsion_solids(r))
    n, half = b.N, math.pi / b.N
    area, rim = n * b.R**2 * math.sin(half) * math.cos(half), 2 * n * b.R * math.sin(half)
    assert t.IT_joined == pytest.approx(4 * area**2 * b.SKIN / rim + rim * b.SKIN**3 / 3, rel=1e-5)
    assert (t.y_sc, t.z_sc) == pytest.approx((0, 0), abs=0.01)


def test_changing_the_parameter_changes_the_skin(tmp_path):
    b = Barrel()
    _, doc, _ = section(load(tmp_path, b.nastran()), 330.0)
    doc.parameters["t101"] = "2"
    b.SKIN = 2.0
    beams = [x for y in (-300, 300) for x in i_rectangles(y, -200, b.BEAM)]
    check(section_properties(resolve(doc)), sum_of(b.strips(), beams), rel=1e-5)


# ── pruty ───────────────────────────────────────────────────────────────────

# rohy obrysů podle obrázků PBARL: první souřadnice je z prvku, druhá y prvku, počátek kdekoli
D = (30.0, 40.0, 3.0, 2.0)
CORNERS = {
    "BAR": ((30, 40), [[(0, 0), (30, 0), (30, 40), (0, 40)]]),
    "BOX": (D, [[(0, 0), (30, 0), (30, 40), (0, 40)], [(2, 3), (28, 3), (28, 37), (2, 37)]]),
    "BOX1": ((30, 40, 5, 4, 3, 2), [[(0, 0), (30, 0), (30, 40), (0, 40)], [(2, 4), (27, 4), (27, 35), (2, 35)]]),
    "I": ((50, 40, 30, 3, 5, 4), [[(-20, 0), (20, 0), (20, 5), (1.5, 5), (1.5, 46), (15, 46), (15, 50),
                                   (-15, 50), (-15, 46), (-1.5, 46), (-1.5, 5), (-20, 5)]]),
    "I1": ((26, 4, 30, 40), [[(-15, 0), (15, 0), (15, 5), (2, 5), (2, 35), (15, 35), (15, 40), (-15, 40),
                              (-15, 35), (-2, 35), (-2, 5), (-15, 5)]]),
    "CHAN": (D, [[(0, 0), (30, 0), (30, 2), (3, 2), (3, 38), (30, 38), (30, 40), (0, 40)]]),
    "CHAN1": ((25, 5, 30, 40), [[(0, 0), (30, 0), (30, 5), (5, 5), (5, 35), (30, 35), (30, 40), (0, 40)]]),
    "CHAN2": ((3, 4, 30, 50), [[(0, 0), (50, 0), (50, 30), (47, 30), (47, 4), (3, 4), (3, 30), (0, 30)]]),
    "T": ((40, 30, 4, 3), [[(-20, 30), (-20, 26), (-1.5, 26), (-1.5, 0), (1.5, 0), (1.5, 26), (20, 26),
                            (20, 30)]]),
    "T1": ((40, 30, 4, 3), [[(0, -20), (4, -20), (4, 20), (0, 20), (0, 1.5), (-30, 1.5), (-30, -1.5), (0, -1.5)]]),
    "T2": ((40, 30, 4, 3), [[(-20, 0), (20, 0), (20, 4), (1.5, 4), (1.5, 30), (-1.5, 30), (-1.5, 4), (-20, 4)]]),
    "CROSS": ((20, 4, 40, 6), [[(-2, -20), (2, -20), (2, -3), (12, -3), (12, 3), (2, 3), (2, 20), (-2, 20),
                                (-2, 3), (-12, 3), (-12, -3), (-2, -3)]]),
    "H": ((30, 8, 40, 5), [[(-19, -20), (-15, -20), (-15, -2.5), (15, -2.5), (15, -20), (19, -20), (19, 20),
                            (15, 20), (15, 2.5), (-15, 2.5), (-15, 20), (-19, 20)]]),
    "Z": ((15, 3, 30, 36), [[(0, 0), (18, 0), (18, 3), (3, 3), (3, 36), (-15, 36), (-15, 33), (0, 33)]]),
    "L": ((30, 40, 3, 2), [[(0, 0), (30, 0), (30, 3), (2, 3), (2, 40), (0, 40)]]),
    "HAT": ((25, 2, 30, 12), [[(-27, 0), (-13, 0), (-13, 23), (13, 23), (13, 0), (27, 0), (27, 2), (15, 2),
                               (15, 25), (-15, 25), (-15, 2), (-27, 2)]]),
    "HAT1": ((60, 25, 30, 2, 3), [[(-30, 0), (30, 0), (30, 5), (15, 5), (15, 25), (-15, 25), (-15, 5), (-30, 5)],
                                  [(-13, 3), (13, 3), (13, 23), (-13, 23)]]),
    "HEXA": ((10, 50, 40), [[(-15, -20), (15, -20), (25, 0), (15, 20), (-15, 20), (-25, 0)]]),
}


def one_beam(kind, dims, card="CBAR", extra="", v="0.,1.,0."):
    prop = "PBARL" if card == "CBAR" else "PBEAML"
    values = [f"{x}" for x in map(float, dims)]
    rows = [",".join(["", *values[i:i + 8]]) for i in range(0, len(values), 8)]
    return "\n".join([f"{prop},1,1,,{kind}", *rows, "GRID,1,,0.,100.,200.", "GRID,2,,10.,100.,200.",
                      f"{card},1,1,1,2,{v}{extra}"]) + "\n"


@pytest.mark.parametrize("kind", CORNERS)
def test_every_bar_section_stands_as_in_the_manual(tmp_path, kind):
    """Prut podél X s osou y prvku podél Y řezu: osa z prvku míří podél Z."""
    from shapely.geometry import Polygon
    dims, loops = CORNERS[kind]
    _, _, r = section(load(tmp_path, one_beam(kind, dims)), 5.0)
    shape = Polygon(loops[0], loops[1:])
    c = shape.centroid
    want = Polygon([(100 + v - c.y, 200 + h - c.x) for h, v in loops[0]],
                   [[(100 + v - c.y, 200 + h - c.x) for h, v in hole] for hole in loops[1:]])
    got = next(iter(r.parts.values())).polygon
    assert got.symmetric_difference(want).area < 1e-3 * want.area
    assert set(NASTRAN) == {*CORNERS, "ROD", "TUBE", "TUBE2"}


def test_round_bars_and_rods(tmp_path):
    for kind, dims, A in (("ROD", (10,), 100), ("TUBE", (10, 8), 36), ("TUBE2", (10, 2), 36)):
        _, _, r = section(load(tmp_path, one_beam(kind, dims)), 5.0)
        assert section_properties(r).A == pytest.approx(A * math.pi)
    rod = "PTUBE,1,1,20.,2.\nGRID,1,,0.,0.,0.\nGRID,2,,10.,0.,0.\nCTUBE,1,1,1,2\n"
    assert section_properties(section(load(tmp_path, rod), 5.0)[2]).A == pytest.approx(36 * math.pi)


def test_beam_hangs_on_its_shear_center(tmp_path):
    """CBEAM: osa prvku je střed smyku, u otevřeného U tedy mimo průřez."""
    _, _, r = section(load(tmp_path, one_beam("CHAN", (30, 40, 1, 1), "CBEAM")), 5.0)
    t = compute_torsion(*torsion_solids(r))
    assert (t.y_sc, t.z_sc) == pytest.approx((100, 200), abs=0.05)
    p = section_properties(r)
    assert p.cy == pytest.approx(100) and p.cz > 215


def test_offsets_taper_and_local_axes(tmp_path):
    text = one_beam("BAR", (4, 8), extra=",\n,,,1.,2.,3.,1.,2.,3.")
    p = section_properties(section(load(tmp_path, text), 5.0)[2])
    assert (p.cy, p.cz) == pytest.approx((102, 203)) and p.Iz == pytest.approx(4 * 512 / 12)
    # posuvové osy uzlu 1 jsou otočené o 90° kolem X, takže y prvku míří podél Z
    turned = one_beam("BAR", (4, 8)).replace("GRID,1,,0.,100.,200.", "GRID,1,,0.,100.,200.,7") \
        + "CORD2R,7,,0.,0.,0.,0.,-1.,0.\n,1.,0.,0.\n"
    p = section_properties(section(load(tmp_path, turned), 5.0)[2])
    assert p.Iy == pytest.approx(4 * 512 / 12)
    taper = "PBEAML,1,1,,BAR\n,4.,8.,,YES,1.,8.,16.\nGRID,1,,0.,0.,0.\nGRID,2,,10.,0.,0.\nCBEAM,1,1,1,2,0.,1.,0.\n"
    found, _, r = section(load(tmp_path, taper), 2.5)
    assert section_properties(r).A == pytest.approx(5 * 10)
    assert "mění" in found.model.properties[0].note


def test_undescribed_elements_are_listed(tmp_path):
    b = Barrel()
    text = b.nastran().replace("ENDDATA", "\n".join([
        "PBAR,201,1,350.", "CBAR,60001,201,1000,2000,0.,0.,1.", "PROD,202,1,120.", "CROD,60002,202,1040,2040",
        "CSHEAR,60003,203,1000,2000,2010,1010", "PSHELL,204,,2.,1", "CQUAD4,60004,204,1000,2000,2010,1010",
        "CQUAD4,60005,999,1000,2000,2010,1010", "ENDDATA"]))
    found, _, r = section(load(tmp_path, text), 100.0)
    said = {m.label: (m.count, m.reason) for m in found.missed}
    assert said["PBAR 201"][0] == 1 and "350" in said["PBAR 201"][1]
    assert "120" in said["PROD 202"][1] and said["CSHEAR"][0] == 1
    assert "MID1" in said["PSHELL 204"][1] and "chybí" in said["vlastnost 999"][1]
    beams = [x for y in (-300, 300) for x in i_rectangles(y, -200, b.BEAM)]
    check(section_properties(r), sum_of(b.strips(), beams), rel=1e-5)


# ── skořepiny ───────────────────────────────────────────────────────────────

FLAT = "GRID,1,,0.,0.,0.\nGRID,2,,10.,0.,0.\nGRID,3,,10.,50.,0.\nGRID,4,,0.,50.,0.\n"


def flat(tmp_path, cards, at=5.0):
    found, doc, r = section(load(tmp_path, FLAT + cards), at)
    return found, doc, section_properties(r)


def test_offset_and_corner_thickness(tmp_path):
    found, doc, p = flat(tmp_path, "PSHELL,1,1,2.\nCQUAD4,1,1,1,2,3,4,,1.\n")
    assert (p.A, p.cz) == pytest.approx((100, 1)) and next(iter(doc.parts.values())).net.walls[0].off == "t1/2"
    _, _, p = flat(tmp_path, "PSHELL,1,1,2.\nCQUAD4,1,1,4,3,2,1,,1.\n")        # opačná normála
    assert p.cz == pytest.approx(-1)
    found, doc, p = flat(tmp_path, "PSHELL,1,1,2.\nCQUAD4,1,1,1,2,3,4\n,,,3.,3.,5.,5.\n")
    assert p.A == pytest.approx(200) and doc.parameters == {}
    _, _, p = flat(tmp_path, "PSHELL,1,1,2.\nCQUAD4,1,1,1,2,3,4\n,,1,.5,.5,1.5,1.5\n")
    assert p.A == pytest.approx(100)
    assert flat(tmp_path, "PSHELL,1,1\nCTRIA3,1,1,1,2,3\n")[0].missed[0].reason == "prvky nemají tloušťku"


def test_laminate_is_the_sum_of_plies(tmp_path):
    found, _, p = flat(tmp_path, "PCOMP,1,,,,,,,SYM\n,1,.25,0.,,1,.25,45.\n,2,1.5\nCQUAD4,1,1,1,2,3,4\n")
    assert (p.A, p.cz) == pytest.approx((200, 0), abs=1e-9)
    assert "6" in found.model.properties[0].note and "různé" in found.model.properties[0].note
    _, _, p = flat(tmp_path, "PCOMP,1,0.\n,1,.5,0.,,1,.5,90.\nCQUAD4,1,1,1,2,3,4\n")
    assert (p.A, p.cz) == pytest.approx((50, 0.5))                              # Z0 = 0: uzly na spodním líci
    _, _, p = flat(tmp_path, "PCOMPG,1\n,11,1,.5,0.\n,12,1,.75,90.\nCQUAD4,1,1,1,2,3,4\n")
    assert p.A == pytest.approx(62.5)


def test_quadratic_elements_follow_their_midsides(tmp_path):
    """Osmiuzlový prvek na válci: délka řezu je dvě úsečky přes uzel uprostřed hrany."""
    r, a = 100.0, math.pi / 6
    y, z = (lambda t: r * math.sin(t)), (lambda t: r * math.cos(t))
    corners = [(0, 0), (10, 0), (10, a), (0, a), (5, 0), (10, a / 2), (5, a), (0, a / 2)]
    grids = "".join(f"GRID,{i},,{x},{y(t):.6f},{z(t):.6f}\n" for i, (x, t) in enumerate(corners, 1))
    _, _, sec = section(load(tmp_path, grids + "PSHELL,1,1,1.\nCQUAD8,1,1,1,2,3,4,5,6\n,7,8\n"), 3.0)
    assert section_properties(sec).A == pytest.approx(4 * r * math.sin(a / 4), rel=1e-6)
    tria = "PSHELL,1,1,1.\nCTRIA6,1,1,1,2,3,5,6,9\n" + f"GRID,9,,5.,{y(a / 2):.6f},{z(a / 2):.6f}\n"
    _, _, sec = section(load(tmp_path, grids + tria), 7.5)
    assert section_properties(sec).A == pytest.approx(75 / 100 * r * a, rel=0.02)


def test_cylindrical_grids_and_nested_frames(tmp_path):
    text = ("CORD2R,1,,0.,0.,0.,1.,0.,0.\n,0.,1.,0.\nCORD2C,2,1,0.,0.,5.,0.,0.,9.\n,1.,0.,5.\nPSHELL,1,1,1.\n"
            "GRID,1,2,100.,0.,0.\nGRID,2,2,100.,0.,10.\nGRID,3,2,100.,90.,10.\nGRID,4,2,100.,90.,0.\n"
            "CQUAD4,1,1,1,2,3,4\n")
    model = load(tmp_path, text)
    assert np.abs(model.points[:, 0]) == pytest.approx([5, 15, 15, 5])
    assert np.hypot(model.points[:, 1], model.points[:, 2]) == pytest.approx([100] * 4)
    assert model.points[2, 2] == pytest.approx(100)


def test_tilted_cut_says_so(tmp_path):
    model = load(tmp_path, FLAT + "PSHELL,1,1,2.\nCQUAD4,1,1,1,2,3,4\n")
    n = np.array([math.cos(math.radians(20)), 0.0, math.sin(math.radians(20))])
    assert cut(model, plane(tuple(n), 5.0)).tilt == pytest.approx(20)
    n = np.array([math.cos(math.radians(70)), 0.0, math.sin(math.radians(70))])
    found = cut(model, plane(tuple(n), 2.0))
    assert found.walls == [] and "rovnoběžné" in found.missed[0].reason


# ── zápis souboru ───────────────────────────────────────────────────────────

def test_number_formats(tmp_path):
    text = ("GRID    1               0.0     0.0     0.0     \nGRID    2               1.+1    0.0     0.0\n"
            "GRID,3,,1.0D+1,5.E1\nGRID*                  4                             0.0             50.0*\n"
            "*                    0.0\nPSHELL  1       1       20.-1\nCQUAD4\t1\t1\t1\t2\t3\t4\n")
    _, _, r = section(load(tmp_path, text), 5.0)
    assert section_properties(r).A == pytest.approx(100)


def test_include_files(tmp_path):
    (tmp_path / "in").mkdir()
    (tmp_path / "in" / "grids.dat").write_text(FLAT, encoding="utf-8")
    text = "BEGIN BULK\nINCLUDE 'in\\\ngrids.dat'\nPSHELL,1,1,2.\nCQUAD4,1,1,1,2,3,4\nENDDATA\n"
    assert section_properties(section(load(tmp_path, text), 5.0)[2]).A == pytest.approx(100)
    with pytest.raises(FemError, match="jinde"):
        load(tmp_path, "BEGIN BULK\nINCLUDE 'jinde.dat'\n")
    (tmp_path / "loop.bdf").write_text("INCLUDE 'loop.bdf'\n", encoding="utf-8")
    with pytest.raises(FemError, match="kruhu"):
        read_fem(tmp_path / "loop.bdf")


@pytest.mark.parametrize("text, why", [
    ("", "nejsou data"), ("GRID,1,,0.,0.,0.\n", "žádné skořepiny"), ("GRID,1,,x,0.,0.\n", "„x“"),
    (FLAT + "PSHELL,1,1,1.\nCQUAD4,1,1,1,2,3,9\n", "Uzel 9"), (FLAT + "CQUAD4,1,1,1,2,3\n", "rohové"),
    ("GRID,1,5,0.,0.,0.\n", "systém 5"), (FLAT + "=,*1,=\n", "opakování"),
    ("CORD2R,1,2,0.,0.,0.,0.,0.,1.\n,1.\nCORD2R,2,1,0.,0.,0.,0.,0.,1.\n,1.\nGRID,1,1,0.\n", "kruhu")])
def test_broken_files_say_why(tmp_path, text, why):
    with pytest.raises(FemError, match=why):
        load(tmp_path, text)


def test_binary_file_is_refused(tmp_path):
    (tmp_path / "a.bdf").write_bytes(b"\0\1\2" * 100)
    with pytest.raises(FemError, match="textový"):
        read_fem(tmp_path / "a.bdf")


# ── Abaqus ──────────────────────────────────────────────────────────────────

INP = """*Heading
*Part, name="My part"
*Node
 1, 0., 0., 0.
 2, 10., 0., 0.
 3, 10., 50., 0.
 4, 0., 50., 0.
*Element, type=S4R
 1, 1, 2, 3, 4
*Elset, elset=All, generate
 1, 1, 1
*Elset, elset=Again
 All
*Shell Section, elset=Again, material=AL{options}
{data}
*End Part
*Assembly, name=A
*Instance, name=I-1, part="My part"
*End Instance
*Instance, name=I-2, part="My part"
 0., 0., 30.
 0., 0., 30., 1., 0., 30., 90.
*End Instance
*End Assembly
"""


def test_instances_move_and_turn(tmp_path):
    found, doc, r = section(load(tmp_path, INP.format(options="", data="2., 5"), "a.inp"), 5.0)
    p = section_properties(r)
    assert p.A == pytest.approx(200) and len(doc.parts) == 2
    # první leží v rovině z = 0, druhá stojí od z = 30 nahoru
    assert (p.cy, p.cz) == pytest.approx((12.5, 27.5))
    assert list(doc.parameters) == ["t_AGAIN"]


def test_abaqus_offset_and_composite(tmp_path):
    def height(options, data):
        found, _, r = section(load(tmp_path, INP.format(options=options, data=data), "a.inp"), 5.0)
        part = next(p for p in r.parts.values() if abs(p.moments.centroid[1]) < 5)
        return part.moments.centroid[1], part.moments.A
    assert height(", offset=SPOS", "2., 5") == pytest.approx((-1, 100))
    assert height(", offset=-0.5", "2., 5") == pytest.approx((1, 100))
    assert height(", composite", "0.5, 3, A, 0.\n1.5, 3, B, 90.") == pytest.approx((0, 100), abs=1e-9)


BEAM = """*NODE
1, 0., 0., 0.
2, 10., 0., 0.
9, 0., 0., 100.
*ELEMENT, TYPE=B31, ELSET=E
1, 1, 2{extra}
*BEAM SECTION, SECTION={kind}, ELSET=E, MATERIAL=M
{dims}
{axis}
"""


def beam(tmp_path, kind, dims, axis="0., 1., 0.", extra=""):
    model = load(tmp_path, BEAM.format(kind=kind, dims=dims, axis=axis, extra=extra), "a.inp")
    return section(model, 5.0)


def test_abaqus_sections_stand_as_in_the_manual(tmp_path):
    """Osa 1 podél Y, tečna podél X, osa 2 = t × n1 tedy podél Z."""
    from shapely.geometry import Polygon

    def same(kind, dims, *loops):
        got = next(iter(beam(tmp_path, kind, dims)[2].parts.values())).polygon
        want = Polygon(loops[0], loops[1:])
        assert got.symmetric_difference(want).area < 1e-3 * want.area, kind
    same("RECT", "30, 40", [(-15, -20), (15, -20), (15, 20), (-15, 20)])
    same("BOX", "30, 40, 2, 3, 4, 5", [(-15, -20), (15, -20), (15, 20), (-15, 20)],
         [(-11, -15), (13, -15), (13, 17), (-11, 17)])
    same("L", "30, 40, 3, 2", [(-1, -1.5), (29, -1.5), (29, 1.5), (1, 1.5), (1, 38.5), (-1, 38.5)])
    same("I", "10, 50, 40, 30, 5, 4, 3", [(-20, -10), (20, -10), (20, -5), (1.5, -5), (1.5, 36), (15, 36),
                                          (15, 40), (-15, 40), (-15, 36), (-1.5, 36), (-1.5, -5), (-20, -5)])
    same("I", "0, 30, 0, 40, 0, 4, 3", [(-1.5, 0), (1.5, 0), (1.5, 26), (20, 26), (20, 30), (-20, 30), (-20, 26),
                                        (-1.5, 26)])
    same("TRAPEZOID", "40, 30, 20, 10", [(-20, -10), (20, -10), (10, 20), (-10, 20)])
    same("ARBITRARY", "2, 0, 0, 30, 0, 2\n30, 20, 4",
         [(0, -1), (32, -1), (32, 20), (28, 20), (28, 1), (0, 1)])


def test_abaqus_orientation_node_and_default(tmp_path):
    p = section_properties(beam(tmp_path, "RECT", "30, 40", extra=", 9")[2])       # osa 1 míří k uzlu 9, tedy Z
    assert p.z_top == pytest.approx(15) and p.y_right == pytest.approx(20)
    p = section_properties(beam(tmp_path, "RECT", "30, 40", axis="")[2])           # výchozí (0, 0, −1)
    assert p.z_top == pytest.approx(15)
    _, _, r = beam(tmp_path, "L", "30, 40, 3, 2", axis="")
    y0, z0, y1, z1 = next(iter(r.parts.values())).polygon.bounds
    assert (y0, z0, y1, z1) == pytest.approx((-1.5, -29, 38.5, 1), abs=1e-6)       # n1 = −Z, n2 = X × −Z = Y


def test_abaqus_refusals(tmp_path):
    with pytest.raises(FemError, match="NGEN"):
        load(tmp_path, "*NODE\n1,0,0,0\n*NGEN\n1,2,1\n", "a.inp")
    found = cut(load(tmp_path, BEAM.format(kind="GENERAL", dims="350., 1., 0., 1., 1.", axis="", extra="")
                     + "*ELEMENT, TYPE=C3D4\n5, 1, 2, 9, 1\n", "a.inp"), plane("X", 5.0))
    assert {m.label for m in found.missed} == {"E (BEAM SECTION GENERAL)", "C3D4"} and not found.bars
    bare = BEAM.format(kind="RECT", dims="1, 1", axis="", extra="").replace("ELSET=E, MAT", "ELSET=X, MAT")
    assert "přiřazený" in cut(load(tmp_path, bare, "a.inp"), plane("X", 5.0)).missed[0].reason


def test_metres_become_millimetres(tmp_path):
    text = one_beam("CHAN", (0.03, 0.04, 0.002, 0.003)) + (
        "GRID,3,,0.,.05,0.\nGRID,4,,10.,.05,0.\nGRID,5,,10.,0.,0.\nGRID,6,,0.,0.,0.\nPSHELL,2,1,.0012\n"
        "CQUAD4,9,2,6,5,4,3,,.0006\n")
    model = load(tmp_path, text).scaled(1000)
    _, doc, r = section(model, 5000.0)
    assert section_properties(r).A == pytest.approx(50 * 1.2 + 30 * 40 - 28 * 34, rel=1e-6)
    assert doc.parameters == {"t2": "1.2"}


def test_example_model_is_complete():
    path = Path(__file__).parent.parent / "examples" / "fuselage_section.bdf"
    found, doc, _ = section(read_fem(path), 300.0)
    assert found.missed == [] and set(doc.parameters) == {"t101", "t102"}
    assert [p.name for p in doc.parts.values()][0].startswith("Potah")
