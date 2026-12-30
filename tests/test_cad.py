import math
import random
import sys
from pathlib import Path

import numpy as np
import pytest
from builders import doc
from cadfiles import circle, ellipse, line, polyline, spline, write

from sectioner.geometry.curves import Arc, Bezier, Ellipse, Line, Transform
from sectioner.geometry.link import link
from sectioner.io.cad import CadError, flatten, make_plane, read_cad
from sectioner.io.sect import dumps, loads
from sectioner.model.importing import Found, problem, recognise, to_part
from sectioner.model.nodes import add_rule, evaluator, find_rules, move_node, settle_outlines
from sectioner.model.resolve import resolve
from sectioner.model.sketch import Sketch

BOTH = pytest.mark.parametrize("suffix", [".stp", ".igs"])
SQUARE = [(500, 0, 0), (500, 60, 0), (500, 60, 40), (500, 0, 40)]


def shapes(cad, plane=None, gap=0.0):
    return recognise(*cad.sections(plane or cad.planes[0]), gap)


def imported(found, t="2", tf=None):
    d = doc()
    for f in found:
        p = to_part(d, f, t, tf)
        assert problem(p, {}) is None
        d.parts[p.id] = p
    r = resolve(d)
    assert r.errors == {}
    return d, r


@BOTH
def test_outline_with_a_hole(tmp_path, suffix):
    file = write(tmp_path / f"žluťoučký řez{suffix}",
                 [*polyline(SQUARE), circle((500, 30, 20), (-1, 0, 0), (0, 0, 1), 8)])
    cad = read_cad(file)
    plane, = cad.planes
    assert (plane.normal, plane.offset, plane.across, plane.up) == (
        (1, 0, 0), pytest.approx(500), (0, 1, 0), (0, 0, 1))
    found, = shapes(cad)
    assert found.closed and len(found.paths) == 2
    d, r = imported([found])
    a = r.parts["p1"]
    assert a.moments.A == pytest.approx(2400 - math.pi * 64, rel=1e-9)
    assert a.moments.centroid == pytest.approx((30, 20))
    corners = {(n.y, n.z) for n in d.parts["p1"].outline.loops[0]}
    assert corners == {("0", "0"), ("60", "0"), ("60", "40"), ("0", "40")}


@BOTH
def test_every_kind_of_curve_lands_where_it_was(tmp_path, suffix):
    poles = [(7, 0, 0), (7, 10, 20), (7, 30, -10), (7, 45, 15), (7, 60, 0), (7, 70, 9)]
    items = [circle((7, 5, 6), (1, 0, 0), (0, 1, 0), 10, 0.3, 2.0),
             circle((7, 5, 6), (-1, 0, 0), (0, 1, 1), 11, 0.3, 4),
             ellipse((7, -50, 3), (1, 0, 0), (0, 1, 2), 30, 12, 0.5, 2.5),
             ellipse((7, -50, 3), (-1, 0, 0), (0, 1, 2), 32, 14, 0.5, 5),
             spline(poles, [0, 1, 2, 3], [4, 1, 1, 4]),
             line((7, 1, 90), (7, 50, 99))]
    cad = read_cad(write(tmp_path / f"a{suffix}", items))
    plane, = cad.planes
    kinds = []
    for c in cad.curves:
        rows = flatten(c, plane)
        kinds.append(type(rows[0]))
        true = np.array([plane.flat(c.motion(t)[0]) for t in np.linspace(c.first, c.last, 200)])
        dense = np.concatenate([np.array(s.flatten(1e-5)) for s in rows])
        assert dense[0] == pytest.approx(true[0], abs=1e-6) and dense[-1] == pytest.approx(true[-1], abs=1e-6)
        a, b = dense[:-1], dense[1:]
        way = np.where(((b - a) ** 2).sum(1) > 0, ((b - a) ** 2).sum(1), 1)
        u = np.clip(((true[:, None] - a) * (b - a)).sum(2) / way, 0, 1)
        gap = np.linalg.norm(true[:, None] - (a + u[..., None] * (b - a)), axis=2).min(1)
        assert gap.max() < 1.1e-3
    assert sorted(k.__name__ for k in kinds) == ["Arc", "Arc", "Bezier", "Ellipse", "Ellipse", "Line"]


