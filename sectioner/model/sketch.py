"""Kóty a vazby obrysu: ze zadaných souřadnic najde nejbližší tvar, který je splní."""
from __future__ import annotations

import math
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from functools import cached_property, lru_cache

import numpy as np
from scipy.linalg import lstsq, solve_triangular

from ..geometry.curves import Pt
from ..i18n import tr
from .document import ArcSpec, ModelError, Outline, Rule
from .expr import format_number, is_plain_number
from .shapes import ShapeError

# uzel s vyčíslenými souřadnicemi: jméno, jméno hrany, bod, průchozí bod, rádius, poloosy s natočením
# a řídicí body splinu
ENode = tuple[str, str, Pt, Pt | None, float | None, tuple[float, float, float] | None, tuple[Pt, Pt] | None]
Loops = tuple[tuple[ENode, ...], ...]

DIMENSIONS = {
    "length": "vzdálenost", "dy": "vodorovná vzdálenost", "dz": "svislá vzdálenost", "gap": "kolmá vzdálenost",
    "angle": "úhel", "radius": "rádius",
}
RELATIONS = {
    "horizontal": "vodorovně", "vertical": "svisle", "parallel": "rovnoběžně", "perpendicular": "kolmo",
    "tangent": "tečně", "equal": "stejně", "concentric": "soustředně", "on": "leží na", "fix": "pevný uzel",
}
KINDS = {**DIMENSIONS, **RELATIONS}
TOL = 1e-9           # přesnost řešení vůči velikosti obrysu
SAME_ANGLE, SAME_SIZE = 3e-4, 1e-3   # odchylka v radiánech a mm, při které se vazba v kresbě pozná
HOLD = 1e8           # tuhost, která drží tažený uzel u kurzoru
FLAT_ROW = 1e-6      # menší derivace je šum: půlkružnici rádius na vzepětí nezávisí
CENTER = ".c"


def source_texts() -> list[str]:
    return list(KINDS.values())


@dataclass(frozen=True)
class Given:
    """Vyčíslené zadání. ``free`` jsou uzly.osa a hrany.arc, které řešič smí měnit."""
    loops: Loops
    closed: bool
    free: frozenset[str]
    rules: tuple[tuple[str, str, str, str, float], ...]


class Conflict(ShapeError):
    """Kóty a vazby nejde splnit současně."""


def describe(rule: Rule) -> str:
    """Popis vazby pro uživatele, třeba „vzdálenost: uzel 1, uzel 2“."""
    def name(ref: str) -> str:
        word = ref.removesuffix(CENTER)
        if ref != word:
            return tr("střed hrany {n}", n=word[1:])
        return tr("uzel {n}", n=word[1:]) if word[:1] == "n" else tr("hrana {n}", n=word[1:])
    refs = ", ".join(name(r) for r in (rule.a, rule.b) if r)
    return f"{tr(KINDS[rule.kind])}: {refs}"


def given(outline: Outline, loops: Loops, number: Callable[[str], float]) -> Given:
    free = set()
    for loop in outline.loops:
        for n in loop:
            free |= {f"{n.id}.{axis}" for axis, text in (("y", n.y), ("z", n.z)) if is_plain_number(text)}
            if n.arc and n.arc.via and all(map(is_plain_number, n.arc.via)):
                free.add(f"{n.id}.arc")
            for k in (0, 2):
                if n.arc and n.arc.bez and all(map(is_plain_number, n.arc.bez[k:k + 2])):
                    free.add(f"{n.id}.bez{k // 2 + 1}")
    rules = tuple((r.id, r.kind, r.a, r.b, number(r.value) if r.kind in DIMENSIONS else 0.0)
                  for r in outline.rules)
    return Given(loops, outline.closed, frozenset(free), rules)


def _bulge(p: Pt, via: Pt, q: Pt) -> float:
    """Tangens čtvrtiny středového úhlu oblouku; kladný zatáčí doleva."""
    a, b = math.atan2(via[1] - p[1], via[0] - p[0]), math.atan2(q[1] - via[1], q[0] - via[0])
    # změna směru tětiv v průchozím bodě je polovina středového úhlu
    return math.tan(math.remainder(b - a, 2 * math.pi) / 2)


