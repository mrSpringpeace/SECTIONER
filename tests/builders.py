"""Zkratky pro sestavení dokumentu v testech."""
from sectioner.model.document import Document, GeomRef, Part, Placement


def part(pid, kind, place=None, name=None, points=(), **dims):
    return Part(pid, name or pid, kind, {k: str(v) for k, v in dims.items()}, place or Placement(), list(points))


def at(y=0, z=0, angle=0, **kw):
    return Placement(d1=str(y), d2=str(z), angle=str(angle), **kw)


def on_edge(target, edge, ref, d1=0, d2=0, **kw):
    return Placement(ref=ref, kind="edge", target=GeomRef(target, edge), d1=str(d1), d2=str(d2),
                     relative_angle=kw.pop("relative_angle", True), **kw)


def on_point(target, point, ref, d1=0, d2=0, **kw):
    return Placement(ref=ref, kind="point", target=GeomRef(target, point), d1=str(d1), d2=str(d2), **kw)


def doc(*parts, **parameters):
    return Document(parameters={k: str(v) for k, v in parameters.items()}, parts={p.id: p for p in parts})
