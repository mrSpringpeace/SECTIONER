#import "style.typ": *
#show: manual.with(title: "Theory Manual", subtitle: "Equations, methods, limits and verification", depth: 2)

= Scope and conventions

This manual states what the program calculates, by which method, and where the result stops being valid. It is meant for the engineer who reviews a section. The use of the program is described in the _User Guide_.

The section lies in the plane y–z with y to the right and z up. Lengths are in mm. All parts have the same modulus of elasticity, so the properties are purely geometric. For a section of different materials the parts would have to be weighted by their moduli, which the program does not do.

= Geometry

== Exact curves and the polygon

Every shape is stored as a chain of lines, circular arcs, elliptical arcs and cubic Bézier curves. When parts neither overlap nor take part in an operation, all integrals run along these exact curves.

Unions, differences, intersections and overlapping parts are evaluated on polygons whose distance from the true curves is at most 0.001 mm. An overlap therefore counts once.

== Contacts

Parts closer than 0.005 mm are in contact and form one body for the torsional analysis. A distance from 0.005 mm to 0.1 mm is reported as a gap, a larger one is taken as intended. Contact in a single point does not join parts.

= Area and moments

== Integration

By Green's theorem, the area integrals become integrals along the boundary, taken counter-clockwise around the material and clockwise around holes:

$ A = 1/2 integral.cont (y dif z - z dif y), quad integral y dif A = 1/2 integral.cont y^2 dif z, quad integral z dif A = -1/2 integral.cont z^2 dif y, $
$ integral z^2 dif A = -1/3 integral.cont z^3 dif y, quad integral y^2 dif A = 1/3 integral.cont y^3 dif z, quad integral y z dif A = 1/2 integral.cont y^2 z dif z. $ <green>

They are evaluated by Gauss quadrature, with 3 points on a line and 12 points on each quarter of an arc or ellipse and on each Bézier segment. This is exact for lines and Bézier segments; on arcs the error is far below the printed digits.

== Moments about the centroid

$ I_y = integral z^2 dif A - A z_T^2, quad I_z = integral y^2 dif A - A y_T^2, quad I_(y z) = integral y z dif A - A y_T z_T. $

Note the sign: $I_(y z)$ is the plain integral of $y z$, without a minus. Some textbooks and solvers define it with the opposite sign.

== Principal axes

$ I_(1,2) = (I_y + I_z) / 2 plus.minus sqrt(((I_y - I_z) / 2)^2 + I_(y z)^2), quad alpha = 1/2 "atan2"(-2 I_(y z), I_y - I_z). $ <principal>

Axis 1 belongs to the larger moment and α is its angle from axis y. When both moments are equal and $I_(y z) = 0$, every axis is principal and the program shows #ui("any") instead of an angle.

== Custom axis

For an axis through the point P turned by the angle φ, the moments are moved by the parallel axis theorem and turned:

$ I_y' = I_(y,P) cos^2 phi + I_(z,P) sin^2 phi - 2 I_(y z, P) sin phi cos phi. $

== Elastic and plastic moduli

The elastic moduli are $W = I \/ c$ with the distance $c$ of the extreme fibre on each side. For the axes y and z they are valid for bending about that axis only when $I_(y z) = 0$; otherwise use the principal axes or the full equation of unsymmetrical bending.

The plastic axis is parallel to the elastic one and halves the area. The plastic modulus is the sum of the first moments of both halves about it, $W_"pl" = S_"upper" + S_"lower"$. It assumes an ideally plastic material with the same yield strength everywhere and no local buckling.

The values $S_y$ and $S_z$ are the largest first moments of the part of the section on one side of the centroidal axis.

== Wall networks

A section cut from a finite element model is a sum of straight walls with the length $L_i$, thickness $t_i$ and the angle $psi_i$ from axis y:

$ A = sum L_i t_i, quad I_(y,i) = L_i t_i / 12 (L_i^2 sin^2 psi_i + t_i^2 cos^2 psi_i) + L_i t_i z_i^2. $

Overlaps where walls meet are not removed, because the solver does not remove them either. The switch #ui("real areas") replaces the sum by the merged polygon.

= Torsion and shear by finite elements

== Equations

For sections that are not thin, the program solves the problem of Saint-Venant on a mesh of six-node triangles. The warping function ω follows from

$ nabla^2 omega = 0 "in the section", quad (partial omega) / (partial n) = z n_y - y n_z "on the boundary", $ <warping>

and the torsion constant from

$ I_T = integral (y^2 + z^2 + y (partial omega) / (partial z) - z (partial omega) / (partial y)) dif A. $ <torsion>

