# SECTIONER – manual

SECTIONER computes the properties of cross-sections built up from profiles, sheets and freely drawn shapes.
Axis y points right, z points up. Dimensions are in millimetres, angles in degrees; positive angles turn
counter-clockwise.

Verify the results independently before use.

## First section

![Program window](window.png)

The shape toolbar is on the left, next to it the list of parts with the card of the selected part and the parameters.
The canvas is in the middle, the results on the right.

1. Click a shape in the left toolbar. The part lands on the canvas and its card holds the dimensions.
2. Insert a second part and drag it to the first one. It snaps to an edge or a point and stays anchored there.
3. Change the thickness of the first part. The second one moves with it.
4. The results on the right follow every change. Torsion arrives a moment later.

*File → Examples* opens finished sections: a stringer with straps, a fuselage tub, STEP curves and a Nastran model.

## Shapes

| Shape | Dimensions |
|---|---|
| Rectangle, circle, ellipse | outer dimensions |
| Tube | round or rectangular, outer dimensions and wall thickness |
| Angle | sharp corners, no radii |
| Bent L, U, Z and hat | sheet of constant thickness, `r` is the inner bend radius |
| Extruded L, T, U, Z and I | separate web and flange thicknesses, rounded corners |
| Free shape | any outline of lines, arcs and smooth curves, with holes |
| Line with thickness | a sheet or skin given by a line and a thickness |

The **catalogue** (`Ctrl+K`) has the extruded profiles of AND10133, AND10134, AND10136, AND10137 and AND10138.
Search by code or by dimension. *Shape → Save profile to the catalogue* stores your own profile.

Every shape can be converted to a free outline in its card and edited node by node. Lines and wall networks lose their
midlines by that, so their torsion may be computed by the other method.

## Position and anchoring

Every part has a *reference point*. Its position is measured from the origin, from a point of another part or from an
edge of another part. Dragging sets the anchor by itself, the card takes exact values.

- On an **edge** you give the distance *along* and *out*. The distance along can start at the beginning, the
  middle or the end of the edge.
- **Measure rotation from the edge** turns the part together with the edge it lies on.
- The target button picks the reference point or the target on the canvas.
- **Custom points** give a part more places to grab or to anchor to, such as a rivet axis.
- **Free movement** releases the part from the others and the others from it, and keeps it from snapping to parts.

Type a number while dragging to give an exact distance; `Tab` switches fields. `Alt` disables snapping for the moment,
`Shift` keeps the direction.

## Parameters and expressions

Dimensions, positions and coordinates accept expressions: `2*t+1`, `h/2-r`, `sqrt(2)*10`. You can use `+ - * / ^`, parentheses,
`sqrt`, `abs`, `sin`, `cos`, `tan` (in degrees) and `pi`. A decimal comma and a decimal point both work.

Parameters are created at the bottom below the part card and may depend on each other. Renaming a parameter updates all
expressions of the section, but not the fields of the custom axis. Dragging does not change a position given by an expression.

## Free shape and line with thickness

`Ctrl+L` draws an outline, `Ctrl+Shift+L` a line with thickness. A click adds a node, `A` starts an arc (a point on the
arc, then its end), `S` a smooth curve through the nodes. A typed number gives the offset from the last node.
`Backspace` takes a node back, `Enter` finishes. *Shape → Draw a hole in the outline* adds a hole.

Double-click a finished outline or line to **edit its nodes** (convert other shapes to an outline first): drag moves a node, a double-click on an edge inserts one, `A` and
`S` turn an edge into an arc or a smooth curve, `Delete` removes the node. `Esc` ends editing.

A line takes a thickness and the side on which the material lies. Very sharp corners are bevelled.

The card also shows the outline as **text**, one node per line. You can paste it from the clipboard; `Ctrl+Enter`
applies it.

```
0 0                        # node
50 0
arc 60 10 r 10             # arc to 60 10, radius 10, positive turns left
arc 40 50 via 60 40        # arc through the point 60 40
arc 20 50 bez 35 52 25 52  # smooth curve, control points 35 52 and 25 52
arc 0 35 ell 20 15 0       # arc of an ellipse, semi-axes 20 and 15, turned by 0°
hole                       # a hole follows
20 10
20 20
30 20
30 10
```

## Dimensions and constraints

![Outline driven by dimensions](sketch.png)

Free shapes and lines can be driven by dimensions. While editing nodes, a click selects a node, an edge or an arc centre
(the cross); `Ctrl` adds more.