@BOTH
def test_inches(tmp_path, suffix):
    file = write(tmp_path / f"a{suffix}", polyline(SQUARE), "INCH" if suffix == ".stp" else "IN")
    assert (b"INCH" if suffix == ".stp" else b"4HINCH") in file.read_bytes().upper()
    _, r = imported(shapes(read_cad(file)))
    assert r.parts["p1"].moments.A == pytest.approx(2400)


def test_open_line_and_gap(tmp_path):
    rest = [(500, 0, 0.02), (500, 0, 40), (500, 60, 40), (500, 60, 0), (500, 0, 0)]
    cad = read_cad(write(tmp_path / "a.stp", polyline(rest, closed=False)))
    found, = shapes(cad)
    assert not found.closed and found.open_gap.size == pytest.approx(0.02)
    assert found.open_gap.p[1] + found.open_gap.q[1] == pytest.approx(0.02)
    found, = shapes(cad, gap=0.05)
    assert found.closed and found.joined[0].size == pytest.approx(0.02)
    cad = read_cad(write(tmp_path / "b.stp", polyline(SQUARE, closed=False)))
    found, = shapes(cad)
    assert not found.closed and found.open_gap is None
    _, r = imported([found])
    assert r.parts["p1"].moments.A == pytest.approx(160 * 2)


def test_rounded_midline_with_cad_noise(tmp_path):
    """Navázání z CADu není tečné na poslední číslici, čára s tloušťkou se přesto sestaví."""
    s = 0.0000004
    items = [line((0, 0, 50), (0, s, 5)), circle((0, 5, 5 + s), (1, 0, 0), (0, 1, 0), 5, math.pi, 1.5 * math.pi),
             line((0, 5, -s), (0, 40, s)), circle((0, 40, 5), (1, 0, 0), (0, 1, 0), 5, 1.5 * math.pi, 2 * math.pi),
             line((0, 45 + s, 5), (0, 45, 50))]
    found, = shapes(read_cad(write(tmp_path / "a.stp", items)))
    for tf in (None, Transform(math.pi / 2), Transform(0, mirror=True), Transform(0.3, 5, 5)):
        _, r = imported([found], "2", tf)
        assert r.parts["p1"].moments.A == pytest.approx(2 * (45 + 45 + 35 + 5 * math.pi), rel=1e-5)


def test_solid_offers_its_faces(tmp_path):
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
    hole = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(-1, 30, 20), gp_Dir(1, 0, 0)), 8, 200).Shape()
    solid = BRepAlgoAPI_Cut(BRepPrimAPI_MakeBox(gp_Pnt(0, 0, 0), 100, 60, 40).Shape(), hole).Shape()
    next_one = BRepPrimAPI_MakeBox(gp_Pnt(0, 60, 0), 100, 5, 40).Shape()       # dotýká se celou stěnou
    cad = read_cad(write(tmp_path / "a.stp", [solid, next_one]))
    ends = [p for p in cad.planes if p.normal == (1, 0, 0)]
    assert sorted(round(p.offset) for p in ends) == [0, 100] and cad.planes[0].normal == (1, 0, 0)
    found = shapes(cad, ends[0])
    assert sorted(len(f.paths) for f in found) == [1, 2]
    _, r = imported(found)
    assert sum(p.moments.A for p in r.parts.values()) == pytest.approx(65 * 40 - math.pi * 64, rel=1e-6)


def test_wire_drawn_over_a_face_is_not_a_second_part(tmp_path):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon
    from OCP.gp import gp_Pnt
    rings = [BRepBuilderAPI_MakePolygon(*(gp_Pnt(*p) for p in SQUARE), True).Wire() for _ in range(2)]
    face = BRepBuilderAPI_MakeFace(rings[0]).Face()
    cad = read_cad(write(tmp_path / "a.stp", [face, rings[1], *polyline(SQUARE)]))
    assert len(shapes(cad)) == 1


def test_noise_in_tangent_joints():
    """Oblouky a úsečky z CADu na sebe navazují jen přibližně; čára s tloušťkou to musí snést."""
    rnd = random.Random(1)
    for noise in (1e-8, 1e-6, 1e-5, 1e-4, 5e-4):
        for t, r in ((1, 2), (1.6, 5), (3, 20)):
            def n(scale=noise):
                return rnd.uniform(-scale, scale)
            row = [Line((n(), 50), (n(), r + n())), Arc((r + n(), r), r + n(), math.pi, math.pi / 2),
                   Line((r + n(), n()), (40, n())), Arc((40, r + n()), r + n(), -math.pi / 2, math.pi / 4)]
            strand, = link(row)
            for side in ("mid", "left", "right"):
                p = to_part(doc(), Found((strand.path,)), str(t))
                p.side = side
                assert problem(p, {}) is None, (noise, t, r, side)


