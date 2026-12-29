import math
import time

import numpy as np
import pytest
from builders import at, doc, on_edge, part
from shapely.geometry import Polygon, box

from sectioner.calc import torsion
from sectioner.calc.torsion import analyse_body, compute_torsion, torsion_solids
from sectioner.calc.torsion_worker import TorsionWorker
from sectioner.model.resolve import resolve


def solve(*parts):
    return compute_torsion(*torsion_solids(resolve(doc(*parts))))


def rect_J(a, b):
    """Přesná řada pro obdélník, a ≥ b."""
    s = sum(math.tanh(n * math.pi * a / (2 * b)) / n**5 for n in range(1, 40, 2))
    return a * b**3 / 3 * (1 - 192 * b / (math.pi**5 * a) * s)


@pytest.mark.parametrize("a, b", [(60, 4), (20, 20), (400, 1)])
def test_rectangle(a, b):
    r = solve(part("p", "rect", at(7, -3, 20), b=a, h=b))
    assert r.reasons == {}
    assert r.IT_joined == pytest.approx(rect_J(a, b), rel=5e-3)
    assert (r.y_sc, r.z_sc) == pytest.approx((7, -3), abs=0.01 * b)


def test_shear_area_of_a_rectangle():
    r = solve(part("p", "rect", b=10, h=30))
    assert (r.Asy, r.Asz) == pytest.approx((250, 250), rel=2e-3)


def test_circle_and_warping():
    r = solve(part("p", "circle", d=20))
    assert r.IT_joined == pytest.approx(math.pi * 20**4 / 32, rel=5e-3)
    assert r.Iw == pytest.approx(0, abs=1.0)


def test_stacked_plates_joined_and_separate():
    r = solve(part("a", "rect", b=60, h=2), part("b", "rect", on_edge("a", "top", "bottom.mid"), b=60, h=2))
    assert r.IT_joined == pytest.approx(1226.2, rel=5e-3)
    assert r.IT_separate == pytest.approx(313.28, rel=5e-3)


def test_duplicate_parts_are_not_doubled():
    r = solve(part("a", "rect", b=60, h=4), part("b", "rect", b=60, h=4))
    assert r.IT_separate == pytest.approx(1226.2, rel=5e-3)


def test_thin_angle_shear_centre_is_at_the_corner():
    r = solve(part("p", "ext_l", at(5, 5), h=40, b=30, tw=2, tf=2, r1=0, r2=0))
    p = resolve(doc(part("p", "ext_l", at(5, 5), h=40, b=30, tw=2, tf=2, r1=0, r2=0))).parts["p"].points
    corner = (p["heel"][0] + 1, p["heel"][1] + 1)
    assert math.dist((r.y_sc, r.z_sc), corner) < 1.0


def test_thin_channel_against_thin_wall_theory():
    h, b, t = 60.0, 30.0, 1.0      # rozměry střednice
    r = solve(part("p", "ext_u", at(ref="heel_bottom"), h=h + t, b=b + t / 2, tw=t, tf=t, r1=0, r2=0))
    e = 3 * b**2 / (h + 6 * b)
    assert r.y_sc == pytest.approx(t / 2 - e, rel=0.03)      # vlevo od stojiny
    assert r.z_sc == pytest.approx((h + t) / 2, abs=0.05)
    Iw = t * b**3 * h**2 / 12 * (3 * b + 2 * h) / (6 * b + h)
    assert r.Iw == pytest.approx(Iw, rel=0.05)
    assert r.IT_joined == pytest.approx((2 * b + h) * t**3 / 3, rel=0.03)


@pytest.mark.parametrize("d", [120.0, 400.0])
def test_thin_tube(d):
    r = solve(part("p", "tube", d=d, t=1))
    assert r.reasons == {}
    assert r.IT_joined == pytest.approx(math.pi / 32 * (d**4 - (d - 2)**4), rel=0.02)


def test_mixed_thickness_body():
    # tlustý pás s tenkou stojinou: síť se musí v tenké části sama zjemnit
    r = solve(part("a", "rect", b=40, h=20), part("w", "rect", on_edge("a", "top", "bottom.mid"), b=0.8, h=60))
    assert r.reasons == {} and r.IT_joined == pytest.approx(rect_J(40, 20) + 60 * 0.8**3 / 3, rel=0.02)


def test_disconnected_section_has_no_shear_centre():
    r = solve(part("a", "rect", b=10, h=2), part("b", "rect", at(0, 50), b=10, h=2))
    assert r.IT_joined == pytest.approx(2 * rect_J(10, 2), rel=5e-3) and r.y_sc is None and r.Iw is None
    assert "nejsou spojené" in r.reasons["y_sc"]