class Sketch:
    """Neznámé obrysu a rovnice jeho vazeb. ``x`` jsou souřadnice uzlů a vzepětí oblouků, vše v mm."""

    def __init__(self, g: Given, held: str | None = None):
        self.g = g
        self.at: dict[str, int] = {}                      # uzel → pořadí jeho první souřadnice
        self.arc: dict[str, int] = {}                     # uzel → pořadí vzepětí oblouku, který do něj vede
        self.node: dict[str, ENode] = {}
        self.edges: dict[str, tuple[str, str]] = {}       # hrana → uzly, ze kterého a do kterého vede
        x: list[float] = []
        for loop in g.loops:
            for i, n in enumerate(loop):
                self.node[n[0]], self.at[n[0]] = n, len(x)
                x += n[2]
                if g.closed or i + 1 < len(loop):
                    self.edges[n[1]] = n[0], loop[(i + 1) % len(loop)][0]
        spots = np.array(x).reshape(-1, 2)
        self.size = max(float(np.ptp(spots, axis=0).max()), 1e-6) if len(spots) else 1.0
        self.chord: dict[str, float] = {}
        for a, b in self.edges.values():
            n = self.node[b]
            if n[3] is not None:
                p, q = self.node[a][2], n[2]
                self.arc[b], self.chord[b] = len(x), max(math.dist(p, q), 1e-9)
                x.append(_bulge(p, n[3], q) * self.chord[b] / 2)
        self.x0 = np.array(x)
        self.free = np.zeros(len(x), bool)
        for name, i in self.at.items():
            self.free[i], self.free[i + 1] = f"{name}.y" in g.free, f"{name}.z" in g.free
        for name, i in self.arc.items():
            self.free[i] = f"{name}.arc" in g.free
        fixed = [r[2] for r in g.rules if r[1] == "fix"]
        for name in fixed:
            if name in self.at:
                self.free[self.at[name]:self.at[name] + 2] = False
        spots = [i + j for i in self.at.values() for j in (0, 1)]
        if spots and self.free[spots].all():     # nic obrys nedrží na místě, stojí tedy jeho první uzel
            self.free[:2] = False
        self.held = held
        if held:
            self._only_linked(held)

    def _only_linked(self, held: str) -> None:
        """Tažený uzel hýbe jen tím, co je s ním spojené vazbami."""
        if self.at[held] == 0:                   # první uzel se táhne taky
            self.free[0], self.free[1] = f"{held}.y" in self.g.free, f"{held}.z" in self.g.free
        groups = [set(self._unknowns(r[2], r[3])) for r in self.g.rules]
        linked, grown = {self.at[held], self.at[held] + 1}, True
        while grown:
            grown = False
            for group in groups:
                if group & linked and not group <= linked:
                    linked |= group
                    grown = True
        for i in range(len(self.free)):
            self.free[i] &= i in linked

    @cached_property
    def give(self) -> np.ndarray:
        """Poddajnost obrysu. Hrany se chovají jako pružiny, krátké jsou tužší: při změně kóty se natáhne to,
        co musí, a oblouky a celé zbylé kusy se jen posunou."""
        n = len(self.x0)
        stiff = np.diag(np.full(n, 1e-3))
        for a, b in self.edges.values():
            i, k = self.at[a], self.at[b]
            force = self.size / max(self.span_of(a, b), 1e-3 * self.size)
            if b in self.arc:                    # rádius bez kóty se nemá měnit, když se natahuje úsečka
                force *= 30
                stiff[self.arc[b], self.arc[b]] += 4 * force
            for j in (0, 1):
                stiff[i + j, i + j] += force
                stiff[k + j, k + j] += force
                stiff[i + j, k + j] -= force
                stiff[k + j, i + j] -= force
        if self.held in self.at:
            i = self.at[self.held]
            stiff[[i, i + 1], [i, i + 1]] += HOLD          # tažený uzel ustoupí, jen když ostatní nemůžou
        free = np.nonzero(self.free)[0]
        out = np.zeros((n, len(free)))
        if len(free):
            lower = np.linalg.cholesky(stiff[np.ix_(free, free)])
            out[free] = solve_triangular(lower, np.eye(len(free)), lower=True).T
        return out

    def span_of(self, a: str, b: str) -> float:
        return math.dist(self.node[a][2], self.node[b][2])

    # ── tvar ────────────────────────────────────────────────────────────────

    def is_line(self, edge: str) -> bool:
        return edge in self.edges and all(v is None for v in self.node[self.edges[edge][1]][3:])

    def is_arc(self, edge: str) -> bool:
        if edge not in self.edges:
            return False
        n = self.node[self.edges[edge][1]]
        return n[3] is not None or n[4] is not None

    def is_point(self, name: str) -> bool:
        return name in self.at or name.endswith(CENTER) and self.is_arc(name.removesuffix(CENTER))

    def bulge(self, edge: str, x: np.ndarray) -> float:
        a, b = self.edges[edge]
        if b in self.arc:
            return x[self.arc[b]] * 2 / self.chord[b]
        r = self.node[b][4]
        if r is None:
            return 0.0
        half = math.dist(self.point(a, x), self.point(b, x)) / 2
        return math.copysign(math.tan(math.asin(min(half / max(abs(r), 1e-12), 1.0)) / 2), r)

    def point(self, name: str, x: np.ndarray) -> Pt:
        if name in self.at:
            i = self.at[name]
            return float(x[i]), float(x[i + 1])
        edge = name.removesuffix(CENTER)
        a, b = self.edges[edge]
        (py, pz), (qy, qz), k = self.point(a, x), self.point(b, x), self.bulge(edge, x)
        k = k if abs(k) > 1e-12 else 1e-12
        up = (1 - k * k) / (4 * k)               # vzdálenost středu od tětivy v jejích délkách, doleva
        return (py + qy) / 2 - (qz - pz) * up, (pz + qz) / 2 + (qy - py) * up

    def radius(self, edge: str, x: np.ndarray) -> float:
        a, b = self.edges[edge]
        k = max(abs(self.bulge(edge, x)), 1e-12)
        return math.dist(self.point(a, x), self.point(b, x)) * (1 + k * k) / (4 * k)

    def direction(self, edge: str, x: np.ndarray, end: str = "") -> float:
        """Směr hrany při kreslení, u oblouku a splinu ve svém uzlu ``end``."""
        a, b = self.edges[edge]
        p, q = self.point(a, x), self.point(b, x)
        bez = self.node[b][6]
        if bez is not None:
            node, k = (a, 0) if end == a else (b, 1)
            spot, home, now = bez[k], self.node[node][2], self.point(node, x)
            if f"{b}.bez{k + 1}" in self.g.free:  # řídicí bod jede se svým uzlem
                spot = spot[0] + now[0] - home[0], spot[1] + now[1] - home[1]
            d = (spot[0] - now[0], spot[1] - now[1]) if k == 0 else (now[0] - spot[0], now[1] - spot[1])
            return math.atan2(d[1], d[0])
        chord = math.atan2(q[1] - p[1], q[0] - p[0])
        turn = 2 * math.atan(self.bulge(edge, x))
        return chord + turn if end == b else chord - turn if end == a else chord

    def span(self, edge: str, x: np.ndarray) -> float:
        a, b = self.edges[edge]
        return math.dist(self.point(a, x), self.point(b, x))

    def offset(self, name: str, edge: str, x: np.ndarray) -> float:
        """Vzdálenost bodu od přímky, vlevo od ní kladná."""
        p, (a, b) = self.point(name, x), (self.point(e, x) for e in self.edges[edge])
        dy, dz = b[0] - a[0], b[1] - a[1]
        return ((p[1] - a[1]) * dy - (p[0] - a[0]) * dz) / max(math.hypot(dy, dz), 1e-12)

    def corner(self, a: str, b: str) -> str | None:
        """Společný uzel dvou hran."""
        shared = [n for n in self.edges[a] if n in self.edges[b]]
        return shared[0] if shared else None

    def between(self, a: str, b: str, x: np.ndarray) -> float:
        """Orientovaný úhel dvou úseček: ve společném uzlu mezi rameny, jinak mezi směry kreslení."""
        if not b:
            return math.remainder(self.direction(a, x), math.pi)
        spot, turn = self.corner(a, b), self.direction(b, x) - self.direction(a, x)
        if spot and (self.edges[a][0] == spot) != (self.edges[b][0] == spot):
            turn += math.pi
        return math.remainder(turn, 2 * math.pi)

    # ── vazby ───────────────────────────────────────────────────────────────

    def fault(self, kind: str, a: str, b: str) -> str | None:
        """Proč vazba na zadané prvky nejde dát."""
        line, arc, point = self.is_line, self.is_arc, self.is_point
        fine = {
            "length": lambda: point(a) and point(b) and a != b,
            "gap": lambda: point(a) and line(b) and a not in self.edges[b],
            "angle": lambda: line(a) and (not b or line(b) and a != b),
            "radius": lambda: arc(a) and not b,
            "horizontal": lambda: line(a) and not b or point(a) and point(b) and a != b,
            "parallel": lambda: line(a) and line(b) and a != b,
            "tangent": lambda: a in self.edges and b in self.edges and a != b and self.corner(a, b) is not None
            and not (line(a) and line(b)) and all(self.node[self.edges[e][1]][5] is None for e in (a, b)),
            "equal": lambda: a != b and (line(a) and line(b) or arc(a) and arc(b)),
            "concentric": lambda: arc(a) and arc(b) and a != b,
            "on": lambda: point(a) and (line(b) or arc(b)) and a not in self.edges[b] and a != b + CENTER,
            "fix": lambda: a in self.at and not b,
        }
        same = {"dy": "length", "dz": "length", "vertical": "horizontal", "perpendicular": "parallel"}
        need = {
            "length": tr("Vyberte dva uzly nebo středy oblouků."),
            "gap": tr("Vyberte uzel nebo střed a úsečku, která jím neprochází."),
            "angle": tr("Vyberte jednu nebo dvě úsečky."), "radius": tr("Vyberte oblouk."),
            "horizontal": tr("Vyberte úsečku nebo dva uzly."), "parallel": tr("Vyberte dvě úsečky."),
            "tangent": tr("Vyberte dvě hrany se společným uzlem, aspoň jednu zakřivenou."),
            "equal": tr("Vyberte dvě úsečky nebo dva oblouky."), "concentric": tr("Vyberte dva oblouky."),
            "on": tr("Vyberte uzel a hranu, která jím neprochází."), "fix": tr("Vyberte uzel."),
        }
        key = same.get(kind, kind)
        return None if fine[key]() else need[key]

    def measure(self, kind: str, a: str, b: str, x: np.ndarray | None = None) -> float:
        """Hodnota kóty v daném tvaru."""
        x = self.x0 if x is None else x
        if kind == "radius":
            return self.radius(a, x)
        if kind == "gap":
            return abs(self.offset(a, b, x))
        if kind == "angle":
            turn = math.degrees(self.between(a, b, x))
            return abs(turn) if b else turn
        p, q = self.point(a, x), self.point(b, x)
        return {"length": math.dist(p, q), "dy": q[0] - p[0], "dz": q[1] - p[1]}[kind]

    def equation(self, kind: str, a: str, b: str, value: float) -> Callable[[np.ndarray], tuple[float, ...]]:
        """Odchylka vazby v mm. Strana a smysl úhlu zůstanou jako ve výchozím tvaru."""
        point, x0 = self.point, self.x0
        if kind in ("length", "dy", "dz", "radius"):
            return lambda x: (self.measure(kind, a, b, x) - value,)
        if kind == "gap":
            side = -1.0 if self.offset(a, b, x0) < 0 else 1.0
            return lambda x: (side * self.offset(a, b, x) - value,)
        if kind in ("horizontal", "vertical"):
            axis = 1 if kind == "horizontal" else 0
            p, q = (a, b) if b else self.edges[a]
            return lambda x: (point(q, x)[axis] - point(p, x)[axis],)
        if kind == "angle":
            side = -1.0 if b and self.between(a, b, x0) < 0 else 1.0
            reach = min(self.span(e, x0) for e in (a, b) if e)
            goal, period = math.radians(value) * side, 2 * math.pi if b else math.pi
            return lambda x: (math.remainder(self.between(a, b, x) - goal, period) * reach,)
        if kind in ("parallel", "perpendicular", "tangent"):
            spot = self.corner(a, b) or "" if kind == "tangent" else ""
            reach = min(max(self.span(e, x0), 1e-3 * self.size) for e in (a, b))
            goal = math.pi / 2 if kind == "perpendicular" else 0.0
            return lambda x: (math.remainder(self.direction(b, x, spot) - self.direction(a, x, spot) - goal,
                                             math.pi) * reach,)
        if kind == "equal":
            size = self.radius if self.is_arc(a) else self.span
            return lambda x: (size(a, x) - size(b, x),)
        if kind == "concentric":
            def apart(x: np.ndarray) -> tuple[float, ...]:
                p, q = point(a + CENTER, x), point(b + CENTER, x)
                return p[0] - q[0], p[1] - q[1]
            return apart
        if kind == "on":
            if self.is_line(b):
                return lambda x: (self.offset(a, b, x),)
            return lambda x: (math.dist(point(a, x), point(b + CENTER, x)) - self.radius(b, x),)
        return lambda x: ()                      # pevný uzel nemá rovnici, jeho souřadnice se neřeší

    def touched(self, *refs: str) -> list[int]:
        """Volné neznámé, na kterých vazba závisí."""
        return [i for i in self._unknowns(*refs) if self.free[i]]

    def _unknowns(self, *refs: str) -> list[int]:
        out: set[int] = set()
        for ref in refs:
            edge = ref.removesuffix(CENTER)
            nodes = self.edges[edge] if edge in self.edges else (ref,) if ref in self.at else ()
            for n in nodes:
                out |= {self.at[n], self.at[n] + 1}
            if edge in self.edges and nodes[1] in self.arc:
                out.add(self.arc[nodes[1]])
        return sorted(out)

    def gradient(self, equation: Callable, refs: Iterable[str], x: np.ndarray, count: int) -> np.ndarray:
        refs = [r for r in refs if r]
        near = [self.span(e, x) for e in (r.removesuffix(CENTER) for r in refs) if e in self.edges]
        if len(refs) == 2 and all(map(self.is_point, refs)):
            near.append(math.dist(self.point(refs[0], x), self.point(refs[1], x)))
        rows, h = np.zeros((count, len(x))), 1e-3 * max(min(near, default=self.size), 1e-4 * self.size)
        for i in self.touched(*refs):
            # čtyřbodový vzorec: hrubá derivace by přes poddajnost celého obrysu posouvala uzly o mikrometry
            for k, w in ((1, 8.0), (-1, -8.0), (2, -1.0), (-2, 1.0)):
                y = x.copy()
                y[i] += k * h
                rows[:, i] += w * np.array(equation(y))
        return rows / (12 * h)


