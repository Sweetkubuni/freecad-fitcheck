"""Headless tests for the FitCheck core.

Run with:  "C:\\Program Files\\FreeCAD 1.0\\bin\\FreeCADCmd.exe" run_tests.py
"""

import math
import os
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, "..", "freecad-workbench", "FitCheck"))

import FreeCAD as App  # noqa: E402
import Part  # noqa: E402

from freecad_fitcheck import fitcheck  # noqa: E402

FAILURES = []
_T0 = time.time()


def expect(name, cond, detail=""):
    print("%s  %s  %s" % ("PASS" if cond else "FAIL", name, detail))
    if not cond:
        FAILURES.append(name)


def circle_edge(shape, radius, z):
    for e in shape.Edges:
        if isinstance(e.Curve, Part.Circle) \
                and abs(e.Curve.Radius - radius) < 1e-6 \
                and abs(e.Vertexes[0].Point.z - z) < 1e-6:
            return e
    raise RuntimeError("no circle r=%s at z=%s" % (radius, z))


# --- bodies ------------------------------------------------------------
plate = Part.makeBox(40, 40, 5).cut(
    Part.makeCylinder(6, 5, App.Vector(20, 20, 0)))
shaft = Part.makeCylinder(5, 20, App.Vector(100, 0, 0))
hole_edge = circle_edge(plate, 6, 5)
shaft_edge = circle_edge(shaft, 5, 20)

# 1: d10 shaft into d12 hole -> gap 1.0 -> green
r = fitcheck.check(plate, [hole_edge], shaft, [shaft_edge], 0.1)
expect("shaft-in-hole green",
       r["verdict"] == "green" and abs(r["clearance"] - 1.0) < 1e-3,
       "clearance=%.4f verdict=%s" % (r["clearance"], r["verdict"]))

# 2: reversed -> interference 1.0 -> red
r = fitcheck.check(shaft, [shaft_edge], plate, [hole_edge], 0.1)
expect("hole-in-shaft red",
       r["verdict"] == "red" and abs(r["clearance"] + 1.0) < 5e-3,
       "clearance=%.4f verdict=%s" % (r["clearance"], r["verdict"]))

# 3: 10x10 square (via face pick) into d14.2 circle -> gap 0.0289 -> blue
box = Part.makeBox(10, 10, 5)
top_face = [f for f in box.Faces if abs(f.CenterOfMass.z - 5) < 1e-9][0]
ring = Part.Wire([Part.makeCircle(7.1)])
r = fitcheck.check(ring, [ring], box, [top_face], 0.1)
gap = 7.1 - 5.0 * math.sqrt(2.0)
expect("square-in-circle blue",
       r["verdict"] == "blue" and abs(r["clearance"] - gap) < 1e-3,
       "clearance=%.4f expected=%.4f verdict=%s"
       % (r["clearance"], gap, r["verdict"]))

# same pair with a looser idea of tolerance -> green
r = fitcheck.check(ring, [ring], box, [top_face], 0.02)
expect("square-in-circle green at tol 0.02", r["verdict"] == "green",
       "clearance=%.4f verdict=%s" % (r["clearance"], r["verdict"]))

# 4: 20x4 rectangle, rotated/tilted in space, into a 21x5 hole -> the
# principal-axis alignment must recover the 30 deg twist -> gap 0.5
def rect_wire(hx, hy):
    return Part.makePolygon([
        App.Vector(-hx, -hy, 0), App.Vector(hx, -hy, 0),
        App.Vector(hx, hy, 0), App.Vector(-hx, hy, 0),
        App.Vector(-hx, -hy, 0)])

inner = rect_wire(10.0, 2.0)
inner.rotate(App.Vector(0, 0, 0), App.Vector(0, 0, 1), 30)
inner.rotate(App.Vector(0, 0, 0), App.Vector(1, 0, 0), 15)
inner.translate(App.Vector(5, -3, 40))
outer = rect_wire(10.5, 2.5)
r = fitcheck.check(outer, [outer], inner, [inner], 0.1)
expect("rotated-rect green",
       r["verdict"] == "green" and abs(r["clearance"] - 0.5) < 1e-3,
       "clearance=%.4f angle=%.1f verdict=%s"
       % (r["clearance"], r["angle"], r["verdict"]))

# 5: 10x10 square (two-edge loop pick) into d13 circle -> corners poke
# out by 7.071-6.5=0.571 -> red
top_edges = [e for e in box.Edges
             if all(abs(v.Point.z - 5) < 1e-9 for v in e.Vertexes)]
