"""Anglické příručky: názvy polí, čísla a ruční výpočty musí odpovídat programu, PDF svým zdrojům."""
import math
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import build_manuals  # noqa: E402

from sectioner.calc.area import section_properties  # noqa: E402
from sectioner.io.text import parse_outline  # noqa: E402
from sectioner.model.document import Document, Part, Placement  # noqa: E402
from sectioner.model.resolve import resolve  # noqa: E402

TEXTS = [build_manuals.SOURCES / f"{name}.typ" for name in build_manuals.MANUALS]


@pytest.fixture(scope="module")
def facts():
    return build_manuals.facts()


@pytest.mark.parametrize("path", TEXTS, ids=lambda p: p.stem)
def test_names_and_numbers_exist_in_the_program(path, facts):
    text = path.read_text(encoding="utf-8")
    names = [n for call in re.findall(r'#?\b(?:ui|path)\(((?:"[^"]*"(?:, )?)+)\)', text)
             for n in re.findall(r'"([^"]*)"', call)]
    assert names and set(names) <= set(facts["labels"])
    runs, used = {}, 0
    for line in text.splitlines():
        runs |= dict(re.findall(r'#let (\w+) = "(\w+)"', line))
        for run, key in re.findall(r'\b(?:val|number)\("?(\w+)"?, "(\w+)"', line):
            if run != "run":
                assert key in facts["runs"][runs.get(run, run)], (run, key)
                used += 1
    assert used or path.stem == "user_guide"


def test_stored_manuals_belong_to_their_sources():
    """Po změně textu nebo verze je potřeba spustit ``tools/build_manuals.py``."""
    assert build_manuals.DIGEST.read_text(encoding="utf-8").strip() == build_manuals.digest()
    for name in build_manuals.MANUALS.values():
        assert (build_manuals.OUTPUT / name).read_bytes().startswith(b"%PDF")


# hodnoty spočtené v příručkách ručně
HAND = [
    ("beam", "A", 504, 1e-8), ("beam", "cz", 12880 / 504, 1e-8), ("beam", "Iy", 656768 - 12880**2 / 504, 1e-8),
    ("beam", "Wpl_y", 11752, 1e-8), ("beam", "z_sc", 2 + 56 * 21333 / 93333, 2e-3),
    ("plates", "IT_joined", 1226.21876, 1e-3), ("plates", "IT_separate", 313.27735, 1e-3),
    ("holes", "Iz", 72000 - 2 * (4 * 125 / 12 + 8000), 1e-8),
    ("angle", "I1", 73365.33, 1e-6), ("angle", "I2", 18796.91, 1e-6),
    ("channel", "y_sc", -18.75, 1e-6), ("channel", "Iw", 91.1458e6, 1e-5),
    ("box", "IT_joined", 4 * 6000**2 / 320 + 320 / 3, 1e-6), ("slit", "IT_joined", 319 / 3, 1e-6),
    ("folded", "A", 2 * (90 + 4 * math.pi), 1e-8), ("folded_3", "A", 3 * (86 + 4.5 * math.pi), 1e-8),
    ("half_circle", "cz", -1200 / math.pi, 1e-5), ("half_circle", "z_sc", -2400 / math.pi, 1e-5),
    ("quick", "A", 440.566, 1e-5), ("stringer", "A", 300.566 + 140 + 55.336, 1e-5),
    ("wing", "A", 2200 + 144 * math.pi, 1e-5), ("wing", "Iy", 55 * 40**3 / 12 + math.pi * 12**4 / 4, 1e-5),
    ("tub_cell", "IT_joined", 4 * 482167**2 / 2234.1, 5e-3),
    ("ring_skin", "A", 6275.2 * 1.2, 1e-4), ("ring_skin", "IT_joined", 7.473e9, 1e-3),
    ("tube", "IT_joined", 4 * math.pi * 200**3 + 3200 * math.pi / 3, 1e-4),
    ("bar", "IT_joined", 7899.51, 1e-3), ("disc", "IT_joined", 5000 * math.pi, 5e-3),
]


@pytest.mark.parametrize(("run", "key", "value", "rel"), HAND)
def test_hand_calculations_agree(run, key, value, rel, facts):
    assert facts["runs"][run][key] == pytest.approx(value, rel=rel)


SAMPLES = [build_manuals.SOURCES / "user_guide.typ",
           *(ROOT / "sectioner" / "data" / "manual" / lang / "manual.md" for lang in ("cs", "en"))]


@pytest.mark.parametrize("path", SAMPLES, ids=["pdf", "cs", "en"])
def test_outline_sample_can_be_pasted(path):
    """Ukázka zápisu obrysu textem je platný obrys i s vysvětlivkami."""
    sample, = [s for s in re.findall(r"```\n(.*?)```", path.read_text(encoding="utf-8"), re.S) if "arc" in s]
    part = Part("a", "a", "outline", placement=Placement(ref="origin"), outline=parse_outline(sample))
    resolved = resolve(Document(parts={"a": part}))
    assert resolved.errors == {} and section_properties(resolved).A == pytest.approx(2877.13, abs=0.1)