class _System:
    """Soustava rovnic vybraných vazeb."""

    def __init__(self, sketch: Sketch, rules: Iterable[tuple[str, str, str, str, float]]):
        self.sketch = sketch
        self.rows = [(sketch.equation(kind, a, b, v), (a, b)) for _, kind, a, b, v in rules]
        self.counts = [len(eq(sketch.x0)) for eq, _ in self.rows]

    def residual(self, x: np.ndarray) -> np.ndarray:
        return np.array([v for eq, _ in self.rows for v in eq(x)])

    def matrix(self, x: np.ndarray) -> np.ndarray:
        rows = [self.sketch.gradient(eq, refs, x, n) for (eq, refs), n in zip(self.rows, self.counts, strict=True)]
        return np.concatenate(rows) if rows else np.zeros((0, len(x)))

    def solve(self) -> np.ndarray | None:
        """Nejbližší řešení. Velkou změnu projde po krocích, aby obrys nepřeskočil do jiného tvaru."""
        x0, tol = self.sketch.x0, TOL * max(self.sketch.size, 1.0)
        start = self.residual(x0)
        if not len(start) or np.abs(start).max() < tol:
            return x0
        first = 1 if np.abs(start).max() < 0.05 * self.sketch.size else 6
        for steps in (first, 40):
            x: np.ndarray | None = x0
            for k in range(1, steps + 1):
                x = self._newton(x, start * (1 - k / steps), tol)
                if x is None:
                    break
            if x is not None:
                return x
        return None

    def drag(self, target: Pt) -> np.ndarray | None:
        """Posune tažený uzel co nejblíž k cíli, aniž by se kterákoli vazba porušila."""
        sketch, tol = self.sketch, TOL * max(self.sketch.size, 1.0)
        x, zero = self.solve(), np.zeros(sum(self.counts))
        i, give = sketch.at[sketch.held], sketch.give
        pull = give @ give[i:i + 2].T * HOLD
        for _ in range(30):
            if x is None:
                return None
            wish = pull @ (np.array(target) - x[i:i + 2])
            if len(zero):
                rows = self.matrix(x)
                wish -= give @ lstsq(rows @ give, rows @ wish, cond=1e-9, lapack_driver="gelsy")[0]
            longest = np.abs(wish).max()
            if longest < 1e-7 * sketch.size:
                return x
            k, after = min(1.0, 0.1 * sketch.size / longest), None
            while k > 1e-3 and after is None:
                after = self._newton(x + k * wish, zero, tol) if len(zero) else x + k * wish
                k /= 2
            if after is None:
                return x
            x = after
        return x

    def _newton(self, x: np.ndarray, goal: np.ndarray, tol: float) -> np.ndarray | None:
        give = self.sketch.give
        r = self.residual(x) - goal
        for _ in range(40):
            size = np.abs(r).max()
            if size < tol:
                return x
            step = -give @ lstsq(self.matrix(x) @ give, r, cond=1e-9, lapack_driver="gelsy")[0]
            longest = np.abs(step).max()
            if not longest > 0:
                return None
            k = min(1.0, 0.5 * self.sketch.size / longest)
            while k > 1e-4:
                y = x + k * step
                after = self.residual(y) - goal
                if np.linalg.norm(after) < (1 - 0.1 * k) * np.linalg.norm(r):
                    break
                k /= 2
            else:
                return None
            x, r = y, after
        return None