small_ring = Part.Wire([Part.makeCircle(6.5)])
r = fitcheck.check(small_ring, [small_ring], box, top_edges[:2], 0.1)
pen = 5.0 * math.sqrt(2.0) - 6.5
expect("square-in-small-circle red",
       r["verdict"] == "red" and abs(r["clearance"] + pen) < 0.02,
       "clearance=%.4f expected=%.4f verdict=%s"
       % (r["clearance"], -pen, r["verdict"]))

# 6: identical circles -> clearance 0 -> blue
c1 = Part.Wire([Part.makeCircle(5)])
c2 = Part.Wire([Part.makeCircle(5, App.Vector(30, 40, 7))])
r = fitcheck.check(c1, [c1], c2, [c2], 0.1)
expect("identical-circles blue",
       r["verdict"] == "blue" and abs(r["clearance"]) < 1e-6,
       "clearance=%.6f verdict=%s" % (r["clearance"], r["verdict"]))

# two-edge pick must resolve to the 10x10 top loop, not a side face
loop = fitcheck.loop_from_selection(box, top_edges[:2])
expect("two-edge loop resolution",
       abs(Part.Face(loop.wire).Area - 100.0) < 1e-6,
       "area=%.2f | %s" % (Part.Face(loop.wire).Area, loop.desc))

# 7: insertion placement seats the shaft coaxially in the hole
r = fitcheck.check(plate, [hole_edge], shaft, [shaft_edge], 0.1)
plc = fitcheck.insertion_placement(r)
ghost = shaft.copy()
ghost.transformShape(plc.toMatrix())
centers = [e.Curve.Center for e in ghost.Edges
           if isinstance(e.Curve, Part.Circle)]
coaxial = all(abs(c.x - 20) < 1e-6 and abs(c.y - 20) < 1e-6
              for c in centers)
seated = any(abs(c.z - 5) < 1e-6 for c in centers)
expect("insertion coaxial and seated", coaxial and seated,
       "centers=%s" % [(round(c.x, 3), round(c.y, 3), round(c.z, 3))
                       for c in centers])

# flip mirrors the body to the other side of the loop plane (z=5)
ghost2 = shaft.copy()
ghost2.transformShape(fitcheck.insertion_placement(r, flip=True).toMatrix())
b1, b2 = ghost.BoundBox, ghost2.BoundBox
expect("flip mirrors insertion side",
       abs((5 - b1.ZMin) - (b2.ZMax - 5)) < 1e-6
       and abs((b1.ZMax - 5) - (5 - b2.ZMin)) < 1e-6,
       "z1=[%.2f,%.2f] z2=[%.2f,%.2f]"
       % (b1.ZMin, b1.ZMax, b2.ZMin, b2.ZMax))

# 8: loose fits -> yellow when the widest gap exceeds max_gap
# d10 shaft in d12 hole: uniform 1.0 mm gap, way past a 0.4 mm limit
r = fitcheck.check(plate, [hole_edge], shaft, [shaft_edge], 0.1, 0.4)
expect("loose shaft yellow",
       r["verdict"] == "yellow" and abs(r["gap_max"] - 1.0) < 5e-3,
       "gap=%.4f..%.4f verdict=%s"
       % (r["clearance"], r["gap_max"], r["verdict"]))

# d11.7 shaft in d12 hole: 0.15 mm all around -> inside the 0.15/0.40
# band -> green
snug = Part.makeCylinder(5.85, 20, App.Vector(140, 0, 0))
snug_edge = circle_edge(snug, 5.85, 20)
r = fitcheck.check(plate, [hole_edge], snug, [snug_edge], 0.15, 0.4)
expect("snug shaft green",
       r["verdict"] == "green" and abs(r["gap_max"] - 0.15) < 5e-3,
       "gap=%.4f..%.4f verdict=%s"
       % (r["clearance"], r["gap_max"], r["verdict"]))

# round pin d10 in an 11x11 square hole: min gap 0.5 is fine, but the
# corners leave a 1.96 mm gap -> yellow (loose in a direction)
sq_hole = rect_wire(5.5, 5.5)
pin = Part.Wire([Part.makeCircle(5.0)])
r = fitcheck.check(sq_hole, [sq_hole], pin, [pin], 0.1, 0.4)
corner_gap = 5.5 - 5.0 / math.sqrt(2.0)
expect("pin-in-square yellow",
       r["verdict"] == "yellow" and abs(r["gap_max"] - corner_gap) < 0.02,
       "gap=%.4f..%.4f expected_max=%.4f verdict=%s"
       % (r["clearance"], r["gap_max"], corner_gap, r["verdict"]))

