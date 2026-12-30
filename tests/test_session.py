import pytest
from builders import at, doc, part
from PySide6.QtTest import QTest

from sectioner.calc.torsion import TorsionResult
from sectioner.model.document import ModelError


@pytest.fixture
def opened(session):
    session.reset(doc(part("a", "rect", b=60, h="t"), part("b", "rect", at(0, 50), b=10, h=2), t=4))
    return session


def set_dim(pid, key, text):
    return lambda d: d.parts[pid].dims.__setitem__(key, text)


def test_change_is_one_step(opened):
    seen = []
    opened.changed.connect(lambda: seen.append(1))
    assert opened.change("Tloušťka", set_dim("a", "h", "2*t")) is None
    assert opened.properties.A == pytest.approx(500) and len(seen) == 1
    opened.undo()
    assert opened.properties.A == pytest.approx(260) and not opened.history.can_undo
    opened.redo()
    assert opened.properties.A == pytest.approx(500)


def test_change_with_an_error_is_refused(opened):
    before = opened.document
    assert "a" in opened.change("x", set_dim("a", "h", "0"))
    assert opened.document is before and opened.properties.A == pytest.approx(260)

    def broken(d):
        d.parts["a"].dims["h"] = "9"
        raise ModelError("nejde to")
    assert opened.change("x", broken) == "nejde to" and opened.document is before
    assert opened.change("x", lambda d: None) is None and not opened.history.can_undo


def test_file_with_an_error_can_be_repaired_step_by_step(session):
    session.reset(doc(part("a", "rect", b="x", h=1), part("b", "rect", b="y", h=1)))
    assert session.properties is None
    assert session.change("x", set_dim("a", "b", "3")) is None
    assert session.properties is None and len(session.resolved.errors) == 1
    assert session.change("x", set_dim("b", "b", "3")) is None
    assert session.properties


def test_preview_commit_and_cancel(opened):
    for h in ("5", "6", "7"):
        opened.preview(set_dim("a", "h", h))
    assert opened.properties.A == pytest.approx(440) and not opened.history.can_undo
    opened.cancel_preview()
    assert opened.properties.A == pytest.approx(260) and not opened.history.is_dirty
    opened.preview(set_dim("a", "h", "5"))
    assert opened.preview(set_dim("a", "h", "0"))          # chybný náhled se nepřevezme
    opened.commit_preview("Tažení")
    assert opened.properties.A == pytest.approx(320)
    opened.undo()
    assert opened.properties.A == pytest.approx(260)


def wait_for(ready):
    """Počká na událost; pevná doba by na vytíženém počítači nestačila."""
    for _ in range(500):
        if ready():
            return
        QTest.qWait(10)
    raise AssertionError("nedočkali jsme se")


def test_torsion_result_belongs_to_the_shown_state(opened, worker):
    worker.result = TorsionResult(IT_joined=1.0)
    wait_for(lambda: opened.torsion)
    opened.change("x", set_dim("a", "h", "5"))
    assert opened.torsion is None
    wait_for(lambda: opened.torsion)
    worker.result = None                         # výpočet trvá, dokud ho nepřekoná další změna
    opened.change("x", set_dim("a", "h", "6"))
    wait_for(lambda: worker.job)
    stale = worker.job
    opened.change("x", set_dim("a", "h", "7"))
    worker.job, worker.result = stale, TorsionResult(IT_joined=1.0)
    opened._collect()
    assert opened.torsion is None and worker.job is None


def test_selection_forgets_deleted_items(opened):
    opened.select(["a", "b", "a"])
    assert opened.selection == ["a", "b"]
    opened.change("x", lambda d: d.parts.pop("a"))
    assert opened.selection == ["b"]


def test_save_and_open(opened, tmp_path):
    path = tmp_path / "x.sect"
    opened.change("x", set_dim("a", "h", "5"))
    assert opened.save(path) and not opened.history.is_dirty
    saved = opened.document
    opened.reset()
    opened.open(path)
    assert opened.document == saved and opened.path == path
    path.write_text("x", encoding="utf-8")
    with pytest.raises(ValueError):
        opened.open(path)
    assert opened.document == saved