def _rebuilt(sketch: Sketch, x: np.ndarray) -> Loops:
    """Uzly s vyřešenými souřadnicemi; oblouk dostane průchozí bod uprostřed, řídicí body jedou s uzlem."""
    before: dict[str, str] = {b: e for e, (_, b) in sketch.edges.items()}
    loops = []
    for loop in sketch.g.loops:
        row = []
        for n in loop:
            name, edge, home, via, r, ell, bez = n
            now, into = sketch.point(name, x), before.get(name)
            if via is not None and into and f"{name}.arc" in sketch.g.free:
                (py, pz), k = sketch.point(sketch.edges[into][0], x), sketch.bulge(into, x)
                via = (py + now[0]) / 2 + (now[1] - pz) * k / 2, (pz + now[1]) / 2 - (now[0] - py) * k / 2
            if bez is not None and into:
                ends = [(sketch.edges[into][0], bez[0]), (name, bez[1])]
                moved = []
                for k, (owner, spot) in enumerate(ends, 1):
                    old, new = sketch.node[owner][2], sketch.point(owner, x)
                    fixed = f"{name}.bez{k}" not in sketch.g.free
                    moved.append(spot if fixed else (spot[0] + new[0] - old[0], spot[1] + new[1] - old[1]))
                bez = moved[0], moved[1]
            row.append((name, edge, now, via, r, ell, bez))
        loops.append(tuple(row))
    return tuple(loops)


