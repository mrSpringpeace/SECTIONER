import pytest

from sectioner.model.expr import ExprError, evaluate, is_valid_name, names_in, rename


@pytest.mark.parametrize("text, expected", [
    ("2*t+1", 5.0), ("1,5", 1.5), ("1.5", 1.5), ("-2^2", -4.0), ("2^3^2", 512.0),
    ("sin(30)", 0.5), ("(t+1)*2", 6.0), ("tl_potahu/2", 0.6), ("výška", 40.0),
    ("2^-1", 0.5), ("1e-3", 0.001), (" 3 - 1 - 1 ", 1.0), ("8/2/2", 2.0), ("sqrt(16)", 4.0), ("2*-3", -6.0),
])
def test_evaluate(text, expected):
    names = {"t": 2, "tl_potahu": 1.2, "výška": 40}
    assert evaluate(text, names) == pytest.approx(expected)


@pytest.mark.parametrize("text", [
    "", "  ", "2*", "x", "1/0", "__import__('os')", "a.b", "1,2,3", "9^9^9", "(-8)^0,5", "sqrt(-1)",
    "2 3", "sin 30", "(1", "1)", "(" * 5000, "sin", "1e999",
])
def test_invalid_expression_raises(text):
    with pytest.raises(ExprError):
        evaluate(text, {})


def test_rename_changes_whole_names_only():
    assert rename("t+t2*t", "t", "tl") == "tl+t2*tl"


def test_rename_keeps_unparsable_text():
    assert rename("t+$", "t", "x") == "t+$"


def test_names_in_ignores_functions_and_constants():
    assert names_in("sin(a)+pi*b") == {"a", "b"}


@pytest.mark.parametrize("name, ok", [("t", True), ("tl_1", True), ("šířka", True), ("1a", False),
                                      ("sin", False), ("pi", False), ("a b", False), ("", False)])
def test_parameter_names(name, ok):
    assert is_valid_name(name) is ok