# tight beats loose: square peg in d14.2 circle is blue even though
# the mid-edge gap (2.1 mm) is over the loose limit
r = fitcheck.check(ring, [ring], box, [top_face], 0.1, 0.4)
expect("tight beats loose", r["verdict"] == "blue",
       "gap=%.4f..%.4f verdict=%s"
       % (r["clearance"], r["gap_max"], r["verdict"]))

# max_gap omitted -> loose check off, wide fit stays green
r = fitcheck.check(plate, [hole_edge], shaft, [shaft_edge], 0.1)
expect("no max_gap stays green", r["verdict"] == "green",
       "verdict=%s" % r["verdict"])

# 9: irregular shapes -------------------------------------------------

def poly(pts, close=True):
    vs = [App.Vector(x, y, 0) for x, y in pts]
    if close:
        vs.append(vs[0])
    return Part.makePolygon(vs)

# An L-shaped part in an L-shaped pocket 0.4 mm larger all round.  The
# centroids do NOT coincide when the profiles are seated, so this only
# passes if the search optimises the offset as well as the rotation.
L_OUTER = [(0, 0), (30, 0), (30, 12), (12, 12), (12, 30), (0, 30)]
L_INNER = [(0.4, 0.4), (29.6, 0.4), (29.6, 11.6), (11.6, 11.6),
           (11.6, 29.6), (0.4, 29.6)]
l_hole = poly(L_OUTER)
l_part = poly(L_INNER)
r = fitcheck.check(l_hole, [l_hole], l_part, [l_part], 0.1, 1.0)
expect("L-shape in L-pocket green",
       r["verdict"] == "green" and abs(r["clearance"] - 0.4) < 0.02,
       "gap=%.4f..%.4f angle=%.1f offset=(%.3f,%.3f) verdict=%s"
       % (r["clearance"], r["gap_max"], r["angle"],
          r["offset"][0], r["offset"][1], r["verdict"]))

# The same L-part, rotated 137 deg and shifted, must still be found.
l_part2 = l_part.copy()
l_part2.rotate(App.Vector(0, 0, 0), App.Vector(0, 0, 1), 137)
l_part2.translate(App.Vector(60, -25, 0))
r = fitcheck.check(l_hole, [l_hole], l_part2, [l_part2], 0.1, 1.0)
expect("L-shape found under rotation",
       r["verdict"] == "green" and abs(r["clearance"] - 0.4) < 0.02,
       "gap=%.4f..%.4f angle=%.1f verdict=%s"
       % (r["clearance"], r["gap_max"], r["angle"], r["verdict"]))

# This L-part's arm reaches 0.3 mm past the pocket's inner corner, but
# the arm itself (11.9 mm) is still thinner than the pocket arm (12 mm),
# so it DOES fit once shifted down - only a search over position finds
# that, centroid alignment alone reports interference.
L_OFF = [(0.4, 0.4), (29.6, 0.4), (29.6, 12.3), (11.6, 12.3),
         (11.6, 29.6), (0.4, 29.6)]
l_off = poly(L_OFF)
r = fitcheck.check(l_hole, [l_hole], l_off, [l_off], 0.1, 1.0)
expect("off-centre L found by repositioning",
       r["verdict"] != "red" and r["clearance"] >= 0.0,
       "gap=%.4f offset=(%.3f,%.3f) verdict=%s"
       % (r["clearance"], r["offset"][0], r["offset"][1], r["verdict"]))

# An arm genuinely thicker than the pocket's 12 mm arms cannot fit at
# any rotation or position.
L_FAT = [(0.4, 0.4), (29.6, 0.4), (29.6, 13.0), (11.6, 13.0),
         (11.6, 29.6), (0.4, 29.6)]
l_fat = poly(L_FAT)
r = fitcheck.check(l_hole, [l_hole], l_fat, [l_fat], 0.1, 1.0)
expect("too-fat L red",
       r["verdict"] == "red",
       "clearance=%.4f verdict=%s" % (r["clearance"], r["verdict"]))

# A part that only fits one way round: a keyed (D-shaped) profile in a
# keyed hole.  Rotating it 180 deg would jam the flat against the arc.
def keyed(radius, flat):
    circle = Part.makeCircle(radius, App.Vector(0, 0, 0),
                             App.Vector(0, 0, 1),
                             math.degrees(math.acos(flat / radius)),
                             360 - math.degrees(math.acos(flat / radius)))
    v = circle.Vertexes
    return Part.Wire([circle, Part.makeLine(v[-1].Point, v[0].Point)])

r = fitcheck.check(keyed(10.0, 6.0), [keyed(10.0, 6.0)],
                   keyed(9.8, 5.8), [keyed(9.8, 5.8)], 0.1, 1.0)
expect("keyed profile fits", r["verdict"] in ("green", "yellow"),
       "gap=%.4f..%.4f angle=%.1f verdict=%s"
       % (r["clearance"], r["gap_max"], r["angle"], r["verdict"]))

