#import "style.typ": *
#show: manual.with(title: "Quick Guide", subtitle: "One riveted section from the first part to the result", depth: 1)
#let a = "quick"
#let b = "quick_5"
#let gap = "quick_gap"

= Purpose of the guide

This guide goes once through the whole program on one small section. You insert an extruded angle, put two straps on it, read the results, change one thickness, and see what happens when the parts do not touch. It takes about ten minutes.

The section is a stringer: an angle 40 × 40 × 4 mm with a strap 30 mm wide on the outside of its web and a second strap, 25 × 2 mm, on top of the first one. The thickness of the first strap is a parameter, `t1`.

= The window

@window shows the program with the finished section.

#marked("window_quick", [The finished section with the first strap selected.], (
  (0.013, 0.30), (0.20, 0.095), (0.17, 0.26), (0.17, 0.865), (0.62, 0.35), (0.90, 0.10), (0.735, 0.90),
)) <window>

+ The shape toolbar: basic shapes, bent profiles, extruded profiles, a freely drawn outline and a line with thickness.
+ The list of parts.
+ The card of the selected part with its dimensions and position.
+ The parameters.
+ The canvas. Axis y points right, axis z points up. The red cross is the centroid, the diamond the shear centre and the dash-dotted lines are the principal axes.
+ The results.
+ The custom axis for the moments of area.

= The angle

+ Under #ui("Parameters") press #ui("+ Add parameter"). Name it `t1` and give it the value 3.
+ In the shape toolbar click #ui("Extruded L"). The first part lands at the origin and its card opens. Set its #ui("reference point") to #ui("heel") and y and z to 0.
+ Write the dimensions: height h 40, width b 40, web thickness tw 4, flange thickness tf 4, fillet radius r1 4. Confirm each with #kbd("Enter").

The results on the right follow every change. The radius of the toes is empty in the card, which means that it equals the thickness, as the hint in the field says.

= The straps

+ Click #ui("Rectangle"). The new part follows the cursor. Press #kbd("R") to turn it upright and bring it to the outside of the web. It snaps to the edge; a click puts it down.
+ In the card write the width b 30 and the height h `t1`. The field shows the value of the expression next to it.
+ Insert the second rectangle in the same way on the outer edge of the first strap, which is the top edge of that rectangle, and give it the width 25 and the height 2.
+ In the card of each strap set the #ui("reference point") to the middle of its bottom edge, #ui("along, measure") to #ui("from the middle"), and #ui("along"), #ui("out") and #ui("rotation °") to 0 with #ui("measure rotation from the edge") ticked. The straps are then centred and lie flat.

The card now says that the strap is measured from an edge of the angle. This is an anchor, not only a position: when the part below changes, the strap moves with it.

#picture("card_strap", [The card of the first strap. It is anchored to the outside of the web.], width: 40%)

= The results

The area is #val(a, "A", digits: 2, unit: "mm²"). It can be checked by hand: the straps have 30 · 3 + 25 · 2 = 140 mm². The angle has 40 · 4 + 36 · 4 = 304 mm², the fillet adds $(1 - pi\/4) dot 4^2 = 3.43$ mm² and the two rounded toes take away 6.87 mm². Together 440.57 mm².

Below the area are the moments of area about the centroid, the principal axes and the torsion. Torsion has two values:

- #ui("parts joined together"), IT = #val(a, "IT_joined", unit: "mm⁴"), treats the three parts as one body;
- #ui("parts not joined"), ΣIT = #val(a, "IT_separate", unit: "mm⁴"), lets each part twist on its own.

They are two idealized limits. The program does not know the rivets, so how the real joint behaves is for you to assess.

= The change

Write 5 instead of 3 into the parameter `t1`. The first strap grows, the second one moves outwards with it and the results are computed again.

#figure(
  data-table(columns: (1fr, auto, auto, 1.2fr), align: (left, right, right, left),
    table.header([*Quantity*], [*t1 = 3 mm*], [*t1 = 5 mm*], [*Reason*]),
    [A [mm²]], val(a, "A", digits: 2), val(b, "A", digits: 2), [30 · 2 = 60 mm² more],
    [Iy [mm⁴]], val(a, "Iy"), val(b, "Iy"), [the strap is upright, so it adds to Iy as well],
    [Iz [mm⁴]], val(a, "Iz"), val(b, "Iz"), [the outer strap lies farther from the centroid],
    [IT [mm⁴]], val(a, "IT_joined"), val(b, "IT_joined"), [the joined section is thicker],
    [ΣIT [mm⁴]], val(a, "IT_separate"), val(b, "IT_separate"), [only the first strap changed],
  ),
  caption: [The section before and after the change of one parameter.],
)

Press #kbd("Ctrl+Z") to take the change back.

= Parts that do not touch

Select the first strap and write 0.05 into the field #ui("out"). The strap is now 0.05 mm away from the web. On the canvas nothing seems to change, but the program marks the place and lists it below the results.

#picture("window_gap", [A gap of 0.05 mm. The orange circle shows where it is.])

The area did not change. IT fell from #val(a, "IT_joined") to #val(gap, "IT_joined", unit: "mm⁴"), because the strap no longer works together with the angle. The shear centre, the warping constant and the shear areas are #ui("not computed"): they make sense only for a section in one piece. Hover over the value to read the reason.

If the gap is meant to be there, press #ui("Intended") and the message disappears. Here it is a mistake, so press #kbd("Ctrl+Z").

= Saving and passing on

- #path("File", "Save") writes a `.sect` file with all parts, anchors, expressions and parameters.
- #ui("Copy") above the results puts the table on the clipboard for a spreadsheet.
- BEAMER opens the `.sect` file directly and computes the properties again from its outline. #path("File", "Save for BEAMER") writes only that outline.

= Where to go next

- The _User Guide_ describes every part of the program.
- The _Worked Examples_ solve twelve sections and check them by hand.
- The _Theory Manual_ gives the equations, their limits and the verification.
- #path("File", "Examples") opens a finished stringer, a fuselage tub, a wing section from STEP and a Nastran model.

#caution[A wrong section gives a precise wrong number. Look at the drawing, the list of warnings and at least one value checked by hand before you use a result.]
