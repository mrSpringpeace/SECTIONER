"""Zkušební modely pro Nastran a Abaqus a jejich ruční součet."""
import math


class Barrel:
    """Úsek trupu podél osy X: potah, podélníky Z ze skořepin, přepážky a podlahový nosník z prutů."""
    R, SKIN, WEB, FRAME = 1000.0, 1.2, 1.6, 2.0
    N, STATIONS = 48, (0.0, 250.0, 500.0, 750.0, 1000.0)

    def __init__(self):
        self.nodes: dict[int, tuple[float, float, float]] = {}
        self.quads: list[tuple[int, int, int, int, int]] = []       # vlastnost a čtyři uzly
        self.bars: list[tuple[int, int]] = []
        n = self.N
        for s, x in enumerate(self.STATIONS):
            for i in range(n):
                for k, (y, z) in enumerate(self.ring(i)):
                    self.nodes[1000 * (s + 1) + 10 * i + k] = (x, y, z)
            for k, y in enumerate((-300.0, 300.0)):
                self.nodes[90000 + 10 * s + k] = (x, y, -200.0)
        for s in range(len(self.STATIONS) - 1):
            a, b = 1000 * (s + 1), 1000 * (s + 2)
            for i in range(n):
                j = (i + 1) % n
                self.quads.append((101, a + 10 * i, b + 10 * i, b + 10 * j, a + 10 * j))
                if i % 4 == 0:
                    for k in (0, 1, 2):
                        self.quads.append((102, a + 10 * i + k, b + 10 * i + k, b + 10 * i + k + 1,
                                           a + 10 * i + k + 1))
            self.bars += [(90000 + 10 * s + k, 90010 + 10 * s + k) for k in (0, 1)]
        for s in range(len(self.STATIONS)):                          # přepážka leží v rovině řezu
            a = 1000 * (s + 1)
            for i in range(0, n, 4):
                self.quads.append((103, a + 10 * i, a + 10 * i + 1, a + 10 * ((i + 1) % n), a + 10 * i + 2))

    def ring(self, i):
        """Uzel potahu a tři uzly podélníku pod ním."""
        t = 2 * math.pi * i / self.N
        y, z, c, s = self.R * math.sin(t), self.R * math.cos(t), math.cos(t), math.sin(t)
        points = [(y, z)]
        for deep, side in ((25, 0), (25, 15), (20, 15)):
            points.append((y - deep * s + side * c, z - deep * c - side * s))
        return points

    def strips(self):
        """Proříznuté skořepiny: konce v rovině řezu a tloušťka."""
        out = []
        for i in range(self.N):
            out.append((self.ring(i)[0], self.ring((i + 1) % self.N)[0], self.SKIN))
            if i % 4 == 0:
                p = self.ring(i)
                out += [(p[k], p[k + 1], self.WEB) for k in range(3)]
        return out

    BEAM = (60.0, 40.0, 40.0, 3.0, 4.0, 4.0)     # průřez I podlahového nosníku

    def nastran(self):
        rows = ["SOL 101", "CEND", "BEGIN BULK", "$HMNAME PROP                101\"Skin\"",
                f"PSHELL,101,1,{self.SKIN},1,,1", f"PSHELL,102,1,{self.WEB},1,,1", "$ Femap Property 103 : Frame",
                f"PSHELL  103     1       {self.FRAME:<8}1               1",
                "PBARL,104,1,,I", "," + ",".join(map(str, self.BEAM)), "MAT1,1,72000.,,0.33"]
        rows += [f"GRID    {n:<8}        {x:<8.2f}{y:<8.3f}{z:<8.3f}" if n % 2 and min(y, z) > -999 else
                 f"GRID*   {n:<16}{'':16}{x:<16.8f}{y:<16.9f}\n*       {z:<16.9f}"
                 for n, (x, y, z) in self.nodes.items()]
        rows += ["CQUAD4  " + "".join(f"{v:<8}" for v in (e, *quad)) for e, quad in enumerate(self.quads, 1)]
        rows += [f"CBAR,{e},104,{a},{b},0.,0.,1." for e, (a, b) in enumerate(self.bars, 50001)]
        return "\n".join([*rows, "ENDDATA", "nesmysl"]) + "\n"

    def abaqus(self):
        h, b1, b2, tw, t1, t2 = self.BEAM
        rows = ["*HEADING", "** poznámka", "*PART, NAME=Barrel", "*NODE"]
        rows += [f"{n}, {x}, {y!r}, {z!r}" for n, (x, y, z) in self.nodes.items()]
        for pid, name in ((101, "Skin"), (102, "Stringer"), (103, "Frame")):
            rows.append(f"*ELEMENT, TYPE=S4R, ELSET={name}")
            rows += [f"{e}, {a}, {b}, {c}, {d}" for e, (p, a, b, c, d) in enumerate(self.quads, 1) if p == pid]
        rows.append("*Element, type=B31, elset=Floor")
        rows += [f"{e}, {a}, {b}" for e, (a, b) in enumerate(self.bars, 50001)]
        rows += [f"*SHELL SECTION, ELSET=SKIN, MATERIAL=AL\n{self.SKIN}, 5",
                 f"*SHELL SECTION, ELSET=STRINGER, MATERIAL=AL\n{self.WEB}, 5",
                 f"*SHELL SECTION, ELSET=FRAME, MATERIAL=AL\n{self.FRAME}, 5",
                 f"*BEAM SECTION, ELSET=FLOOR, SECTION=I, MATERIAL=AL\n{h / 2}, {h}, {b1}, {b2}, {t1}, {t2}, {tw}",
                 "0., 1., 0.", "*END PART", "*ASSEMBLY, NAME=A", "*INSTANCE, NAME=B-1, PART=Barrel",
                 "*END INSTANCE", "*END ASSEMBLY", "*STEP", "*NODE", "nesmysl"]
        return "\n".join(rows) + "\n"


def sum_of(strips, solids=()):
    """Plocha, těžiště a momenty k těžišti: obdélníky (p, q, t) a plné obdélníky (y, z, b, h)."""
    A = Sy = Sz = Iy = Iz = Iyz = 0.0
    rows = []
    for (y1, z1), (y2, z2), t in strips:
        L = math.hypot(y2 - y1, z2 - z1)
        rows.append(((y1 + y2) / 2, (z1 + z2) / 2, L * t, L * L / 12, t * t / 12, (y2 - y1) / L, (z2 - z1) / L))
    rows += [(y, z, b * h, b * b / 12, h * h / 12, 1.0, 0.0) for y, z, b, h in solids]
    for y, z, a, long, thick, c, s in rows:
        A, Sy, Sz = A + a, Sy + a * z, Sz + a * y
        Iy += a * (z * z + long * s * s + thick * c * c)
        Iz += a * (y * y + long * c * c + thick * s * s)
        Iyz += a * (y * z + (long - thick) * s * c)
    cy, cz = Sz / A, Sy / A
    return A, cy, cz, Iy - A * cz * cz, Iz - A * cy * cy, Iyz - A * cy * cz


def i_rectangles(y, z, dims):
    """Obdélníky průřezu I s těžištěm symetrického průřezu v bodě (y, z)."""
    h, b1, b2, tw, t1, t2 = dims
    return [(y, z - h / 2 + t1 / 2, b1, t1), (y, z + h / 2 - t2 / 2, b2, t2),
            (y, z + (t1 - t2) / 2, tw, h - t1 - t2)]
