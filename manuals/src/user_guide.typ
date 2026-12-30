#import "style.typ": *
#show: manual.with(title: "User Guide", subtitle: "Every part of the program and its fields", depth: 2)
#let r = "stringer"

= What the program does

SECTIONER computes the geometric properties of cross-sections that are built up from several parts: stringers with straps, spar caps, fuselage segments, anything that can be composed of profiles, sheets and freely drawn shapes. The parts stay separate objects, anchored to each other, so a section can be changed at any time.

The program knows no loads, materials or stresses. All parts count with the same modulus of elasticity. The result is a table of section properties, and a file that BEAMER reads directly.

== Starting

The executable for Windows needs no installation. When Windows warns about an unknown publisher, choose _More info_ and _Run anyway_. From the source code the program starts with `SECTIONER.bat` or `python main.py`. A file given on the command line, or dropped on the window, is opened at once.

The language is chosen in #ui("View") › *Jazyk / Language* (English or Czech), the colours in #path("View", "Theme").

== Conventions

- Axis y points right, axis z points up. The origin is where you put it; the results do not need it at the centroid.
- Dimensions are in millimetres, angles in degrees. A positive angle turns counter-clockwise.
- Every number field takes an expression and both a decimal point and a decimal comma.
- A wrong entry stays in its field, marked in red with the reason. #kbd("Esc") returns the last valid value.

= The window

#marked("window_tub", [The window with the shipped fuselage tub and one array selected.], (
  (0.013, 0.30), (0.20, 0.095), (0.17, 0.26), (0.17, 0.835), (0.62, 0.30), (0.90, 0.10), (0.735, 0.90), (0.42, 0.955),
))

+ *Shape toolbar.* One click inserts a part.
+ *List of parts.* Click selects, double-click renames. Parts of an operation are listed under it. A part with an error is marked and says why.
+ *Card of the selected part.* Dimensions, position, array, custom points.
+ *Parameters* of the whole section.
+ *Canvas.* The wheel zooms, the middle button pans, #kbd("F") shows everything.
+ *Results.*
+ *Custom axis* for the moments of area.
+ *Status line.* It says what the mouse and the keys do at the moment.

The three panels can be resized by dragging the borders between them.

= Shapes