| Selection | `D` adds |
|---|---|
| a straight edge, two nodes, a node and an arc centre | length or distance |
| a node or arc and a straight edge, two parallel edges that do not adjoin | normal distance |
| two straight edges | angle |
| an arc | radius |

The value is typed on the canvas and may be an expression. Double-click a dimension to open it again, `Delete` removes
the selected dimension or constraint. Horizontal and vertical dimensions have their own buttons in the card.

| Constraint | Mark | On |
|---|---|---|
| horizontal, vertical | H, V | a straight edge or two points |
| parallel, perpendicular | ∥, ⊥ | two straight edges |
| tangent | T | two adjoining edges, at least one of them curved |
| equal | = | the length of two straight edges or the radius of two arcs |
| concentric | ◎ | two arcs |
| on edge | • | a node and an edge |
| fixed node | ■ | a node |

*Find constraints in the drawing* adds the horizontal, vertical, tangent and concentric edges, parallel and
perpendicular slanted edges and equal radii that the outline already has. **After a CAD import** this is the
fastest way: find the constraints, dimension the thickness and the width, and change the profile by numbers.

- While nothing holds the outline, neither a fixed node nor a coordinate given by an expression, its first node stays in place.
- A coordinate given by an expression is fixed; dimensions do not change it.
- A dimension that contradicts the others or already follows from them is refused with the reason.
- *Degrees of freedom left* is the number of independent dimensions still open.
- Splitting, deleting or changing the type of an edge also removes the constraints on it.

## Arrays

*Make array* repeats a part along the edge it is anchored to, along a whole side of a line or in a straight direction.
Give the count, the pitch or both. The count alone spaces the parts evenly, the pitch alone inserts as many as fit.
Away from an edge both are needed. The limit is 1000 pieces.

A click selects one piece. Every piece but the first can be shifted, omitted or detached. Dragging moves the whole array.

## Union, difference and intersection

Select parts with `Ctrl` and choose the operation. The others are subtracted from the first one selected. The result
behaves as a single part: move it, turn it, position it, combine it further. A double-click selects a part inside,
*Split operation* restores the original parts.

Parts that only touch need no union. They count the same in the area and moments, and torsion is shown for joined and
separate parts.

## CAD import

*File → Import STEP or IGES* (`Ctrl+I`), or drop the file on the window.

- The program finds the planes in which the curves lie. Normal to X, the section has Y across and Z up; normal to Y it
  has X across; normal to Z it has Y up. CAD coordinates are kept, or can be moved to the origin.
- Closed loops become free shapes with holes, open ones lines with thickness.
- Ends within 0.002 mm are one point. A larger gap is joined only on request; its size is shown
  when it is shorter than a tenth of the outline. A gap up to 0.1 mm is closed by
  moving the end, a larger one is bridged by a line.
- Lines, circles and ellipses are converted exactly, splines are fitted to 0.001 mm.
- Solids are not cut. The plane in which their edges lie is used, such as an end face.

**CATIA V5:** *File → Save CATIA V5 macro* stores `SECTIONER.CATScript`. In CATIA, select the section curves, a
sketch or a geometrical set and run the macro from *Tools › Macro › Macros*. An open SECTIONER takes the curves over by
itself. The macro needs a licence for IGES or STEP export and leaves the original part alone. It has not been tried in
CATIA itself yet.

## Cut through a Nastran or Abaqus model

![Cut through a model](cut.png)

*File → Cut a Nastran or Abaqus model* (`Ctrl+Shift+I`), or drop a `.bdf`, `.nas`, `.dat` or `.inp` file on the
window. Export Femap models to Nastran first.

- Give the plane, its position and the units of the file. The list shows the properties that are cut; each can be
  switched off, also by a click in the preview.
- Shells become a **wall network**. The thickness of each property is a parameter, such as `t101`, and can be changed.
- The area and moments of the network are sums of walls length × thickness without merging overlaps, as in the solver.
  The *real areas* switch in the card merges them. BEAMER always gets the real areas.
- Beams are taken over when the file describes the dimensions of their section: PBARL, PBEAML, PTUBE and the Abaqus
  library sections.
- Whatever cannot be taken over is listed with the number of elements and the reason. Springs, connectors, rigid and
  mass elements are left out without a message.
- A plane through mesh nodes takes the elements on the side of smaller coordinates, so no shell twice. Shells lying in the plane
  itself are not cut.
