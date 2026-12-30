import math

import pytest

from sectioner.geometry.curves import Arc, Bezier, Ellipse, Line
from sectioner.geometry.link import distinct, link, nest


def box(y, z, b, h):
    c = [(y, z), (y + b, z), (y + b, z + h), (y, z + h)]
    return [Line(p, q) for p, q in zip(c, c[1:] + c[:1], strict=True)]


def test_shuffled_and_reversed_pieces_make_one_loop():
    a = box(0, 0, 10, 5)
    strands = link([a[2], a[0].reversed(), a[3], a[1].reversed()])
    assert len(strands) == 1 and strands[0].path.closed and strands[0].path.length == pytest.approx(30)
    ends = strands[0].path.segments
    assert all(math.dist(s.q, t.p) < 1e-9 for s, t in zip(ends, ends[1:] + ends[:1], strict=True))


def test_duplicates_count_once():
    a = box(0, 0, 10, 5)
    ring = Arc((3, 3), 1, 0, 2 * math.pi)
    assert len(distinct([*a, *(s.reversed() for s in a), ring, Arc((3, 3), 1, 2, -2 * math.pi)])) == 5
    half = Arc((0, 0), 5, 0, math.pi), Arc((0, 0), 5, 0, -math.pi)
    assert len(distinct(half)) == 2              # stejné konce, ale jiný oblouk


def test_gap_is_reported_and_joined_on_request():
    a = box(0, 0, 10, 5)
    a[3] = Line((0, 5), (0, 0.02))
    strand, = link(a)
    assert not strand.path.closed and strand.gaps[0].size == pytest.approx(0.02)
    strand, = link(a, 0.05)
    assert strand.path.closed and [g.size for g in strand.joined] == [pytest.approx(0.02)]
    assert len(strand.path.segments) == 4
    a[3] = Line((0, 5), (0, 1))
    strand, = link(a, 2)                         # větší mezeru přemostí úsečka
    assert strand.path.closed and len(strand.path.segments) == 5
    assert strand.path.length == pytest.approx(30)


def test_nearest_ends_join_first():
    a, b, c = Line((0, 0), (10, 0)), Line((10.05, 0), (20, 0)), Line((10.3, 0.1), (10.3, 9))
    strands = link([a, b, c], 0.5)
    assert sorted(len(s.path.segments) for s in strands) == [1, 2]
    assert [g.size for s in strands for g in s.joined] == [pytest.approx(0.05)]


def test_short_line_does_not_close_onto_itself():
    strand, = link([Line((0, 0), (1, 0))], 5)
    assert not strand.path.closed


def test_branches_split_the_line():
    strands = link([Line((0, 0), (10, 0)), Line((10, 0), (20, 0)), Line((10, 0), (10, 8)), Line((10, 8), (15, 8))])
    assert sorted(len(s.path.segments) for s in strands) == [1, 1, 2]
    assert not any(s.path.closed for s in strands)


def test_one_curve_closed_onto_itself():
    loop = Bezier(((0, 0), (30, 20), (-30, 20), (0, 0)))
    strand, = link([loop])
    assert strand.path.closed and len(strand.path.segments) == 2
    strand, = link([Ellipse((0, 0), 20, 10, 0, 0, 2 * math.pi)])
    assert strand.path.closed and all(abs(s.sweep) < math.pi for s in strand.path.segments)


def test_nesting():
    loops = [link(box(*b))[0].path for b in ((2, 2, 3, 3), (0, 0, 20, 20), (10, 10, 5, 5), (11, 11, 2, 2),
                                             (20, 0, 5, 5))]
    assert sorted(map(sorted, nest(loops))) == [[0, 1, 2], [3], [4]]
    assert nest(loops)[0][0] == 1 and nest([]) == []
