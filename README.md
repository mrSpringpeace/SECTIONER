<h1>
  <img src="sectioner/data/icon.png" alt="" width="44" valign="middle">
  SECTIONER
</h1>

**Desktop application for the properties of built-up cross-sections.** Compose stringers, spar caps and fuselage
segments from profiles, sheets and freely drawn shapes. Area, moments and principal axes follow while you drag; torsion
and the shear centre are computed when you let go.

Python · PySide6 · NumPy · SciPy · Shapely · Open CASCADE.

Current release: **1.0.1** · **[⬇ Download SECTIONER for Windows (.exe)](https://github.com/mrSpringpeace/SECTIONER/releases/latest)**

[![Discord](https://img.shields.io/badge/Discord-join%20the%20chat-5865F2?logo=discord&logoColor=white)](https://discord.gg/qHYEwrkfWm)

> ⚠️ This repository is **read-only**. Issues are welcome, but external pull requests are not accepted at this time.
>
> 💬 Questions, feedback or ideas? Join the [Discord server](https://discord.gg/qHYEwrkfWm), shared with
> [BEAMER](https://github.com/mrSpringpeace/BEAMER).

![SECTIONER – a stringer with straps: the card of the selected part, the canvas with the principal axes and the results](docs/images/window.png)

> ### ⚠️ Disclaimer
>
> SECTIONER is an **engineering aid**, not a certified design tool. It is provided **as is**, without any warranty (see
> [LICENSE](LICENSE)). Results may contain errors. **Always verify any result with an independent method** before using
> it in design, analysis or certification.

---

## Features

- **Parts that stay together** — drag a part to an edge or a point of another one and it stays anchored there. Make a
  strap thicker and everything on top of it moves.
- **Shapes** — rectangle, circle, ellipse, round and rectangular tube, sharp angle, bent L, U, Z and hat, extruded L, T,
  U, Z and I with fillets, free outlines with arcs, smooth curves and holes, and skins drawn as a line with a thickness.
- **Catalogue** — 330 extruded profiles of AND10133, AND10134, AND10136, AND10137 and AND10138, plus your own.
- **Parameters and expressions** — dimensions, positions and coordinates accept expressions such as `2*t + 1`.
- **Dimensions and constraints** — drive an outline by dimensions. The program finds the horizontal, tangent, parallel
  or concentric edges in an existing drawing by itself.
- **Arrays** — stiffeners along an edge or a whole skin, by count or pitch; single pieces can be shifted or omitted.
- **Union, difference, intersection** — the result behaves as one part and can be split again at any time.
- **CAD import** — section curves from STEP and IGES as editable outlines, and a macro that sends curves from CATIA V5.
  The macro has not been tried in CATIA itself yet.
- **Cut through a Nastran or Abaqus model** — shells with offsets and laminates, and beams with a described section.
- **Results** — area, centroid, moments of area, principal axes, elastic and plastic moduli, torsion constant for joined
  and for loose parts, warping constant, shear centre, shear areas and moments about any axis.
- **Honest about problems** — gaps, overlaps and point contacts are listed and marked. A value that cannot be computed
  is shown as *not computed* with the reason, never as an estimate.
- **BEAMER** reads the outline from `.sect` files directly and computes its own properties from it.
- **English and Czech** user interface, light, grey and dark theme.

## Download

`SECTIONER_vX.Y.Z.exe` on the [releases page](https://github.com/mrSpringpeace/SECTIONER/releases/latest) is a single
file and needs neither Python nor an installation. It is not signed, so Windows SmartScreen may warn at the first
start: choose *More info → Run anyway*. GitHub shows the SHA-256 digest of the file next to it.

## Running from source

Python 3.11 or newer on Windows:

```
py -3 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
SECTIONER.bat
```

[BUILD_EXECUTABLE.md](BUILD_EXECUTABLE.md) describes how to build the `.exe`.

## Documentation

| Manual | Contents |
|---|---|
| [Quick Guide](manuals/SECTIONER_1_Quick_Guide.pdf) | one riveted section from the first part to the result |
| [User Guide](manuals/SECTIONER_2_User_Guide.pdf) | every part of the program and its fields |
| [Worked Examples](manuals/SECTIONER_3_Worked_Examples.pdf) | twelve sections with hand calculations |
| [Theory Manual](manuals/SECTIONER_4_Theory_Manual.pdf) | equations, methods, limits and verification |

A shorter manual is inside the program under `F1`, in [English](sectioner/data/manual/en/manual.md) and in
[Czech](sectioner/data/manual/cs/manual.md). *File → Examples* opens a stringer with straps, a fuselage tub, a wing
section from STEP and a fuselage section from Nastran.

## How it works

Area and moments are integrated along the exact curves, or from polygons within 0.001 mm where parts overlap or take
part in an operation. Torsion, the shear centre and the shear areas are solved by finite elements on six-node triangles,
on successively finer meshes until the result settles. Long thin walls are solved along their midlines, which the heading
of the results states. The torsion constant is given for two idealized limits, parts joined into one body and loose
parts; the stiffness of rivets is not modelled.

| Case | By hand | SECTIONER |
|---|---:|---:|
| I section from three plates, *Iy* | 327 612 mm⁴ | 327 612 mm⁴ |
| the same, plastic modulus *Wpl,y* | 11 752 mm³ | 11 752 mm³ |
| two plates 60 × 2 as one body, *IT* | 1226.2 mm⁴ | 1226.3 mm⁴ |
| two loose plates 60 × 2, *IT* | 313.3 mm⁴ | 313.3 mm⁴ |
| channel 100 × 50 × 1, shear centre behind the web | 18.75 mm | 18.75 mm |
| the same, warping constant *Iω* | 91.15 · 10⁶ mm⁶ | 91.15 · 10⁶ mm⁶ |
| closed box 100 × 60 × 1, *IT* | 450 107 mm⁴ | 450 107 mm⁴ |
| circle of diameter 20, *IT* | 15 708 mm⁴ | 15 658 mm⁴ |

More cases are in the Theory Manual.

## Tests

```
.venv\Scripts\python -m pip install -r requirements-dev.txt
.venv\Scripts\python -m pytest
```

## License

Apache License 2.0, see [LICENSE](LICENSE). The libraries in the executable keep their own licenses, listed in
[THIRD_PARTY_LICENSES.txt](THIRD_PARTY_LICENSES.txt).
