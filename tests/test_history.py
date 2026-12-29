from builders import doc, part

from sectioner.model.history import History


def test_undo_redo_and_dirty_flag():
    h = History(doc(part("a", "rect", b=1, h=1)))
    assert not h.is_dirty and not h.can_undo
    d = h.copy()
    d.parts["a"].dims["b"] = "2"
    assert h.document.parts["a"].dims["b"] == "1"       # kopie je nezávislá
    h.push("Šířka", d)
    assert h.is_dirty and h.can_undo and h.undo_label == "Šířka"
    assert h.undo() == "Šířka" and h.document.parts["a"].dims["b"] == "1" and not h.is_dirty
    assert h.redo() == "Šířka" and h.document.parts["a"].dims["b"] == "2"
    assert h.redo() is None


def test_saved_state_follows_undo():
    h = History(doc())
    h.push("x", h.copy())
    h.mark_saved()
    h.undo()
    assert h.is_dirty
    h.redo()
    assert not h.is_dirty
    h.undo()
    h.push("y", h.copy())
    assert h.is_dirty and not h.can_redo


def test_same_merge_key_makes_one_step():
    h = History(doc())
    for i in range(3):
        d = h.copy()
        d.name = str(i)
        h.push("posun", d, merge="arrows")
    assert h.document.name == "2"
    h.undo()
    assert h.document.name == "" and not h.can_undo


def test_depth_is_limited():
    h = History(doc(), limit=5)
    for _ in range(20):
        h.push("x", h.copy())
    n = 0
    while h.undo():
        n += 1
    assert n == 5