def test_several_planes_and_curves_outside(tmp_path):
    other = [(900, y, z) for _, y, z in SQUARE[:3]]
    cad = read_cad(write(tmp_path / "a.stp", [*polyline(SQUARE), *polyline(other), line((0, 0, 0), (9, 5, 3))]))
    assert [round(p.offset) for p in cad.planes[:2]] == [500, 900]
    assert cad.inside(cad.planes[0]).sum() == 4 and cad.inside(cad.planes[1]).sum() == 3


@pytest.mark.parametrize("normal, across, up", [
    ((0, -2, 0), (1, 0, 0), (0, 0, 1)), ((0, 0, 1), (1, 0, 0), (0, 1, 0)), ((-1, 0, 0), (0, 1, 0), (0, 0, 1)),
    ((1, 0, 1), (0, 1, 0), (-math.sqrt(0.5), 0, math.sqrt(0.5)))])
def test_axes_of_the_plane(normal, across, up):
    plane = make_plane(normal, 3.0)
    assert plane.across == pytest.approx(across) and plane.up == pytest.approx(up)
    assert np.dot(plane.normal, normal) * plane.offset > 0 or normal[1] or normal[0] < 0


def test_circle_and_line_stored_as_splines(tmp_path):
    straight = spline([(0, 0, 0), (0, 10, 0), (0, 20, 0), (0, 40, 0)], [0, 1], [4, 4])
    cad = read_cad(write(tmp_path / "a.stp", [straight, line((0, 40, 0), (0, 40, 9))]))
    assert [type(s) for c in cad.curves for s in flatten(c, cad.planes[0])] == [Line, Line]
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
    from OCP.GC import GC_MakeCircle
    from OCP.GeomConvert import GeomConvert
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt
    ring = GeomConvert.CurveToBSplineCurve_s(GC_MakeCircle(gp_Ax2(gp_Pnt(0, 3, 4), gp_Dir(1, 0, 0)), 25).Value())
    cad = read_cad(write(tmp_path / "b.stp", [BRepBuilderAPI_MakeEdge(ring).Edge()]))
    arc, = flatten(cad.curves[0], cad.planes[0])
    assert isinstance(arc, Arc) and (arc.radius, abs(arc.sweep)) == pytest.approx((25, 2 * math.pi))
    assert arc.center == pytest.approx((3, 4))


def test_spline_section_area(tmp_path):
    """Profil se splinem má plochu jako tentýž obrys spočítaný jemným dělením."""
    poles = [(0, 100, 0), (0, 80, 9), (0, 40, 14), (0, 10, 11), (0, 0, 6), (0, 0, 0)]
    curve = spline(poles, [0, 0.4, 0.7, 1], [4, 1, 1, 4])
    cad = read_cad(write(tmp_path / "a.igs", [curve, line(poles[-1], poles[0])]))
    found, = shapes(cad)
    assert any(isinstance(s, Bezier) for s in found.paths[0].segments)
    curve = next(c for c in cad.curves if c.kind != "line")
    spots = np.linspace(curve.first, curve.last, 20001)
    y, z = np.array([cad.planes[0].flat(curve.motion(t)[0]) for t in spots]).T
    exact = abs(np.sum(y[:-1] * z[1:] - y[1:] * z[:-1])) / 2
    _, r = imported([found])
    assert r.parts["p1"].moments.A == pytest.approx(exact, rel=2e-5)


def test_ellipse_arcs_survive_rounding(tmp_path):
    items = [ellipse((0, 1 / 3, 2 / 7), (1, 0, 0), (0, 1, 0.3), 30, 12, 0, math.pi),
             ellipse((0, 1 / 3, 2 / 7), (1, 0, 0), (0, 1, 0.3), 30, 12, math.pi, 2 * math.pi)]
    found, = shapes(read_cad(write(tmp_path / "a.stp", items)))
    assert isinstance(found.paths[0].segments[0], Ellipse)
    _, r = imported([found])
    assert r.parts["p1"].moments.A == pytest.approx(math.pi * 360, rel=1e-6)


