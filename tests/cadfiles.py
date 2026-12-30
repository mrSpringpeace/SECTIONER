"""Soubory STEP a IGES pro testy, sestavené přímo v OpenCASCADE."""
import math

from OCP.BRep import BRep_Builder
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge
from OCP.collections import Array1_double, Array1_gp_Pnt, Array1_int
from OCP.Geom import Geom_BSplineCurve
from OCP.gp import gp_Ax2, gp_Circ, gp_Dir, gp_Elips, gp_Pnt
from OCP.IGESControl import IGESControl_Writer
from OCP.Interface import Interface_Static
from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer
from OCP.TopoDS import TopoDS_Compound


def edge(*args):
    return BRepBuilderAPI_MakeEdge(*args).Edge()


def line(p, q):
    return edge(gp_Pnt(*p), gp_Pnt(*q))


def polyline(points, closed=True):
    return [line(p, q) for p, q in zip(points, points[1:] + points[:1] * closed, strict=False)]


def circle(center, normal, x, r, start=0.0, end=2 * math.pi):
    return edge(gp_Circ(gp_Ax2(gp_Pnt(*center), gp_Dir(*normal), gp_Dir(*x)), r), start, end)


def ellipse(center, normal, x, a, b, start=0.0, end=2 * math.pi):
    return edge(gp_Elips(gp_Ax2(gp_Pnt(*center), gp_Dir(*normal), gp_Dir(*x)), a, b), start, end)


def spline(poles, knots, mults, degree=3):
    p, k, m = Array1_gp_Pnt(1, len(poles)), Array1_double(1, len(knots)), Array1_int(1, len(knots))
    for i, v in enumerate(poles, 1):
        p.SetValue(i, gp_Pnt(*v))
    for i, (a, b) in enumerate(zip(knots, mults, strict=True), 1):
        k.SetValue(i, a)
        m.SetValue(i, b)
    return edge(Geom_BSplineCurve(p, k, m, degree))


def compound(items):
    build, out = BRep_Builder(), TopoDS_Compound()
    build.MakeCompound(out)
    for item in items:
        build.Add(out, item)
    return out


def write(path, items, unit="MM"):
    shape = compound(items)
    if path.suffix == ".stp":
        w = STEPControl_Writer()
        Interface_Static.SetCVal_s("write.step.unit", unit)
        w.Transfer(shape, STEPControl_AsIs)
        w.Write(str(path))
        Interface_Static.SetCVal_s("write.step.unit", "MM")
    else:
        w = IGESControl_Writer(unit, 0)
        w.AddShape(shape)
        w.ComputeModel()
        w.Write(str(path))
    return path