The shear centre, the warping constant and the shear areas come from two more solutions of the same matrix with the loads of transverse shear along y and z, at Poisson's ratio ν = 0. The shear areas follow from the equality of the strain energy:

$ integral (tau_y^2 + tau_z^2) / (2 G) dif A = V^2 / (2 G A_s). $

For a rectangle this gives $A_s = 5\/6 A$. The formulation follows Pilkey, chapters 5 and 6.

== Mesh and convergence

The first mesh has elements of the size of the mean wall thickness $2 A \/ P$, where P is the perimeter. Each next mesh is finer by the factor 0.6. The result is accepted when the torsion constant, both shear areas and three times the shift of the shear centre, relative to the size of the section, change by less than 0.3 %. After four meshes a change below 2 % is still accepted; otherwise the program reports that the analysis did not converge and shows no value.

Arcs are simplified for the mesh by at most 2 % of the wall thickness, and only as long as the area changes by less than 0.5 %.

== Joined and separate parts

IT is computed for the union of all parts in contact. If the section falls into several bodies, IT is the sum over them, and the shear centre, Iω and shear areas are not computed.

ΣIT is the sum over the parts taken one by one, as if they slid on each other without friction. Overlapping parts count as one. The real joint lies between the two values, and the program does not estimate where.

= Thin-walled sections

== When the midline method is used

The program works with the midlines of the walls when the section consists of parts with a known midline, and one of the following holds:

- the sum of the ratios $L \/ t$ of all walls is at least 150;
- the section is a wall network from a finite element model;
- the finite elements fail or do not converge.

The area of the midline model must agree with the true area within 5 %. A wall shorter than five times its thickness is not taken as thin. The heading of the results then says #ui("midline method").

== Torsion of open and closed walls

A network of walls with stiff links where the parts touch is solved for the warping at its nodes. The shear flow in a wall is constant and warping must be continuous around every cell, which is Bredt's theory for any number of cells. The torsion of the walls themselves is added:

$ I_T = I_"cells" + sum (L_i t_i^3) / 3, quad I_"cells" = (4 A_m^2) / (sum L_i \/ t_i) "for a single cell". $ <bredt>

For touching sheets the joined thickness is used, so two plates in contact have $(t_1 + t_2)^3$, not $t_1^3 + t_2^3$.

== Shear centre, warping and shear areas

The sectorial coordinate, the shear centre and Iω come from the same network, and the shear areas from the energy of the shear flow. The shear flow is constant through the thickness.

#validity[The midline method leaves out the additional material in corners and fillets. Against the finite elements it differs by up to about 5 % in the tests for typical sheet sections. Neither method considers buckling, the pitch of rivets, cut-outs along the beam or restrained warping.]

= Dimensions and constraints

The unknowns are the coordinates of the nodes and the bulge of the arcs. Each dimension and constraint is one or two equations. The program looks for the solution of all equations that changes the drawing least, by Newton's method with a least-norm step, and accepts it when every equation holds within $10^(-9)$ mm.

A new constraint is tested for its rank against the present ones. One that follows from them is refused as redundant, one that cannot be satisfied together with them as contradictory. The number of degrees of freedom is the number of unknowns minus the rank, with the first node held.

= Import of geometry

== CAD curves

Curves within 0.01 mm of a plane belong to that plane. Lines, circles and ellipses are converted exactly. Splines are fitted by cubic Bézier curves within 0.001 mm. Curves are joined where their ends meet; a larger gap is reported and joined only on request, up to 0.1 mm by moving the end, above that by a line.

== Plane cut through a model

A shell element is cut along a straight line. With the offset of the element the wall moves along its normal. A varying thickness is taken at the cut. The thickness of a laminate is the sum of its plies.

For an element that is not perpendicular to the plane the cut would show the thickness $t \/ cos beta$. The program uses the true thickness t, and warns. Elements inclined by more than 60° are not taken over.

A node that lies in the plane counts as being on the positive side. A plane through mesh nodes therefore takes the elements on the side of smaller coordinates, and every shell exactly once.

= Verification

The calculation is compared with closed solutions. The left column of numbers is computed by hand from the formula, the right one by the program.

