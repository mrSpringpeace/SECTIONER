#import "style.typ": *
#show: manual.with(title: "Worked Examples", subtitle: "Twelve sections with hand calculations", depth: 2)

= How to use the examples

Each example states a question, the input, the result of the program and an independent calculation by hand. The printed results are taken from a run of the program, so the two can be compared directly. For the larger shipped sections the hand calculation covers a simplified section, and the text says what it leaves out.

The first eight sections take a few minutes to build. The last four are shipped with the program and open from #path("File", "Examples").

Dimensions are in millimetres. Iy is the moment of area about the horizontal axis y through the centroid, Iz about the vertical axis z.

= Sections from plates

== I section welded from three plates
#let r = "beam"
#task(
  [A bottom flange 60 × 4, a web 2 × 52 and a top flange 40 × 4. Where is the centroid, and what are the elastic and plastic moduli about y?],
  steps: [Three parts #ui("Rectangle"). The web stands on the middle of the top edge of the bottom flange, the top flange on the web. The bottom of the section is at z = 0.],
  result: [A = #val(r, "A", unit: "mm²"), centroid zT = #val(r, "cz", digits: 3, unit: "mm"), Iy = #val(r, "Iy", unit: "mm⁴"), Iz = #val(r, "Iz", unit: "mm⁴"). Elastic modulus #val(r, "Wy_top", unit: "mm³") for the top fibre and #val(r, "Wy_bot", unit: "mm³") for the bottom one, plastic modulus #val(r, "Wpl_y", unit: "mm³"). The shear centre is at zS = #val(r, "z_sc", digits: 2, unit: "mm").],
  why: [$A = 240 + 104 + 160 = 504$. The first moment about the bottom is $240 dot 2 + 104 dot 30 + 160 dot 58 = 12880$, so $z_T = 12880 \/ 504 = 25.556$. About the bottom $ I = 60 dot 4^3 \/ 3 + (2 dot 52^3 \/ 12 + 104 dot 30^2) + (40 dot 4^3 \/ 12 + 160 dot 58^2) = 656768, $ and $I_y = 656768 - 12880^2 \/ 504 = 327612$. The plastic axis halves the area: 252 = 240 + 2 · 6, so it lies at z = 10 and $W_"pl" = 240 dot 8 + 12 dot 3 + 92 dot 23 + 160 dot 48 = 11752$. For thin flanges, the shear centre divides the distance 56 of the flange midlines in proportion to their moments about z: $2 + 56 dot 21333 \/ 93333 = 14.8$.],
  limits: [The shear centre is well below the centroid. A horizontal load through the centroid therefore twists the section, a vertical one does not. The program shows both points on the canvas.],
)
#picture("section_beam", [The I section. The red cross is the centroid, the diamond is the shear centre.], width: 46%)

== Two plates, joined and loose
#let r = "plates"
#task(
  [Two plates 60 × 2 lie on each other. How much does the torsional stiffness depend on whether they are joined?],
  steps: [Two parts #ui("Rectangle"), the second one on the top edge of the first.],
  result: [IT = #val(r, "IT_joined", digits: 1, unit: "mm⁴") for #ui("parts joined together") and ΣIT = #val(r, "IT_separate", digits: 1, unit: "mm⁴") for #ui("parts not joined"). The area and moments are the same in both cases.],
  why: [A rectangle with $a >= b$ has approximately $I_T = a b^3 (1\/3 - 0.21 b\/a (1 - b^4 \/ (12 a^4)))$. One plate 60 × 4 gives $60 dot 64 dot 0.3193 = 1226$. Two plates 60 × 2 give $2 dot 60 dot 8 dot 0.3263 = 313$.],
  limits: [The ratio is almost four. The program cannot know how stiff the rivets or the glue are, so it shows both idealized limits.],
)

== Plate with two rivet holes
#let r = "holes"
#task(
  [A plate 60 × 4 has two rivet holes of diameter 5 at y = ±20. What is the net section in the plane of the holes?],
  steps: [The plate and two rectangles 5 × 8 that pass through it. Select the plate first, then with #kbd("Ctrl") both rectangles, and choose #path("Shape", "Subtract").],
  result: [A = #val(r, "A", unit: "mm²"), Iz = #val(r, "Iz", digits: 1, unit: "mm⁴"). The shear centre is #ui("not computed").],
  why: [In the plane of the section a hole is a rectangle of the hole diameter times the thickness. $A = 240 - 2 dot 5 dot 4 = 200$ and $I_z = 4 dot 60^3 \/ 12 - 2 (4 dot 5^3 \/ 12 + 20 dot 20^2) = 72000 - 16083 = 55917$.],
  limits: [The cut splits the plate into three pieces. The program reports that they do not form a single body and gives no shear centre. The gross and the net section are two different cuts, and a calculation of a single cut cannot give the torsional stiffness of a perforated strip.],
)
#picture("section_holes", [The net section. Dashed lines are the subtracted parts.], width: 62%)

== Equal angle and its principal axes
#let r = "angle"
#task(
  [An angle 40 × 40 × 4 with sharp corners. How far do the principal moments differ from Iy?],
  steps: [One part #ui("Angle L") with h 40, b 40, t 4. In the card set the #ui("reference point") to #ui("heel") and y and z to 0, so that the centroid is measured from the back.],
  result: [A = #val(r, "A", unit: "mm²"), centroid #val(r, "cz", digits: 3, unit: "mm") from the back, Iy = Iz = #val(r, "Iy", unit: "mm⁴"), Iyz = #val(r, "Iyz", unit: "mm⁴"), I1 = #val(r, "I1", unit: "mm⁴"), I2 = #val(r, "I2", unit: "mm⁴"), α = #val(r, "alpha", unit: "°").],
  why: [$A = 160 + 144 = 304$ and $z_T = (160 dot 20 + 144 dot 2) \/ 304 = 11.474$. An equal angle is symmetrical about the 45° line, so $I_(1,2) = I_y plus.minus |I_(y z)|$: $46081 + 27284 = 73365$ and $46081 - 27284 = 18797$.],
  limits: [The weakest axis has only 41 % of Iy. For flexural buckling with the same effective length in all directions, I2 decides and not Iy; other modes of buckling need their own check. Write 45 into the angle of #ui("Custom axis") and move it to the centroid to see the same values there.],
)
#picture("section_angle", [The angle with its principal axes.], width: 42%)

= Thin-walled sections

== Channel and its shear centre
#let r = "channel"
#task(
  [A channel bent from a 1 mm sheet, web 100 and flanges 50 measured on the midline. Where must a vertical load act so that it does not twist?],
  steps: [#path("Insert", "Draw line with thickness") with the outline text\ `50 0`, `0 0`, `0 100`, `50 100`, one node per line, thickness 1, material on both sides.],
  result: [The shear centre is at yS = #val(r, "y_sc", digits: 2, unit: "mm"), so #val(r, "y_sc", digits: 2, scale: -1.0, unit: "mm") behind the web. Iω = #val(r, "Iw", scale: 1e-6, digits: 2) · 10⁶ mm⁶, IT = #val(r, "IT_joined", digits: 2, unit: "mm⁴"). The heading says #ui("midline method").],
  why: [$e = 3 b^2 \/ (h + 6 b) = 3 dot 50^2 \/ 400 = 18.75$, $quad I_T = (50 + 100 + 50) dot 1^3 \/ 3 = 66.67$ and $ I_omega = (b^3 h^2 t) / 12 dot (3 b + 2 h) / (6 b + h) = (50^3 dot 100^2) / 12 dot 350 / 400 = 91.15 dot 10^6. $],
  limits: [The shear centre is outside the material, on the other side of the web than the flanges. A bracket on the back of the web can bring the load to it.],
)
#picture("section_channel", [The channel. The shear centre is outside the picture, to the left of the web.], width: 26%)

== Closed box and the same box with a slit
#let r = "box"
#let s = "slit"
#task(
  [A box 100 × 60 with 1 mm walls. What does a 1 mm slit in one wall do to its torsional stiffness?],
  steps: [A line with thickness. The closed box goes through the four corners and back to the first one. The slit box starts at `0 31`, passes the four corners and ends at `0 32`.],
  result: [Closed box IT = #val(r, "IT_joined", unit: "mm⁴"), slit box IT = #val(s, "IT_joined", digits: 1, unit: "mm⁴"). Iy hardly changes, #val(r, "Iy") against #val(s, "Iy", unit: "mm⁴").],
  why: [Bredt: $4 A_m^2 t \/ L = 4 dot 6000^2 dot 1 \/ 320 = 450000$, and the wall itself adds $320 dot 1^3 \/ 3 = 107$. With the slit only the second part remains, $319 \/ 3 = 106.3$.],
  limits: [The stiffness falls about four thousand times, although the area falls by 0.3 %. Always check that a box you mean to be closed really is. The warning about gaps compares different parts, so it does not find a slit between two ends of one line. Tick #ui("closed") for a closed line, and be suspicious of an IT that is too small.],
)

== Bent channel driven by dimensions
#let r = "folded"
#let s = "folded_3"
#task(
  [A bent channel 50 × 30, sheet 2 mm, inner radius 3 mm, drawn as an outline. Make the thickness a parameter and change it to 3 mm.],
  steps: [Parameters `b` 50, `h` 30, `t` 2, `r` 3. Draw the outline, double-click it and press #ui("Find constraints in the drawing"). The program finds the horizontal, vertical, tangent and concentric relations. Dimension the width `b` and both heights `h`, and write `r` for the inner and `r + t` for the outer radii. Then write 3 into `t`.],
  result: [A = #val(r, "A", digits: 2, unit: "mm²") for t = 2 and #val(s, "A", digits: 2, unit: "mm²") for t = 3. Iy grows from #val(r, "Iy") to #val(s, "Iy", unit: "mm⁴") and IT from #val(r, "IT_joined", digits: 1) to #val(s, "IT_joined", digits: 1, unit: "mm⁴").],
  why: [The midline has two straight flanges $h - r - t$, a straight web $b - 2(r + t)$ and two quarter circles of radius $r + t\/2$: $ A = t (b - 2(r + t) + 2(h - r - t) + pi (r + t\/2)). $ For t = 2 this is $2 (40 + 50 + 12.566) = 205.13$, for t = 3 it is $3 (38 + 48 + 14.137) = 300.41$.],
  limits: [No thickness is dimensioned. It follows from the concentric arcs and the tangent walls, which is how a bent sheet behaves. The same procedure turns an outline imported from CAD into a parametric profile.],
)
#picture("sketch", [The outline with its dimensions and constraint marks: H horizontal, V vertical, T tangent, two circles concentric.], width: 74%)

== Skin of a half circle
#let r = "half_circle"
#task(
  [A half-circular skin with the radius 600 and thickness 1.2, open at the top. Where are its centroid and shear centre?],
  steps: [A line with thickness with the text `-600 0` and `arc 600 0 r 600`.],
  result: [A = #val(r, "A", digits: 1, unit: "mm²"), centroid zT = #val(r, "cz", digits: 1, unit: "mm"), shear centre zS = #val(r, "z_sc", digits: 1, unit: "mm"), IT = #val(r, "IT_joined", digits: 1, unit: "mm⁴").],
  why: [$A = pi dot 600 dot 1.2 = 2262$. The centroid of a thin half circle is $2 R \/ pi = 382.0$ below the centre and the shear centre $4 R \/ pi = 763.9$, below the skin. $I_T = pi R t^3 \/ 3 = 1085.7$.],
  limits: [An open skin has almost no torsional stiffness of its own. A closing floor changes that by orders of magnitude, as the fuselage tub below shows.],
)

= Shipped examples

== Stringer with straps
#let r = "stringer"
#let s = "stringer_5"
#task(
  [An extruded angle 40 × 40 × 4 with two flat straps and a bent angle 20 × 20 × 1.5 on the outside. What does a thicker first strap bring?],
  steps: [#path("File", "Examples", "Stringer with straps"). The first strap has the thickness `t1`; the other parts lie on it one after another. Change `t1` from 3 to 5.],
  result: [The values before and after the change:
    #figure(data-table(columns: (1fr, auto, auto), align: (left, right, right),
      table.header([*Quantity*], [*t1 = 3 mm*], [*t1 = 5 mm*]),
      [A [mm²]], val(r, "A", digits: 2), val(s, "A", digits: 2),
      [centroid yT, zT [mm]], [#val(r, "cy", digits: 3), #val(r, "cz", digits: 3)], [#val(s, "cy", digits: 3), #val(s, "cz", digits: 3)],
      [Iy, Iz [mm⁴]], [#val(r, "Iy"), #val(r, "Iz")], [#val(s, "Iy"), #val(s, "Iz")],
      [I1, I2 [mm⁴]], [#val(r, "I1"), #val(r, "I2")], [#val(s, "I1"), #val(s, "I2")],
      [IT, ΣIT [mm⁴]], [#val(r, "IT_joined"), #val(r, "IT_separate")], [#val(s, "IT_joined"), #val(s, "IT_separate")],
    ), caption: [The shipped stringer with two thicknesses of the first strap.])
  ],
  why: [The area needs no integration: the extruded angle 300.566 (304 plus the fillet 3.434 minus the toes 6.867), the straps $30 dot 3 + 25 dot 2 = 140$ and the bent angle $1.5 dot (2 dot 15.5 + pi\/2 dot 3.75) = 55.336$. Together 495.90. The 2 mm of the change add $30 dot 2 = 60$.],
  limits: [One number changed one part and moved two others, because they are anchored to each other. The centroid moved towards the straps.],
)
#picture("section_stringer", [The shipped stringer.], width: 48%)

== Fuselage tub
#let r = "tub"
#let s = "tub_2"
#task(
  [A skin 1.2 mm thick, 1200 wide and 600 high, with a bottom in the shape of a half ellipse. It is closed by a floor of 1.5 mm and stiffened by eight hats, six Z profiles and two edge angles. How stiff is it in torsion, and what would a 2 mm skin bring?],
  steps: [#path("File", "Examples", "Fuselage tub"). The parameters are the half width `w` = 600, the depth `h` = 450 of the elliptical bottom and the skin thickness `t`. The hats and Z profiles are arrays anchored to the skin and the floor.],
  result: [For t = 1.2 the area is #val(r, "A", digits: 1, unit: "mm²"), IT = #val(r, "IT_joined", scale: 1e-6, digits: 1) · 10⁶ mm⁴ and ΣIT = #val(r, "IT_separate", scale: 1e-6, digits: 3) · 10⁶ mm⁴. For t = 2 the area is #val(s, "A", digits: 1, unit: "mm²") and IT = #val(s, "IT_joined", scale: 1e-6, digits: 1) · 10⁶ mm⁴.],
  why: [The skin below the floor and the floor form one closed cell. Take only these two, without the hats, Z profiles and edge angles. On the midlines the half ellipse has the semi-axes 599.4 and 449.4 and the floor lies 49.25 above it, so $A_m = pi\/2 dot 599.4 dot 449.4 + 1198.8 dot 49.25 = 482167$. The skin is 1655.9 long in the ellipse and 20 on each side; above that it is doubled by the flange of the floor for 29.25, together 2.7 thick: $ sum L/t = 1695.9 / 1.2 + 58.5 / 2.7 + 1198.8 / 1.5 = 2234.1, quad I_T = (4 A_m^2) / (sum L \/ t) = 416.2 dot 10^6. $ The program gives #val("tub_cell", "IT_joined", scale: 1e-6, digits: 1) · 10⁶ for the same two parts. The stiffeners add the rest. The skin became 1.67 times thicker, but the floor did not, so IT grows less than that: #shown(number(s, "IT_joined") / number(r, "IT_joined"), 2) times.],
  limits: [The parts are counted as joined along the whole contact; the pitch and stiffness of rivets are not considered. ΣIT shows the other idealized limit, where the cell is not closed at all.],
)
#picture("section_tub", [The fuselage tub.], width: 74%)

== Wing section from STEP
#let r = "wing"
#let s = "wing_core"
#task(
  [A STEP file holds the curves of a wing section with the chord 400: the airfoil, a rectangular spar box 55 × 40 and a tube of diameter 24. The airfoil does not quite close at the trailing edge.],
  steps: [#path("File", "Examples", "Wing section from STEP"). The dialog finds the plane X = 1500 and three groups of curves. It reports a gap of 0.05 mm at the trailing edge. First insert only the two closed outlines, then repeat the import with #ui("Join gaps up to [mm]") set to 0.06.],
  result: [The box and the tube, taken as full shapes, have A = #val(r, "A", digits: 2, unit: "mm²") and Iy = #val(r, "Iy", unit: "mm⁴"). With the gap joined, the airfoil becomes one outline with two holes, a foam core, with A = #val(s, "A", digits: 1, unit: "mm²") and Iy = #val(s, "Iy", unit: "mm⁴").],
  why: [Both inner shapes lie on z = 6, so $A = 55 dot 40 + pi dot 12^2 = 2652.39$ and $I_y = 55 dot 40^3 \/ 12 + pi dot 12^4 \/ 4 = 293333 + 16286 = 309619$.],
  limits: [Ends within 0.002 mm are the same point for the program. A larger gap stays open until you ask for it to be joined. The dialog shows its size and place when it is shorter than a tenth of the outline. Check the preview, because an open skin and a closed one differ in torsion by orders of magnitude. Two shapes that do not touch have no common torsion constant beyond the sum of their own.],
)
#picture("cad", [The import dialog. The gap at the trailing edge is circled.], width: 88%)

== Fuselage section from Nastran
#let r = "ring"
#let s = "ring_skin"
#task(
  [A Nastran model of a fuselage section, radius 1000, with a skin of 1.2 mm, nine Z stringers of 1.6 mm, frames and two floor beams. What are the properties of the cut at X = 250?],
  steps: [#path("File", "Examples", "Fuselage section from Nastran"). Choose #ui("Section plane") perpendicular to axis X and the position 250, then #ui("Insert"). For the skin alone, switch off the stringers and the beams in the list before inserting.],
  result: [The whole section has A = #val(r, "A", digits: 1, unit: "mm²"), Iy = #val(r, "Iy", scale: 1e-9, digits: 3) · 10⁹ mm⁴ and IT = #val(r, "IT_joined", scale: 1e-9, digits: 3) · 10⁹ mm⁴. The skin alone has A = #val(s, "A", digits: 1, unit: "mm²") and Iy = #val(s, "Iy", scale: 1e-9, digits: 3) · 10⁹ mm⁴.],
  why: [The skin of the model is a polygon with the length 6275.2, so $A = 6275.2 dot 1.2 = 7530.2$. A full ring has $I_y = pi R^3 t = 3.770 dot 10^9$, and the polygon is a little smaller. Bredt with the area of the polygon $A_m = 3.1257 dot 10^6$ gives $I_T = 4 A_m^2 t \/ L = 7.473 dot 10^9$.],
  limits: [The stringers and beams add bending stiffness, but almost nothing to torsion, which is carried by the closed skin. The frame at X = 250 lies in the plane of the cut. It has no nodes on both sides of the plane, so it is not taken over. The skin and stringers are one wall network, whose area is a sum of lengths times thicknesses as in the solver. The two floor beams are separate I sections that do not touch the skin, so the shear centre of the whole section is #ui("not computed").],
)
#picture("cut", [The plane cut through the Nastran model.], width: 92%)

= What the examples do not show

No example contains a stress, a load or a strength. SECTIONER ends with the properties of the section. The next step, internal loads and stresses along a beam, belongs to BEAMER or to your own calculation.