def test_unusable_files(tmp_path):
    for name, content in (("a.stp", b"nonsense"), ("b.igs", b"\x00\x01"), ("c.stp", b""), ("d.txt", b"x")):
        (tmp_path / name).write_bytes(content)
        with pytest.raises(CadError) as e:
            read_cad(tmp_path / name)
        assert name in str(e.value)
    with pytest.raises(CadError):
        read_cad(tmp_path / "missing.stp")
    with pytest.raises(CadError) as e:           # jediná přímka rovinu neurčuje, ale leží v rovinách os
        read_cad(write(tmp_path / "e.stp", [line((0, 0, 0), (9, 5, 3))]))
    assert "rovin" in str(e.value)


CURVE_SET = """ISO-10303-21;
HEADER;
FILE_DESCRIPTION((''),'2;1');
FILE_NAME('','',(''),(''),'','','');
FILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));
ENDSEC;
DATA;
#1=APPLICATION_CONTEXT('automotive design');
#2=APPLICATION_PROTOCOL_DEFINITION('','automotive_design',2000,#1);
#3=PRODUCT_CONTEXT('',#1,'mechanical');
#4=PRODUCT('P','P','',(#3));
#5=PRODUCT_DEFINITION_FORMATION('','',#4);
#6=PRODUCT_DEFINITION_CONTEXT('part definition',#1,'design');
#7=PRODUCT_DEFINITION('','',#5,#6);
#8=PRODUCT_DEFINITION_SHAPE('','',#7);
#9=SHAPE_DEFINITION_REPRESENTATION(#8,#10);
#10=GEOMETRICALLY_BOUNDED_WIREFRAME_SHAPE_REPRESENTATION('',(#11,#20),#15);
#11=AXIS2_PLACEMENT_3D('',#12,#13,#14);
#12=CARTESIAN_POINT('',(0.,0.,0.));
#13=DIRECTION('',(0.,0.,1.));
#14=DIRECTION('',(1.,0.,0.));
#15=(GEOMETRIC_REPRESENTATION_CONTEXT(3)GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT((#19))
GLOBAL_UNIT_ASSIGNED_CONTEXT((#16,#17,#18))REPRESENTATION_CONTEXT('',''));
#16=(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT(.MILLI.,.METRE.));
#17=(NAMED_UNIT(*)PLANE_ANGLE_UNIT()SI_UNIT($,.RADIAN.));
#18=(NAMED_UNIT(*)SI_UNIT($,.STERADIAN.)SOLID_ANGLE_UNIT());
#19=UNCERTAINTY_MEASURE_WITH_UNIT(LENGTH_MEASURE(0.005),#16,'','');
#20=GEOMETRIC_CURVE_SET('',(#30,#40,#50));
#30=TRIMMED_CURVE('',#31,(#35),(#36),.T.,.CARTESIAN.);
#31=LINE('',#35,#32);
#32=VECTOR('',#33,1.);
#33=DIRECTION('',(0.,1.,0.));
#35=CARTESIAN_POINT('',(200.,0.,0.));
#36=CARTESIAN_POINT('',(200.,40.,0.));
#40=TRIMMED_CURVE('',#41,(#36),(#46),.T.,.CARTESIAN.);
#41=CIRCLE('',#42,10.);
#42=AXIS2_PLACEMENT_3D('',#43,#44,#33);
#43=CARTESIAN_POINT('',(200.,40.,10.));
#44=DIRECTION('',(1.,0.,0.));
#46=CARTESIAN_POINT('',(200.,40.,20.));
#50=B_SPLINE_CURVE_WITH_KNOTS('',3,(#46,#51,#52,#35),.UNSPECIFIED.,.F.,.F.,(4,4),(0.,1.),.UNSPECIFIED.);
#51=CARTESIAN_POINT('',(200.,20.,35.));
#52=CARTESIAN_POINT('',(200.,0.,20.));
ENDSEC;
END-ISO-10303-21;
"""