@lru_cache(maxsize=256)
def solved(g: Given, held: str | None = None, target: Pt = (0.0, 0.0)) -> Loops:
    """Uzly obrysu, které splní všechny kóty a vazby. Uzel ``held`` se přitáhne k ``target``."""
    sketch = Sketch(g, held)
    for rule_id, kind, a, b, value in g.rules:
        why = sketch.fault(kind, a, b)
        if not why and kind in DIMENSIONS:
            why = _bad_value(kind, b, value)
        if why:
            raise ShapeError(f"{describe(Rule(rule_id, kind, a, b))}. {why}")
    system = _System(sketch, g.rules)
    x = system.drag(target) if held else system.solve()
    if x is None:
        raise Conflict(tr("Kóty a vazby nejde splnit současně. Ostatním odporuje {rule}.",
                          rule=describe(_culprit(sketch, g.rules))))
    return g.loops if x is sketch.x0 else _rebuilt(sketch, x)


def _bad_value(kind: str, b: str, value: float) -> str | None:
    if kind in ("length", "radius") and value <= 0:
        return tr("Hodnota musí být větší než nula.")
    if kind == "gap" and value < 0:
        return tr("Hodnota nesmí být záporná.")
    if kind == "angle" and not (0 <= value <= 180 if b else -90 <= value <= 90):
        return tr("Úhel dvou úseček je od 0 do 180°, úsečky a vodorovné osy od −90 do 90°.")
    return None