# 10: multi-edge selection on real bodies ------------------------------

# A plate with a rectangular hole.  Selecting the TOP FACE as the hole
# must resolve to the hole, not to the plate's outline.
slot_plate = Part.makeBox(60, 40, 6).cut(
    Part.makeBox(20, 12, 6, App.Vector(20, 14, 0)))
top = [f for f in slot_plate.Faces
       if abs(f.CenterOfMass.z - 6) < 1e-9 and f.Area > 100][0]
loop = fitcheck.loop_from_selection(slot_plate, [top], "outer")
expect("face with hole -> the hole (outer role)",
       abs(Part.Face(loop.wire).Area - 240.0) < 1e-6,
       "area=%.1f | %s" % (Part.Face(loop.wire).Area, loop.desc))
loop = fitcheck.loop_from_selection(slot_plate, [top], "inner")
expect("face with hole -> outline (inner role)",
       abs(Part.Face(loop.wire).Area - 2400.0) < 1e-6,
       "area=%.1f | %s" % (Part.Face(loop.wire).Area, loop.desc))

# All four edges of that rectangular hole select the same loop.
slot_edges = [e for e in top.Edges
              if all(20 - 1e-6 <= v.Point.x <= 40 + 1e-6
                     and 14 - 1e-6 <= v.Point.y <= 26 + 1e-6
                     for v in e.Vertexes)]
loop = fitcheck.loop_from_selection(slot_plate, slot_edges, "outer")
expect("four edges of a rectangular hole",
       len(slot_edges) == 4
       and abs(Part.Face(loop.wire).Area - 240.0) < 1e-6,
       "n=%d area=%.1f | %s"
       % (len(slot_edges), Part.Face(loop.wire).Area, loop.desc))

# A 19.7 x 11.7 peg into that 20 x 12 hole -> 0.15 mm all round.
peg = Part.makeBox(19.7, 11.7, 10, App.Vector(200, 0, 0))
peg_top = [f for f in peg.Faces if abs(f.CenterOfMass.z - 10) < 1e-9][0]
r = fitcheck.check(slot_plate, [top], peg, [peg_top], 0.15, 0.4)
expect("rect peg in rect hole green",
       r["verdict"] == "green" and abs(r["clearance"] - 0.15) < 5e-3,
       "gap=%.4f..%.4f verdict=%s"
       % (r["clearance"], r["gap_max"], r["verdict"]))

# Selecting the cylindrical WALL of a hole resolves to its rim.
wall = [f for f in plate.Faces
        if not isinstance(f.Surface, Part.Plane)][0]
loop = fitcheck.loop_from_selection(plate, [wall], "outer")
expect("cylindrical hole wall -> rim",
       abs(Part.Face(loop.wire).Area - math.pi * 36.0) < 1e-3,
       "area=%.2f | %s" % (Part.Face(loop.wire).Area, loop.desc))

# Edges that form a closed chain but are not one wire of any body.
chain = [Part.makeLine(App.Vector(0, 0, 0), App.Vector(10, 0, 0)),
         Part.makeLine(App.Vector(10, 0, 0), App.Vector(10, 6, 0)),
         Part.makeLine(App.Vector(10, 6, 0), App.Vector(0, 6, 0)),
         Part.makeLine(App.Vector(0, 6, 0), App.Vector(0, 0, 0))]
loop = fitcheck.loop_from_selection(Part.Compound(chain), chain, "inner")
expect("loose edges forming a closed chain",
       abs(Part.Face(loop.wire).Area - 60.0) < 1e-6,
       "area=%.2f | %s" % (Part.Face(loop.wire).Area, loop.desc))

# 11: unusable selection -> clear error
line = Part.makeLine(App.Vector(0, 0, 0), App.Vector(1, 0, 0))
try:
    fitcheck.loop_from_selection(line, [line])
    expect("open-edge rejected", False, "no exception raised")
except fitcheck.FitCheckError as ex:
    expect("open-edge rejected", True, str(ex))

# edges from two different loops -> clear error
mixed = [slot_edges[0], [e for e in top.Edges if e not in slot_edges][0]]
try:
    fitcheck.loop_from_selection(slot_plate, mixed)
    expect("edges from two loops rejected", False, "no exception raised")
except fitcheck.FitCheckError as ex:
    expect("edges from two loops rejected", True, str(ex))

print()
print("elapsed %.1f s" % (time.time() - _T0))
if FAILURES:
    print("%d FAILURE(S): %s" % (len(FAILURES), ", ".join(FAILURES)))
else:
    print("ALL TESTS PASSED")