- An element oblique to the plane has its true thickness in the cut, not a larger one. The dialog warns about oblique
  cuts.
- The thickness of a laminate is the sum of its plies; their different stiffness is not considered.

## Results

| Symbol | Meaning |
|---|---|
| A, o | area and perimeter |
| yT, zT | centroid |
| Iy, Iz | moments of inertia about the centroid, Iy = ∫z² dA |
| Iyz | product of inertia, ∫yz dA |
| Ip | polar moment, Iy + Iz |
| I1, I2, α | principal moments; axis 1 has the larger one and makes the angle α with axis y |
| iy, iz, i1, i2 | radii of gyration |
| IT | torsion constant, touching parts joined together |
| ΣIT | the same, parts only touch and twist separately |
| Iω | warping constant about the shear centre |
| yS, zS | shear centre |
| Asy, Asz | shear areas |
| Wy, Wz, W1, W2 | elastic moduli for the extreme fibres |
| zh, zd, yl, yp | extreme fibres measured from the centroid, bottom and left negative |
| Wpl | plastic moduli |
| Sy, Sz | largest first moments of area |

The fields at the bottom take a **custom axis** and give the moments about it. *Copy* puts the table on the clipboard
for Excel.

**Joined and separate parts.** Two 60 × 2 sheets on top of each other have IT 313 mm⁴ when loose and 1226 mm⁴ as one
piece. These are two idealized limits; the program does not know the stiffness of rivets.

**Method.** Area and moments are integrated along the exact curves; for operations and overlapping parts from a fine
polygon. Torsion and shear are computed by finite elements for ν = 0. Long thin sections with known midlines and
networks cut from a model are computed along them where possible; the heading in the panel says so for the joined
section. The midline method leaves out the extra
material in corners.

What cannot be computed is marked *not computed*, with the reason in a tooltip. The shear centre, Iω and shear areas make
sense only for a section joined into one body.

## Warnings

Places worth checking are listed below the results and marked on the canvas.

| Message | Meaning |
|---|---|
| gap | the parts are within 0.1 mm but do not touch; up to 0.005 mm counts as contact |
| overlap | the parts intersect, the common area counts once, except with a summed wall network |
| contact in a single point | the parts touch only at a corner and are not joined |

*Intended* accepts such a place; nothing more is then reported between the two parts. Only different parts are compared,
not two ends of the same line.

## Files

- **`.sect`** is readable JSON with the whole definition and, unless the section has an error, the resulting outline. Older versions of the format load, a
  newer version of the format is refused.
- **BEAMER** reads `.sect` directly. *File → Save for BEAMER* stores only the resulting outline; the option below it
  decides whether touching parts are saved as one body.
- Parts can be copied between windows through the clipboard.

## Keys and mouse

| | |
|---|---|
| drag a part | moves it; near an edge or point of another part it snaps and is anchored |
| a number while dragging | gives an exact distance, `Tab` switches fields |
| `Alt`, `Shift` while dragging | disables snapping, keeps the direction |
| arrows | move by one grid step, with `Shift` by a tenth |
| `R`, `M` | turn by 90°, mirror |
| `Ctrl`+click | adds a part to the selection |
| double-click | on a part edits its nodes, on the result of an operation selects a part inside |
| `D`, `A`, `S` while editing nodes | dimension, arc, smooth curve |
| `Ctrl+L`, `Ctrl+Shift+L` | draw an outline, a line with thickness |
| `Ctrl+K`, `Ctrl+I`, `Ctrl+Shift+I` | catalogue, CAD import, cut through a model |
| `Ctrl+C`, `Ctrl+V`, `Ctrl+D` | copy, paste, duplicate |
| `Ctrl+Z`, `Ctrl+Y` | undo, redo |
| `Ctrl+G`, `F9` | grid, snapping to parts |
| `F`, wheel, middle button | show all, zoom, pan |
| `F1` | this manual |

## When something does not work

- **Dashes instead of results.** A part has an error in its definition. It is marked in the list of parts and its card
  gives the reason.
- **The shear centre is “not computed”.** Hover over the value. Usually the parts do not form one body; check the gaps.
- **A part does not move.** Its position is given by an expression, or it is anchored to a part that moves with it.
- **A node jumps back while dragging.** Dimensions and constraints hold it. Delete the one in the way.
- **CATIA passed nothing.** SECTIONER must run under the same user. Without an export licence the macro reports an error.