def _culprit(sketch: Sketch, rules: tuple[tuple[str, str, str, str, float], ...]) -> Rule:
    """První vazba, se kterou už předchozí splnit nejdou."""
    low, high = 0, len(rules)                    # s low prvními to jde, s high ne
    while high - low > 1:
        middle = (low + high) // 2
        if _System(sketch, rules[:middle]).solve() is None:
            high = middle
        else:
            low = middle
    return Rule(*rules[high - 1][:4])


# ── úpravy ──────────────────────────────────────────────────────────────────

def _clean(value: float) -> str:
    return format_number(round(value, 6))


def settle(outline: Outline, loops: Loops) -> None:
    """Zapíše vyřešené souřadnice do obrysu. Výrazy a rozdíly pod přesností zápisu nechá být."""
    def put(text: str, value: float) -> str:
        if not is_plain_number(text) or abs(float(text.replace(",", ".")) - value) <= 2e-6:
            return text
        return _clean(value)
    for loop, row in zip(outline.loops, loops, strict=True):
        for node, (_, _, (y, z), via, _, _, bez) in zip(loop, row, strict=True):
            node.y, node.z = put(node.y, y), put(node.z, z)
            if node.arc and node.arc.via and via:
                node.arc = ArcSpec(via=(put(node.arc.via[0], via[0]), put(node.arc.via[1], via[1])))
            if node.arc and node.arc.bez and bez:
                flat = (*bez[0], *bez[1])
                node.arc = ArcSpec(bez=tuple(map(put, node.arc.bez, flat)))      # type: ignore[arg-type]


def prune(outline: Outline, changed: Iterable[str] = ()) -> None:
    """Zahodí vazby na prvky, které už v obrysu nejsou nebo změnily druh, a na hrany ``changed``."""
    if not outline.rules:
        return
    lost = set(changed)
    loops: list[tuple[ENode, ...]] = []
    for loop in outline.loops:                   # stačí druhy hran, na souřadnicích nezáleží
        loops.append(tuple((n.id, n.edge, (float(i), i % 2), (i - 0.5, 9.0) if n.arc and n.arc.via else None,
                            1.0 if n.arc and n.arc.r is not None else None,
                            (1.0, 1.0, 0.0) if n.arc and n.arc.ell else None,
                            ((0.0, 0.0), (1.0, 1.0)) if n.arc and n.arc.bez else None)
                           for i, n in enumerate(loop)))
    sketch = Sketch(Given(tuple(loops), outline.closed, frozenset(), ()))
    outline.rules = [r for r in outline.rules
                     if not {r.a.removesuffix(CENTER), r.b.removesuffix(CENTER)} & lost
                     and all(ref in sketch.edges or sketch.is_point(ref) for ref in (r.a, r.b) if ref)
                     and sketch.fault(r.kind, r.a, r.b) is None]


