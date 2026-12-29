import pytest
from builders import at, doc, on_edge, part

from sectioner.io.clip import copy_parts, paste_parts
from sectioner.io.text import format_outline
from sectioner.model.document import ModelError, Operation
from sectioner.model.edit import part_to_outline
from sectioner.model.resolve import resolve
from sectioner.model.shapes import SHAPES


def source():
    d = doc(part("a", "rect", at(1, 2), b=60, h="t"),
            part("b", "rect", on_edge("a", "top", "bottom.mid", 3), b=20, h=2),
            part("c", "rect", on_edge("b", "top", "bottom.mid"), b=5, h="t"),
            part("h", "circle", at(1, 2), d=1), t=4)
    d.operations["op"] = Operation("op", "Díra", "difference", "a", ["h"])
    return d


def test_copy_keeps_inner_anchors_and_frees_outer_ones():
    d = source()
    before = resolve(d)
    new = paste_parts(d, copy_parts(d, before, ["b", "c"]))
    r = resolve(d)
    assert r.errors == {} and len(new) == 2
    b, c = new
    assert d.parts[b].placement.kind == "origin" and d.parts[c].placement.target.part == b
    assert r.parts[c].points["centroid"] == pytest.approx(before.parts["c"].points["centroid"])
    assert len({p.name for p in d.parts.values()}) == len(d.parts)


def test_paste_into_another_document_brings_parameters():
    d, other = source(), doc()
    new = paste_parts(other, copy_parts(d, resolve(d), ["a"]))
    assert other.parameters == {"t": "4"} and other.parts[new[0]].dims["h"] == "t"


def test_conflicting_parameter_is_renamed():
    d, other = source(), doc(part("x", "rect", b="t", h=1), t=9)
    new = paste_parts(other, copy_parts(d, resolve(d), ["a"]))
    assert other.parameters == {"t": "9", "t_2": "4"} and other.parts[new[0]].dims["h"] == "t_2"
    assert other.parts["x"].dims["b"] == "t"


def test_operation_goes_along_when_whole():
    d = source()
    new = paste_parts(d, copy_parts(d, resolve(d), ["a", "h"]))
    assert len(d.operations) == 2 and len(new) == 2
    op = list(d.operations.values())[1]
    assert (op.target, op.tools) == (new[0], [new[1]])
    paste_parts(d, copy_parts(d, resolve(d), ["a"]))
    assert len(d.operations) == 2


@pytest.mark.parametrize("text", ["", "ahoj", "{}", '{"format": "sect", "version": 1}'])
def test_foreign_text_is_refused(text):
    with pytest.raises(ModelError):
        paste_parts(doc(), text)


@pytest.mark.parametrize("kind", list(SHAPES))
@pytest.mark.parametrize("mirror", [False, True])
def test_any_shape_turns_into_an_editable_outline(kind, mirror):
    dims = {k.key: k.default for k in SHAPES[kind].dims if k.default is not None}
    d = doc(part("p", kind, at(5, 6, 20, mirror=mirror), **dims), part("q", "rect", b=1, h=1))
    edge = next(n for n, e in resolve(d).parts["p"].edges.items() if e.length > 0)
    d.parts["q"].placement = on_edge("p", edge, "bottom.mid", 1)
    before = resolve(d)
    part_to_outline(d, before, "p")
    after = resolve(d)
    assert after.errors == {} and d.parts["p"].kind == "outline"
    assert after.parts["p"].moments.Iyy == pytest.approx(before.parts["p"].moments.Iyy)
    assert after.parts["p"].points["centroid"] == pytest.approx(before.parts["p"].points["centroid"])
    assert after.parts["q"].points["centroid"] == pytest.approx(before.parts["q"].points["centroid"])
    assert d.parts["q"].placement.kind == "edge"
    assert format_outline(d.parts["p"].outline)
