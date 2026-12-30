# Changelog

## 1.0.1

- The program starts in English; Czech stays in *View → Jazyk / Language*
- Part names of the shipped examples follow the language of the program
- Four manuals in English as PDF: Quick Guide, User Guide, Worked Examples, Theory Manual

## 1.0.0

- Standalone Windows executable; `--check` lets a build verify itself
- Manual in Czech and English inside the program (`F1`), with contents and search
- Examples in the *File* menu
- Unexpected errors are reported and logged instead of passing silently
- Rounding noise in the product of inertia and centroid of symmetric sections is shown as zero
- Constraint marks stay next to their edges
- Wider results panel, program icon, licences of the libraries used

## 0.5.0

- Dimensions and constraints between nodes and edges of outlines and lines with thickness: lengths, distances,
  angles, radii, horizontal, vertical, parallel, perpendicular, tangent, equal, concentric, on edge, fixed
- Finds the constraints an imported outline already has, so that it can be driven by a few dimensions
- Dimensions are drawn on the canvas and edited in place; values accept expressions and parameters
- Conflicting and redundant constraints are refused with the reason; remaining degrees of freedom are shown
- Selection of several nodes and edges while editing an outline
- `.sect` version 5 for files with constraints; older versions still load

## 0.4.0

- Plane cut through a Nastran or Abaqus model: shells with offsets, tapered thickness and laminates, beams with
  described sections, includes, coordinate systems, parts and instances
- Structural elements that cannot be taken over are listed with their count and the reason
- Wall network: a part made of nodes and walls, summed as length × thickness like in the solver or merged
  to real areas; the torsion of a summed network comes straight from its walls
- Property thicknesses become parameters
- Rectangular tube
- Long thin extruded profiles can be analysed by midlines as well
- Faster snapping next to parts with many edges
- `.sect` version 4 for files with wall networks or rectangular tubes; older versions still load

## 0.3.0

- Import of section curves from STEP and IGES: lines, circles, ellipses and splines, in any unit
- Section planes are recognised; closed loops become outlines with holes, open ones lines with thickness
- Gaps in outlines are shown with their size and joined on request
- CATIA V5 macro that sends the selected curves to the running program
- Splines in outlines and lines: drawing through points, control handles, `bez` in the text format
- `.sect` version 3 for files with splines; versions 1 and 2 still load
- Lines with thickness accept joints that are only nearly tangent

## 0.2.0

- Sharp-cornered angle
- Results of boolean operations are selected, moved, turned and positioned as a whole; double-click enters them
- Free movement: releases an object from its anchors and keeps it from snapping
- Duplicate on the toolbar, context menu on the canvas
- Ellipse, elliptical ring and elliptical arcs in outlines
- Lines with thickness, open or closed, anchored along a single edge or a whole side
- Arrays along an edge, a whole side or a straight direction, by count or pitch; pieces can be shifted, omitted,
  detached and used as anchors
- Torsion, warping, shear centre and shear areas of thin-walled sections from wall midlines
- Fuselage tub example
- `.sect` version 2 for files with arrays, lines or ellipses; version 1 files still load

## 0.1.0

- Basic, bent and extruded shapes, free outlines with arcs and holes
- AND10133, AND10134, AND10136, AND10137 and AND10138 extrusion catalogue, user catalogue
- Anchoring to points and edges, parameters and expressions, undo history
- Drag and drop with snapping, typed distances, outline drawing and node editing
- Union, difference and intersection; gap, overlap and point-contact warnings
- Area, moments, principal axes, elastic and plastic moduli
- Torsion constant, warping constant, shear centre and shear areas by finite elements
- `.sect` files readable by BEAMER, separate BEAMER export
- Czech and English interface, grey, light and dark theme