def new_id(outline: Outline) -> str:
    used = {r.id for r in outline.rules}
    return next(f"k{i}" for i in range(1, len(used) + 2) if f"k{i}" not in used)


def dimension_kind(sketch: Sketch, refs: list[str]) -> tuple[str, str, str]:
    """Kóta, kterou výběr nejspíš znamená."""
    points = [r for r in refs if sketch.is_point(r)]
    lines = [r for r in refs if sketch.is_line(r)]
    arcs = [r for r in refs if sketch.is_arc(r)]
    if len(refs) == 1 and arcs:
        return "radius", arcs[0], ""
    if len(refs) == 1 and lines:
        return "length", *sketch.edges[lines[0]]
    if len(refs) == 2 and len(points) + len(arcs) == 2:          # od oblouku se měří k jeho středu
        a, b = (r if r in points else r + CENTER for r in refs)
        return "length", a, b
    if len(refs) == 2 and len(lines) == 1:
        other = next(r for r in refs if r not in lines)
        return "gap", other if other in points else other + CENTER, lines[0]
    if len(refs) == 2 and len(lines) == 2:
        a, b = lines
        turn = math.remainder(sketch.between(a, b, sketch.x0), math.pi)
        if abs(turn) < SAME_ANGLE and not sketch.corner(a, b):
            return "gap", sketch.edges[b][0], a
        return "angle", a, b
    raise ModelError(tr("Vyberte jednu hranu, dva uzly, uzel a úsečku nebo dvě úsečky."))


def _loosen(outline: Outline, sketch: Sketch, refs: Iterable[str]) -> None:
    """Oblouk zadaný rádiusem změní na volný s kótou rádiusu, aby na něj šly dát vazby."""
    for ref in refs:
        edge = ref.removesuffix(CENTER)
        if edge not in sketch.edges:
            continue
        into = sketch.edges[edge][1]
        node = next(n for loop in outline.loops for n in loop if n.id == into)
        if not node.arc or node.arc.r is None:
            continue
        x, k = sketch.x0, sketch.bulge(edge, sketch.x0)
        (py, pz), (qy, qz) = (sketch.point(n, x) for n in sketch.edges[edge])
        r = node.arc.r
        size = r if k > 0 else r.strip()[1:] if is_plain_number(r) else f"-({r})"
        middle = (py + qy) / 2 + (qz - pz) * k / 2, (pz + qz) / 2 - (qy - py) * k / 2
        node.arc = ArcSpec(via=(_clean(middle[0]), _clean(middle[1])))
        outline.rules.append(Rule(new_id(outline), "radius", edge, "", size))


def add_rule(outline: Outline, evaluated: Callable[[Outline], Given], kind: str, refs: list[str],
             value: str | None = None) -> Rule:
    """Přidá vazbu nebo kótu; ``kind`` „dimension“ zvolí kótu podle výběru.

    Kóta bez hodnoty dostane naměřenou. Co odporuje ostatním nebo z nich už plyne, odmítne.
    """
    sketch = Sketch(evaluated(outline))
    if kind == "dimension":
        kind, a, b = dimension_kind(sketch, refs)
    elif kind in ("dy", "dz") and len(refs) == 1 and sketch.is_line(refs[0]):
        a, b = sketch.edges[refs[0]]
    else:
        a, b = (*refs, "", "")[:2]
        if kind in ("gap", "on") and sketch.is_point(b) and not sketch.is_point(a):
            a, b = b, a
        if len(refs) > 2:
            a = "?"                              # vazba je nejvýš mezi dvěma prvky
    why = sketch.fault(kind, a, b)
    if why:
        raise ModelError(why)
    if kind in ("dy", "dz") and sketch.measure(kind, a, b) < 0:
        a, b = b, a
    before = len(outline.rules)
    _loosen(outline, sketch, (a, b))
    if kind == "radius" and len(outline.rules) > before:         # oblouk zadaný rádiusem kótu právě dostal
        rule = outline.rules[-1]
        rule.value = value or rule.value
        solved(evaluated(outline))
        return rule
    if kind in DIMENSIONS and value is None:
        value = _clean(sketch.measure(kind, a, b))
    rule = Rule(new_id(outline), kind, a, b, value or "")
    base = freedom(evaluated(outline))
    outline.rules.append(rule)
    g = evaluated(outline)
    loops = solved(g)
    fixed = kind == "fix" and [r.a for r in outline.rules if r.kind == kind].count(a) < 2
    if not fixed and freedom(Given(loops, g.closed, g.free, g.rules)) >= base:
        raise ModelError(tr("{rule} už plyne z ostatních kót a vazeb.", rule=describe(rule).capitalize()))
    return rule