@pytest.mark.parametrize("failure", [np.nan, RuntimeError("Factor is exactly singular"), -5.0])
def test_solver_failure_gives_a_reason_not_a_number(monkeypatch, failure):
    def broken(*args, **kwargs):
        if isinstance(failure, Exception):
            raise failure
        return torsion.BodyTorsion(failure, 0, 0, 0, 1, 1)
    monkeypatch.setattr(torsion, "_solve_mesh", broken)
    analyse_body.cache_clear()
    r = compute_torsion([box(0, 0, 60, 4)], [box(0, 0, 60, 4)])
    assert r.IT_joined is None and r.IT_separate is None and r.y_sc is None
    assert r.reasons["IT_joined"]
    analyse_body.cache_clear()


# pracovní proces -------------------------------------------------------------

def wait(worker, limit=40.0):
    end = time.monotonic() + limit
    while time.monotonic() < end:
        done = worker.poll()
        if done:
            return done
        time.sleep(0.02)
    raise AssertionError("výpočet nedoběhl")


def test_worker_returns_only_the_latest_request():
    worker = TorsionWorker()
    try:
        worker.submit("old", [box(0, 0, 60, 4)], [box(0, 0, 60, 4)])
        worker.submit("new", [box(0, 0, 20, 4)], [box(0, 0, 20, 4)])
        key, result = wait(worker)
        assert key == "new" and result.IT_joined == pytest.approx(rect_J(20, 4), rel=5e-3)
        assert worker.poll() is None
    finally:
        worker.close()


def test_worker_survives_a_dead_process():
    worker = TorsionWorker()
    try:
        worker.submit("a", [box(0, 0, 60, 4)], [box(0, 0, 60, 4)])
        worker.process.terminate()
        key, result = wait(worker)
        assert key == "a" and result.IT_joined is None and result.reasons
        worker.submit("b", [box(0, 0, 60, 4)], [box(0, 0, 60, 4)])
        assert wait(worker)[1].IT_joined == pytest.approx(1226.2, rel=5e-3)
    finally:
        worker.close()


def test_worker_time_limit():
    worker = TorsionWorker(limit=0.0)
    try:
        worker.submit("a", [box(0, 0, 60, 4)], [box(0, 0, 60, 4)])
        key, result = wait(worker)
        assert key == "a" and result.IT_joined is None
    finally:
        worker.close()


def test_self_touching_input_is_refused_cleanly():
    bow = Polygon([(0, 0), (10, 10), (10, 0), (0, 10)])
    r = compute_torsion([bow], [bow])
    assert r.IT_joined is None and r.reasons


@pytest.mark.parametrize("angle", [0, 20, 45, 73.1])
def test_result_does_not_depend_on_rotation(angle):
    base = solve(part("p", "ext_l", h=80, b=60, tw=1, tf=1, r1=1))
    turned = solve(part("p", "ext_l", at(angle=angle), h=80, b=60, tw=1, tf=1, r1=1))
    assert turned.IT_joined == pytest.approx(base.IT_joined, rel=3e-3)
    assert turned.Iw == pytest.approx(base.Iw, rel=0.02)


def test_riveted_stringer_with_hole():
    d = doc(part("a", "ext_l", at(0, 0, 10), h=40, b=40, tw=4, tf=4, r1=4),
            part("s", "rect", on_edge("a", "web_out", "bottom.mid"), b=30, h=3))
    r = compute_torsion(*torsion_solids(resolve(d)))
    assert r.reasons == {} and r.IT_joined > r.IT_separate > 0


def test_box_with_two_cells():
    # uzavřený dvoukomorový nosník proti Bredtovi
    from shapely.geometry import box as b
    body = b(-51, -21, 51, 21).difference(b(-49, -19, -1, 19)).difference(b(1, -19, 49, 19))
    r = compute_torsion([body], [body])
    around, cells = 50 + 50 + 40, 2 * 50 * 40        # ∮ds/t po obvodu a plocha obou komor, t = 2
    assert r.IT_joined == pytest.approx(4 * cells**2 / (2 * around / 2), rel=0.05)   # přepážkou tok neteče


@pytest.mark.parametrize("t, r, gap, angle", [(1.5, 3, 0, 0), (1, 1, 0.003, 17), (2.3, 4, 0, 63), (1.5, 2, 0, 17)])
def test_bent_profile_riveted_on_straps(t, r, gap, angle):
    # ohyb odchází od příložky tečně, mezi nimi zůstává ostrá spára
    d = doc(part("a", "ext_l", at(angle=angle), h=40, b=40, tw=4, tf=4, r1=4),
            part("p1", "rect", on_edge("a", "web_out", "bottom.mid"), b=30, h=3),
            part("p2", "rect", on_edge("p1", "top", "bottom.mid"), b=25, h=2),
            part("p3", "bent_l", on_edge("p2", "top", "flange_out.mid", 0, gap), h=20, b=20, t=t, r=r))
    r = compute_torsion(*torsion_solids(resolve(d)))
    assert r.reasons == {} and r.IT_joined > 3 * r.IT_separate
