import json
import os

import pytest
from builders import at, doc, on_edge, part

from sectioner.io.sect import SectError, dumps, load_sect, loads, save_sect
from sectioner.io.text import parse_outline
from sectioner.model.document import CustomPoint, Operation, Part
from sectioner.model.resolve import resolve


def sample():
    d = doc(part("a", "ext_l", at(1, 2, 30, mirror=True), "Úhelník", h="2*t", b=20, tw=2, tf=2, r1=1),
            part("b", "rect", on_edge("a", "web_out", "bottom.mid"),
                 points=[CustomPoint("nýt", "left.mid", "7", "0")], b=30, h="t"), t="12,5")
    d.name = "Podélník"
    d.parts["o"] = Part("o", "Obrys", "outline", outline=parse_outline("0 0\n50 0\narc 60 10 r 10\n0 40"))
    d.parts["h"] = part("h", "circle", at(20, 15), d=3)
    d.operations["op"] = Operation("op", "Díra", "difference", "o", ["h"])
    d.accepted = [("a", "b")]
    return d


def test_round_trip(tmp_path):
    d = sample()
    path = tmp_path / "x.sect"
    assert save_sect(path, d, resolve(d)) is True
    assert load_sect(path) == d
    raw = json.loads(path.read_text(encoding="utf-8"))
    assert raw["format"] == "sect" and raw["version"] == 1 and raw["units"] == "mm"
    assert raw["section"]["type"] == "polygon" and raw["section"]["bodies"]
    assert raw["model"]["parts"][0]["dims"]["h"] == "2*t"


def test_model_with_an_error_saves_without_the_outline(tmp_path):
    d = doc(part("a", "rect", b="x", h=1))
    assert save_sect(tmp_path / "x.sect", d, resolve(d)) is False
    assert "section" not in json.loads((tmp_path / "x.sect").read_text(encoding="utf-8"))
    assert load_sect(tmp_path / "x.sect") == d


@pytest.mark.parametrize("content", [
    "", "{", "[]", "{}", '{"format": "sect", "version": 1}', '{"format": "sect", "version": 99, "model": {}}',
    '{"format": "sect", "version": 1, "model": {"parts": [{"id": "a"}]}}',
    '{"format": "sect", "version": 1, "model": {"parts": 5}}',
    '{"format": "sect", "version": 1, "model": {"parts": [{"id":"a","name":"a","kind":"rect","dims":[1]}]}}',
    '{"format":"sect","version":1,"model":{"parts":[{"id":"a","name":"a","kind":"rect","placement":{"kind":"z"}}]}}',
])
def test_damaged_files_are_refused(tmp_path, content):
    (tmp_path / "x.sect").write_text(content, encoding="utf-8")
    with pytest.raises(SectError) as e:
        load_sect(tmp_path / "x.sect")
    assert str(e.value)


def test_binary_file_is_refused(tmp_path):
    (tmp_path / "x.sect").write_bytes(b"\xff\xfe\x00\x81")
    with pytest.raises(SectError):
        load_sect(tmp_path / "x.sect")


def test_newer_version_says_so():
    with pytest.raises(SectError, match="novější"):
        loads('{"format": "sect", "version": 99, "model": {}}')


def test_numbers_written_by_hand_are_accepted():
    d = loads('{"format":"sect","version":1,"future":1,"model":{"parameters":[{"name":"t","value":2.5}],'
              '"parts":[{"id":"a","name":"A","kind":"rect","dims":{"b":10,"h":2},"unknown":true}]}}')
    assert d.parameters == {"t": "2.5"} and d.parts["a"].dims == {"b": "10", "h": "2"}


def test_failed_write_keeps_the_old_file(tmp_path, monkeypatch):
    path = tmp_path / "x.sect"
    path.write_text("původní", encoding="utf-8")

    def refuse(*a):
        raise PermissionError("zamčeno")
    monkeypatch.setattr(os, "replace", refuse)
    with pytest.raises(OSError):
        save_sect(path, sample(), resolve(sample()))
    assert path.read_text(encoding="utf-8") == "původní" and len(list(tmp_path.iterdir())) == 1


def test_dumps_is_readable():
    assert "Úhelník" in dumps(sample(), resolve(sample()))
