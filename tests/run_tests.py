"""Headless tests for the FitCheck core.

Run with:  "C:\\Program Files\\FreeCAD 1.0\\bin\\FreeCADCmd.exe" run_tests.py
"""

import math
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, "..", "freecad-workbench", "FitCheck"))

import FreeCAD as App  # noqa: E402
import Part  # noqa: E402

from freecad_fitcheck import fitcheck  # noqa: E402

FAILURES = []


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

# two-edge pick must resolve to the 10x10 top loop, not a side face
loop = fitcheck.loop_from_selection(box, top_edges[:2])
expect("two-edge loop disambiguation",
       abs(Part.Face(loop).Area - 100.0) < 1e-6,
       "area=%.2f" % Part.Face(loop).Area)

# 6: identical circles -> clearance 0 -> blue
c1 = Part.Wire([Part.makeCircle(5)])
c2 = Part.Wire([Part.makeCircle(5, App.Vector(30, 40, 7))])
r = fitcheck.check(c1, [c1], c2, [c2], 0.1)
expect("identical-circles blue",
       r["verdict"] == "blue" and abs(r["clearance"]) < 1e-6,
       "clearance=%.6f verdict=%s" % (r["clearance"], r["verdict"]))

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

# 9: unusable selection -> clear error
line = Part.makeLine(App.Vector(0, 0, 0), App.Vector(1, 0, 0))
try:
    fitcheck.loop_from_selection(line, [line])
    expect("open-edge rejected", False, "no exception raised")
except fitcheck.FitCheckError as ex:
    expect("open-edge rejected", True, str(ex))

print()
if FAILURES:
    print("%d FAILURE(S): %s" % (len(FAILURES), ", ".join(FAILURES)))
else:
    print("ALL TESTS PASSED")