def test_bare_curves_the_way_cad_systems_write_them(tmp_path):
    (tmp_path / "a.stp").write_text(CURVE_SET)
    cad = read_cad(tmp_path / "a.stp")
    assert [c.kind for c in cad.curves] == ["line", "circle", "spline"]
    found, = shapes(cad)
    assert found.closed and [type(s) for s in found.paths[0].segments].count(Bezier) == 1
    _, r = imported([found])
    t = np.polynomial.Polynomial([0, 1])
    y = 40 * (1 - t) ** 3 + 60 * t * (1 - t) ** 2
    z = 20 * (1 - t) ** 3 + 105 * t * (1 - t) ** 2 + 60 * t**2 * (1 - t)
    under = -(z * y.deriv()).integ()              # plocha pod kubikou z bodu (40, 20) do počátku
    assert r.parts["p1"].moments.A == pytest.approx(math.pi * 50 + under(1) - under(0), rel=1e-9)


def test_example_becomes_an_editable_section():
    cad = read_cad(Path(__file__).parent.parent / "examples" / "wing_section.stp")
    assert [f.open_gap.size for f in shapes(cad) if f.open_gap] == [pytest.approx(0.05)]
    found, = shapes(cad, gap=0.1)
    d, r = imported([found])
    outline = d.parts["p1"].outline
    assert len(outline.loops) == 3 and len(outline.loops[0]) < 15
    move_node(d, r, "p1", outline.loops[0][0].id, (401, 0))
    assert resolve(d).errors == {}
    assert loads(dumps(d, r)) == d


def test_missing_library_is_explained(tmp_path, monkeypatch):
    file = write(tmp_path / "a.stp", polyline(SQUARE))
    monkeypatch.setitem(sys.modules, "OCP.STEPControl", None)
    with pytest.raises(CadError) as e:
        read_cad(file)
    assert "requirements.txt" in str(e.value)


@BOTH
def test_imported_channel_is_driven_by_dimensions(tmp_path, suffix):
    """U profil t 2, vnější rádius 5, daleko od počátku: po najití vazeb se tloušťka i výška mění číslem."""
    up, y0, z0 = math.pi / 2, 1200.0, -340.0

    def arc(y, z, r, start):
        return circle((500, y0 + y, z0 + z), (1, 0, 0), (0, 1, 0), r, start, start + up)

    def seg(a, b):
        return line((500, y0 + a[0], z0 + a[1]), (500, y0 + b[0], z0 + b[1]))
    items = [seg((5, 0), (45, 0)), arc(45, 5, 5, 3 * up), seg((50, 5), (50, 30)), seg((50, 30), (48, 30)),
             seg((48, 30), (48, 5)), arc(45, 5, 3, 3 * up), seg((45, 2), (5, 2)), arc(5, 5, 3, 2 * up),
             seg((2, 5), (2, 30)), seg((2, 30), (0, 30)), seg((0, 30), (0, 5)), arc(5, 5, 5, 2 * up)]
    d, r = imported(shapes(read_cad(write(tmp_path / f"u{suffix}", items))))
    (pid, p), = d.parts.items()
    area = 2 * (40 + 2 * 25) + math.pi * (25 - 9) / 2
    assert r.parts[pid].moments.A == pytest.approx(area, rel=1e-6)
    assert find_rules(d, r, pid) >= 14
    s = Sketch(evaluator({})(p.outline))
    inner = [e for e in s.edges if s.is_arc(e) and s.radius(e, s.x0) < 4]
    outer = [e for e in s.edges if s.is_arc(e) and s.radius(e, s.x0) > 4]
    webs = sorted((e for e in s.edges if s.is_line(e) and s.span(e, s.x0) == pytest.approx(40, abs=1e-4)),
                  key=lambda e: s.point(s.edges[e][0], s.x0)[1])
    d.parameters["t"] = "2"
    add_rule(d, resolve(d), pid, "gap", [s.edges[webs[0]][0], webs[1]], "t")
    add_rule(d, resolve(d), pid, "radius", [inner[0]])
    ends = [e for e in s.edges if s.is_line(e) and s.span(e, s.x0) == pytest.approx(2, abs=1e-4)]
    d.parameters["t"] = "3"
    r = resolve(d)
    assert r.errors == {}
    settle_outlines(d, r)
    s = Sketch(evaluator(r.values)(p.outline))
    assert [s.radius(e, s.x0) for e in inner] == pytest.approx([3, 3], abs=1e-4)
    assert [s.radius(e, s.x0) for e in outer] == pytest.approx([6, 6], abs=1e-4)
    length = sum(s.span(e, s.x0) for e in s.edges if s.is_line(e) and e not in ends) / 2
    assert r.parts[pid].moments.A == pytest.approx(3 * length + math.pi * (36 - 9) / 2, rel=1e-5)