#figure(
  data-table(columns: (auto, 1fr),
    table.header([*Shape*], [*Dimensions*]),
    [#ui("Rectangle"), #ui("Circle"), #ui("Ellipse")], [outer dimensions],
    [#ui("Tube"), #ui("Rectangular tube")], [outer dimensions and wall thickness; the rectangular tube takes separate thicknesses for vertical and horizontal walls],
    ui("Angle L"), [height, width, thickness; sharp corners, no radii],
    [#ui("Bent L"), #ui("Bent U"), #ui("Bent Z"), #ui("Hat")], [sheet of constant thickness `t`; `r` is the inner bend radius],
    [#ui("Extruded L"), #ui("Extruded T"), #ui("Extruded U"), #ui("Extruded Z"), #ui("Extruded I")], [separate thicknesses of the web and the flanges, fillet radius `r1`, toe radius `r2`; the I section has two different flanges],
    ui("Outline"), [any closed shape of lines, arcs, elliptical arcs and smooth curves, with holes],
    ui("Line with thickness"), [a sheet or a skin given by a line and a thickness],
  ),
  caption: [Shapes.],
)

An empty field with a hint in grey uses the value of the hint, for example #ui("empty = thickness").

== Inserting

The first part of a section goes straight to the origin. Every other part follows the cursor and snaps to the parts that are already there. A click puts it down. Before that, #kbd("R") turns it by 90°, #kbd("M") mirrors it, a typed number gives an exact distance and #kbd("Esc") cancels.

== Catalogue

#path("Insert", "Profile catalogue") or #kbd("Ctrl+K") opens 330 extruded profiles of the standards AND10133 (angles), AND10134, AND10136, AND10137 and AND10138. Search by code or by any dimension; the list next to the search field narrows the choice to one standard. The dimensions are converted to millimetres.

#picture("catalogue", [The catalogue with the preview of the selected profile.], width: 88%)

#path("Shape", "Save profile to the catalogue") stores the selected part under a code of your own. Your profiles are kept in your user folder, so a new version of the program finds them again.

== Conversion to an outline

#ui("Convert to outline") in the card replaces the dimensions by nodes that can be edited one by one. The shape does not change. The step can be undone, but the dimensions do not come back otherwise.

= Position and anchoring

Each part has a #ui("reference point"). Its position is measured from the origin, from a point of another part or from an edge of another part. Dragging sets all of it by itself; the card shows it and takes exact values.

#figure(
  data-table(columns: (auto, 1fr),
    table.header([*Field*], [*Meaning*]),
    ui("reference point"), [the point of this part that is placed],
    ui("measure from"), [#ui("coordinate origin") or another part],
    ui("point or edge"), [the place on that part],
    ui("along, measure"), [#ui("from the start"), #ui("from the middle") or #ui("from the end") of the edge],
    [#ui("along"), #ui("out")], [distances along the edge and away from the material],
    [y, z], [distances from the origin or from a point],
    ui("rotation °"), [rotation of the part about the reference point],
    ui("measure rotation from the edge"), [the part turns together with the edge it lies on],
    ui("mirror"), [mirrors the part],
    ui("free movement"), [releases the part from the others and keeps it from snapping],
  ),
  caption: [Position in the card.],
)

The target button next to a field lets you point at the place on the canvas instead of choosing its name.

== Dragging

#picture("dragging", [A strap dragged along the edge it is anchored to. The label shows the distances.], width: 50%)

Near a point or an edge of another part the dragged part snaps and becomes anchored there. While dragging:

- a typed number gives an exact distance, #kbd("Tab") switches between the two fields;
- #kbd("Alt") disables snapping for the moment;
- #kbd("Shift") keeps the direction.

The arrow keys move the selection by one step of the grid, with #kbd("Shift") by a tenth. Snapping is switched off altogether with #path("View", "Snap to parts") or #kbd("F9").

A position given by an expression is not changed by dragging. Parts anchored to a moved part move with it. A loop of anchors is refused.

== Custom points

#ui("+ Add point") gives a part one more place to hold or to anchor to, such as the axis of a rivet or a point on the loft line. It is measured from another point of the same part.

= Parameters and expressions

An expression may contain numbers, parameters, `+ - * / ^`, parentheses, the functions `sqrt`, `abs`, `sin`, `cos`, `tan` (in degrees) and the constant `pi`. Examples: `2*t + 1`, `h/2 - r`, `sqrt(2)*10`.

#ui("+ Add parameter") creates a parameter for the whole section. Parameters may depend on each other. When one is renamed, all expressions follow. A parameter that is still used cannot be deleted; the message names where it is used.

= Freely drawn shapes

== Drawing

#path("Insert", "Draw outline") (#kbd("Ctrl+L")) draws a closed outline, #path("Insert", "Draw line with thickness") (#kbd("Ctrl+Shift+L")) a line. A click adds a node, and a typed number gives the offset from the last one.

#figure(
  data-table(columns: (auto, 1fr),
    table.header([*Key*], [*While drawing*]),
    kbd("A"), [starts an arc: click a point on the arc, then its end],
    kbd("S"), [smooth curve through the following nodes],
    kbd("Shift"), [keeps the direction],
    kbd("Backspace"), [removes the last node],
    kbd("Enter"), [finishes; a click on the first node closes a line],
    kbd("Esc"), [cancels],
  ),
  caption: [Keys while drawing.],
)

#path("Shape", "Draw a hole in the outline") adds a hole to the selected outline.

== Editing nodes

Double-click a finished shape, or choose #path("Shape", "Edit outline nodes"). Drag a node to move it, double-click an edge to insert one, press #kbd("Delete") to remove one. #kbd("A") and #kbd("S") turn the selected edge into an arc or a smooth curve and back. #kbd("Esc") ends editing.

== Line with thickness

The thickness is a field of the card. #ui("material") says on which side of the line it lies, seen in the direction of drawing: #ui("both sides"), #ui("left of the line") or #ui("right of the line"). Use it when you draw the outer contour of a skin. Very sharp corners are bevelled. #ui("closed") joins the end with the start.

== Outline as text

The card shows every outline as text, one node per line. It can be edited or pasted; #kbd("Ctrl+Enter") applies it.

```
0 0                     node
arc 60 10 r 10          arc to 60 10 with the radius 10; positive turns left
arc 0 40 via 30 60      arc through the point 30 60
arc 90 0 ell 40 20 15   arc of an ellipse with semi-axes 40 and 20 turned by 15°
arc 90 0 bez 60 0 80 5  smooth curve with control points 60 0 and 80 5
hole                    a hole follows
```

Every number may be an expression, written without spaces.

= Dimensions and constraints

Outlines and lines can be driven by dimensions. While editing nodes, click a node, an edge or an arc centre, and add more with #kbd("Ctrl"). The buttons that make sense for the selection become active in the card.

#picture("sketch", [A bent channel driven by dimensions.], width: 78%)

#figure(
  data-table(columns: (1.4fr, 1fr),
    table.header([*Selection*], [#kbd("D") adds]),
    [a straight edge; two nodes; a node and an arc centre], [length or distance],
    [a node or an arc and a straight edge; two parallel edges], ui("normal distance"),
    [two straight edges], ui("angle"),
    [an arc], ui("radius"),
  ),
  caption: [Dimensions.],
)

The value is written on the canvas and may be an expression. A double-click opens it again. #ui("dimension ↔") and #ui("dimension ↕") measure horizontally and vertically.

#figure(
  data-table(columns: (1fr, auto, 1.5fr),
    table.header([*Constraint*], [*Mark*], [*On*]),
    [#ui("horizontal"), #ui("vertical")], [H, V], [a straight edge or two points],
    [#ui("parallel"), #ui("perpendicular")], [∥, ⊥], [two straight edges],
    ui("tangent"), [T], [two adjoining edges, at least one of them curved],
    ui("equal"), [=], [lengths of two straight edges or radii of two arcs],
    ui("concentric"), [◎], [two arcs],
    ui("on edge"), [•], [a node and an edge],
    ui("fixed node"), [■], [a node],
  ),
  caption: [Constraints.],
)

#ui("Find constraints in the drawing") adds every constraint that the outline already meets. After an import from CAD this is the shortest way to a parametric profile: find the constraints, dimension what should change, and change it.

- As long as no node is fixed, the first node stays in place.
- A coordinate given by an expression is fixed.
- A dimension that contradicts the others, or already follows from them, is refused with the reason.
- The card shows how many degrees of freedom are left, or #ui("The outline is fully defined.")
- Splitting or deleting an edge, or changing its type, removes the constraints on it.

= Arrays

#ui("Make array") repeats the selected part. For a part on an edge the pieces follow the edge, or a whole side of a line with thickness; otherwise they go in a straight direction.

#figure(
  data-table(columns: (auto, 1fr),
    table.header([*Field*], [*Meaning*]),
    ui("number of pieces"), [empty: as many as fit on the edge at the given pitch],
    ui("pitch"), [empty: the pieces are spread evenly],
    ui("end offset"), [distance kept free at the end of the edge],
    ui("direction °"), [direction of an array that is not on an edge],
    [#ui("piece"), #ui("piece shift"), #ui("omit piece")], [exceptions for the selected piece],
    ui("Detach piece"), [makes an independent part in the same place],
    ui("Break up array"), [makes independent parts of all pieces],
  ),
  caption: [The array.],
)

A click on the canvas selects a single piece. Dragging moves the whole array. Pieces that do not fit are reported below the results.

= Union, difference and intersection

Select the parts with #kbd("Ctrl") and choose #ui("Union"), #ui("Subtract") or #ui("Intersect") from the menu #ui("Shape"). When subtracting, the others are taken away from the part that was selected first.

The result behaves as one part: it can be moved, turned, given an exact position and used in another operation. A double-click selects a part inside it. #ui("Split operation") restores the parts.

#note[Parts that only touch need no union. The area and moments are the same, and torsion is shown both for joined and for separate parts.]

= Import from CAD

#path("File", "Import STEP or IGES"), #kbd("Ctrl+I"), or a file dropped on the window.

#picture("cad", [Import of a wing section. The skin is left out, because it does not close.], width: 92%)

+ Choose the #ui("Section plane"). The program offers every plane in which curves of the file lie. In a plane perpendicular to X the section has Y across and Z up, perpendicular to Y it has X across, perpendicular to Z it has Y up.
+ Check the list. Closed loops become outlines with holes, open ones lines with thickness #ui("Thickness of open lines t [mm]"). A click in the preview switches a shape off.
+ If an outline is not closed, the dialog gives the size of the gap and circles it. #ui("Join gaps up to [mm]") closes it. Gaps are never closed silently.
+ #ui("Rotate by 90°"), #ui("Mirror") and #ui("Move to the origin") place the section.

Lines, circles and ellipses are taken over exactly, splines within 0.001 mm. Solids are not cut; the program uses the plane in which their edges lie, such as an end face.

== CATIA V5

#path("File", "Save CATIA V5 macro") stores the macro `SECTIONER.CATScript`. In CATIA select the section curves, a sketch or a geometrical set and run the macro from _Tools › Macro › Macros_. A running SECTIONER takes the curves over by itself. The macro needs a licence for the export to IGES or STEP and does not change the original part.

#caution[The macro has not been tried in CATIA itself yet.]

= Cut through a Nastran or Abaqus model

#path("File", "Cut a Nastran or Abaqus model"), #kbd("Ctrl+Shift+I"), or a file `.bdf`, `.nas`, `.dat` or `.inp` dropped on the window. Export models from Femap to Nastran first.

#picture("cut", [A cut perpendicular to the fuselage axis.], width: 92%)

- Set the units of the file first. The dialog shows the size of the model, so a wrong unit is easy to see.
- Choose the plane and its position, by a number or with the slider.
- The list shows the properties that are cut. Each can be switched off, also by a click in the preview.
- What cannot be taken over is listed with the number of elements and the reason.

Shells become a #ui("Wall network"). The thickness of each property is a parameter, such as `t101`, so the thicknesses of the model can be varied. The area and moments are sums of length times thickness, as in the solver. The switch #ui("real areas") in the card merges the overlaps where walls meet.

Beams are taken over when the file describes the shape of their section: PBARL, PBEAML and PTUBE in Nastran, the library sections in Abaqus. Beams given only by A and I are listed as not taken over, because their shape is not known.

#validity[Only the geometry of the model is used. Different materials, the stiffness of laminate plies and the effective width of buckled skin are not considered. The thickness of a laminate is the sum of its plies.]

= Results

#picture("results", [Results of the shipped stringer.], width: 60%)

#figure(
  data-table(columns: (auto, 1fr),
    table.header([*Symbol*], [*Meaning*]),
    [A, o], [area and perimeter],
    [yT, zT], [centroid],
    [Iy, Iz, Iyz, Ip], [moments of area about axes through the centroid, product of inertia, polar moment],
    [I1, I2, α], [principal moments; axis 1 has the larger one and makes the angle α with axis y],
    [iy, iz, i1, i2], [radii of gyration],
    [IT], [torsion constant with touching parts joined together],
    [ΣIT], [torsion constant with parts that only touch],
    [Iω], [warping constant about the shear centre],
    [yS, zS], [shear centre],
    [Asy, Asz], [shear areas],
    [Wy,h, Wy,d], [elastic moduli for the top and the bottom fibre],
    [Wz,l, Wz,p], [elastic moduli for the left and the right fibre],
    [W1, W2], [elastic moduli for the principal axes],
    [Wpl], [plastic moduli],
    [Sy, Sz], [largest first moments of area],
    [zh, zd, yl, yp], [distances of the extreme fibres from the centroid],
  ),
  caption: [Symbols of the results.],
)

Torsion and shear are computed in the background and arrive a moment later than the rest. Long thin sections are computed along the midlines of their walls, which the heading states: #ui("midline method").

#ui("not computed") means that the value could not be obtained; the tooltip gives the reason. The program never replaces a missing value by an estimate.

#ui("Custom axis") at the bottom takes a point and an angle and gives Iy, Iz and Iyz about that axis. #ui("Copy") puts the whole table on the clipboard with the decimal sign of your Windows.

= Warnings

Places worth checking are listed below the results and circled on the canvas. A click on the message selects the parts.

#figure(
  data-table(columns: (auto, 1fr),
    table.header([*Message*], [*Meaning*]),
    [gap], [the parts are at most 0.1 mm apart but do not touch; up to 0.005 mm counts as contact],
    [overlap], [the parts intersect; the common area counts once],
    [contact in a single point], [the parts touch only at a corner and are not joined],
    [no material left at its anchor], [an operation removed the place on which a part lies],
    [pieces that did not fit], [the array is longer than its edge],
  ),
  caption: [Warnings.],
)

#ui("Intended") accepts a gap, an overlap or a point contact and stops reporting it.

= Files

- A `.sect` file is readable JSON with the whole definition and the resulting outline. Older versions of the format open; a file from a newer version of the program is refused.
- BEAMER reads `.sect` directly. #path("File", "Save for BEAMER") stores only the resulting outline; #ui("Join touching parts for BEAMER") decides whether touching parts are written as one body.
- Parts are copied between two windows of the program through the clipboard.
- Settings, your catalogue and the error log are in the folder `%LOCALAPPDATA%\SECTIONER`.

= Keys and mouse

#figure(
  data-table(columns: (auto, 1fr),
    table.header([*Input*], [*Action*]),
    [drag a part], [move it, snap and anchor],
    [#kbd("Ctrl") + click], [add to the selection],
    [double-click], [edit the nodes of a part; select a part inside an operation],
    [arrows, #kbd("Shift") + arrows], [move by a step of the grid, by a tenth of it],
    [#kbd("R"), #kbd("M")], [turn by 90°, mirror],
    [#kbd("D"), #kbd("A"), #kbd("S")], [while editing nodes: dimension, arc, smooth curve],
    [#kbd("Ctrl+L"), #kbd("Ctrl+Shift+L")], [draw an outline, a line with thickness],
    [#kbd("Ctrl+K"), #kbd("Ctrl+I"), #kbd("Ctrl+Shift+I")], [catalogue, CAD import, cut through a model],
    [#kbd("Ctrl+C"), #kbd("Ctrl+V"), #kbd("Ctrl+D")], [copy, paste, duplicate],
    [#kbd("Ctrl+Z"), #kbd("Ctrl+Y")], [undo, redo],
    [#kbd("Ctrl+G"), #kbd("F9")], [grid, snapping to parts],
    [#kbd("F"), wheel, middle button], [show all, zoom, pan],
    [#kbd("F1")], [the manual inside the program],
  ),
  caption: [Keys and mouse.],
)

= When something does not work

/ Dashes instead of results: A part has an error in its definition. It is marked in the list of parts and its card gives the reason.
/ Torsion is not computed: Hover over the value. Usually the parts do not form one body; look for a gap in the warnings.
/ A part does not move: Its position is given by an expression, or it is anchored to a part that moves with it.
/ A node jumps back: Dimensions and constraints hold it. Delete the one in the way.
/ CATIA passed nothing: SECTIONER must run under the same user. Without an export licence the macro reports an error.
/ The program reports an unexpected error: The details are in the file named in the message. Your section stays open; save it under a new name.