def _rank(rows: np.ndarray) -> int:
    sizes = np.linalg.norm(rows, axis=1)
    rows = rows[sizes > FLAT_ROW] / sizes[sizes > FLAT_ROW, None]
    return int(np.linalg.matrix_rank(rows, tol=1e-6)) if len(rows) else 0


@lru_cache(maxsize=64)
def freedom(g: Given) -> int:
    """Kolik neznámých zbývá volných, když první uzel stojí."""
    sketch = Sketch(g)
    return int(sketch.free.sum()) - _rank(_System(sketch, g.rules).matrix(sketch.x0))


def find_rules(outline: Outline, evaluated: Callable[[Outline], Given]) -> int:
    """Doplní vazby, které kresba už splňuje: vodorovné, svislé, tečné, soustředné, rovnoběžné, kolmé a stejné
    rádiusy. Vynechá ty, které plynou z ostatních. Vrátí jejich počet."""
    sketch = Sketch(evaluated(outline))
    curved = [e for e in sketch.edges if sketch.node[sketch.edges[e][1]][4] is not None]
    _loosen(outline, sketch, curved)
    sketch = Sketch(evaluated(outline))
    x = sketch.x0
    lines = [e for e in sketch.edges if sketch.is_line(e)]
    arcs = [e for e in sketch.edges if sketch.is_arc(e)]
    wanted: list[tuple[str, str, str]] = []
    slanted: list[str] = []
    for e in lines:
        turn = math.remainder(sketch.direction(e, x), math.pi)
        if abs(turn) < SAME_ANGLE:
            wanted.append(("horizontal", e, ""))
        elif abs(abs(turn) - math.pi / 2) < SAME_ANGLE:
            wanted.append(("vertical", e, ""))
        else:
            slanted.append(e)
    for a, (_, end) in sketch.edges.items():
        for b, (start, _) in sketch.edges.items():
            if end == start and a != b and sketch.fault("tangent", a, b) is None:
                turn = sketch.direction(b, x, end) - sketch.direction(a, x, end)
                if abs(math.remainder(turn, 2 * math.pi)) < 10 * SAME_ANGLE:
                    wanted.append(("tangent", a, b))
    for i, b in enumerate(arcs):
        for a in arcs[:i]:
            if math.dist(sketch.point(a + CENTER, x), sketch.point(b + CENTER, x)) < SAME_SIZE:
                wanted.append(("concentric", a, b))
                break
    for i, b in enumerate(arcs):
        for a in arcs[:i]:
            if abs(sketch.radius(a, x) - sketch.radius(b, x)) < SAME_SIZE:
                wanted.append(("equal", a, b))
                break
    for i, b in enumerate(slanted):
        for a in slanted[:i]:
            turn = math.remainder(sketch.direction(b, x) - sketch.direction(a, x), math.pi)
            kind = "parallel" if abs(turn) < SAME_ANGLE else \
                "perpendicular" if abs(abs(turn) - math.pi / 2) < SAME_ANGLE else ""
            if kind:
                wanted.append((kind, a, b))
                break
    basis = _Basis(_System(sketch, evaluated(outline).rules).matrix(x))
    added = 0
    for kind, a, b in wanted:
        eq = sketch.equation(kind, a, b, 0.0)
        if basis.grows(sketch.gradient(eq, (a, b), x, len(eq(x)))):
            outline.rules.append(Rule(new_id(outline), kind, a, b))
            added += 1
    solved(evaluated(outline))
    return added


class _Basis:
    """Kolmá báze řádků; pozná, jestli nový řádek přináší něco nového."""

    def __init__(self, rows: np.ndarray):
        self.rows = np.zeros((0, rows.shape[1]))
        for row in rows:
            self.grows(row[None])

    def grows(self, rows: np.ndarray) -> bool:
        fresh = False
        for row in rows:
            size = np.linalg.norm(row)
            if size < FLAT_ROW:
                continue
            rest = row / size
            for _ in range(2):                   # podruhé kvůli zaokrouhlení
                rest = rest - self.rows.T @ (self.rows @ rest)
            left = np.linalg.norm(rest)
            if left > 1e-5:
                self.rows, fresh = np.vstack((self.rows, rest / left)), True
        return fresh


