"""Každý text v okně i každá zpráva mají anglický překlad se stejnými zástupkami."""
import ast
import re
from pathlib import Path

import pytest

from sectioner import i18n
from sectioner.gui import labels, main_window, parts_panel, results_panel
from sectioner.model import sketch

ROOT = Path(i18n.__file__).parent


def texts():
    found = {*labels.source_texts(), *main_window.source_texts(), *parts_panel.source_texts(),
             *results_panel.source_texts(), *sketch.source_texts()}
    for path in ROOT.rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "tr" and node.args:
                if isinstance(node.args[0], ast.Constant):
                    found.add(node.args[0].value)
    return found


def test_every_text_is_translated():
    assert sorted(texts() - set(i18n.EN)) == []


def test_no_translation_is_left_over():
    assert sorted(set(i18n.EN) - texts()) == []


def test_placeholders_match():
    def names(text):
        return sorted(re.findall(r"{(\w+)}", text))
    assert [k for k, v in i18n.EN.items() if names(k) != names(v)] == []


@pytest.fixture
def english():
    i18n.set_language("en")
    yield
    i18n.set_language("cs")


def test_labels_read_naturally(english):
    assert labels.edge_label("top") == "top edge" and labels.point_label("n3") == "node 3"
    assert labels.point_label("top_out.mid").startswith("top flange")