#let row(name, formula, hand, run, key, digits: 0, scale: 1.0, unit: "") = (
  name, formula, [#shown(hand, digits)#if unit != "" [ #unit]], val(run, key, digits: digits, scale: scale, unit: unit),
)
#let circle = calc.pi
#figure(
  data-table(columns: (1.25fr, 1.25fr, auto, auto), align: (left, left, right, right),
    table.header([*Case*], [*Formula*], [*By hand*], [*Program*]),
    ..row([Rectangle 10 × 30, Iy], $b h^3 \/ 12$, 22500, "bar", "Iy", unit: "mm⁴"),
    ..row([Rectangle 10 × 30, IT], [series of Saint-Venant], 7899.51, "bar", "IT_joined", unit: "mm⁴"),
    ..row([Rectangle 10 × 30, Asz], $5 A \/ 6$, 250, "bar", "Asz", digits: 1, unit: "mm²"),
    ..row([Circle d = 20, IT], $pi d^4 \/ 32$, circle * 5000, "disc", "IT_joined", unit: "mm⁴"),
    ..row([Two plates 60 × 2, joined], $a b^3 dot 0.3193$, 1226.2, "plates", "IT_joined", digits: 1, unit: "mm⁴"),
    ..row([Two plates 60 × 2, loose], $2 a b^3 dot 0.3263$, 313.28, "plates", "IT_separate", digits: 1, unit: "mm⁴"),
    ..row([I section, Wpl,y], [halves of the area], 11752, "beam", "Wpl_y", unit: "mm³"),
    ..row([Angle 40 × 40 × 4, I1], $I_y + |I_(y z)|$, 73365.33, "angle", "I1", unit: "mm⁴"),
    ..row([Channel, yS from the web], $-3 b^2 \/ (h + 6 b)$, -18.75, "channel", "y_sc", digits: 2, unit: "mm"),
    ..row([Channel, Iω / 10⁶], $b^3 h^2 t (3 b + 2 h) \/ (12 (6 b + h))$, 91.1458, "channel", "Iw", digits: 2, scale: 1e-6, unit: "mm⁶"),
    ..row([Closed box 100 × 60 × 1], [@bredt], 450106.67, "box", "IT_joined", unit: "mm⁴"),
    ..row([The box with a slit], $sum L t^3 \/ 3$, 106.33, "slit", "IT_joined", digits: 2, unit: "mm⁴"),
    ..row([Tube, midline radius 200, t = 2, IT / 10⁶], [@bredt], (2 * circle * 8e6 * 2 + 2 * circle * 200 * 8 / 3) * 1e-6, "tube", "IT_joined", digits: 3, scale: 1e-6, unit: "mm⁴"),
    ..row([Half circle R = 600, zS], $-4 R \/ pi$, -2400 / circle, "half_circle", "z_sc", digits: 2, unit: "mm"),
    ..row([Bent channel t = 2, A], [developed length], 2 * (90 + 4 * circle), "folded", "A", digits: 3, unit: "mm²"),
  ),
  caption: [Comparison with closed solutions.],
)

The circle differs by #shown(100 * (1 - number("disc", "IT_joined") / (circle * 5000)), 1) %, because its boundary is a polygon in the mesh. This is the order of the error to expect from the finite elements on curved shapes.

The tests also check general properties: results do not depend on the position and rotation of the section, a section and its mirror image agree, a sum of parts equals their union when they only touch, and the midline method agrees with the finite elements on typical bent profiles within 4 % in IT and 5 % in the shear areas and Iω. Files written for BEAMER give the same area and moments there.

Agreement with these cases shows that the equations are programmed correctly. Whether they describe your structure is a separate question.

#set heading(numbering: none)
= Symbols

#figure(
  data-table(columns: (auto, 1fr, auto, 1fr),
    table.header([*Symbol*], [*Meaning*], [*Symbol*], [*Meaning*]),
    $A$, [area], $I_omega$, [warping constant],
    $A_m$, [area enclosed by the midline of a cell], $L, L_i$, [length of the midline, of wall $i$],
    $A_s$, [shear area], $P$, [perimeter],
    $c$, [distance of the extreme fibre], $S$, [first moment of area],
    $e$, [distance of the shear centre from the web], $t, t_i$, [thickness of a wall],
    $G$, [shear modulus], $V$, [shear force],
    $I_y, I_z$, [moments of area], $W, W_"pl"$, [elastic and plastic modulus],
    $I_(y z)$, [product of inertia, $integral y z dif A$], $y_T, z_T$, [centroid],
    $I_1, I_2$, [principal moments], $alpha$, [angle of axis 1 from y],
    $I_T$, [torsion constant], $omega$, [warping function],
  ),
  caption: [Symbols.],
)

= Sources

- W. D. Pilkey, _Analysis and Design of Elastic Beams: Computational Methods_, Wiley, 2002, chapters 5 and 6: finite elements for torsion and transverse shear.
- S. P. Timoshenko and J. N. Goodier, _Theory of Elasticity_, McGraw-Hill: torsion of a rectangle, theory of Bredt.
- Standards AND10133, AND10134, AND10136, AND10137 and AND10138: dimensions of the extruded profiles in the catalogue.
