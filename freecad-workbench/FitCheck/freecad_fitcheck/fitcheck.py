"""Core fit-check math - importable headless (no GUI dependencies).

Given two closed planar edge loops, decide whether the profile bounded
by loop B ("inner", the part) fits inside the profile bounded by loop A
("outer", the hole).  The comparison is placement-independent: both
sections are mapped onto the XY plane about their area centroids and a
set of candidate rotations (principal-axis alignment plus 90 degree
steps) is tried; the orientation with the largest clearance wins.

Sign convention for the returned clearance (mm):
  > 0   B fits inside A with that much minimum gap
  = 0   the boundaries touch
  < 0   B pokes out of A by that much at the worst point
"""

import math

import FreeCAD as App
import Part

_SAMPLES = 240


class FitCheckError(RuntimeError):
    """Raised for unusable selections (open loops, non-planar, ...)."""


def loop_from_selection(shape, subs):
    """Return a closed wire for the selected sub-shapes of one body.

    subs is a list of sub-shapes: a single face (its outer boundary is
    used), a single closed wire, a closed edge (a circle), or one or
    more open edges - then the smallest closed planar loop of the body
    containing all of them is used.  An edge shared by two faces is
    ambiguous; select two edges of the loop (or the face) to pick the
    one you mean.
    """
    if not subs:
        raise FitCheckError("nothing selected")
    if len(subs) == 1:
        sub = subs[0]
        if isinstance(sub, Part.Face):
            return sub.OuterWire
        if isinstance(sub, Part.Wire):
            if not sub.isClosed():
                raise FitCheckError("the selected wire is not closed")
            return sub
    if not all(isinstance(s, Part.Edge) for s in subs):
        raise FitCheckError("select one face, or edge(s) of a single loop")
    if len(subs) == 1 and subs[0].isClosed():
        return Part.Wire([subs[0]])
    candidates = []
    for wire in shape.Wires:
        if not wire.isClosed():
            continue
        if not all(any(e.isSame(s) for e in wire.Edges) for s in subs):
            continue
        try:
            area = Part.Face(wire).Area  # also rejects non-planar wires
        except Exception:
            continue
        candidates.append((len(wire.Edges), area, wire))
    if not candidates:
        raise FitCheckError(
            "no closed planar loop of the body contains the selected "
            "edge(s); try selecting the face instead")
    candidates.sort(key=lambda c: (c[0], c[1]))
    return candidates[0][2]


def _planar_face(wire):
    try:
        face = Part.Face(wire)
    except Exception as ex:
        raise FitCheckError("loop is not planar (%s)" % ex)
    if not isinstance(face.Surface, Part.Plane):
        raise FitCheckError("loop does not bound a planar face")
    return face


def _plane_frame(wire):
    """(centroid, rotation) of the loop's plane; the rotation maps the
    plane normal onto +Z, so p_xy = rot * (p - centroid)."""
    face = _planar_face(wire)
    rot = App.Rotation(face.Surface.Axis, App.Vector(0.0, 0.0, 1.0))
    return face.CenterOfMass, rot


def map_to_xy(wire):
    """Copy of wire moved so its plane is z=0 and its centroid the origin."""
    center, rot = _plane_frame(wire)
    w = wire.copy()
    w.translate(center.negative())
    if abs(rot.Angle) > 1e-12:
        w.rotate(App.Vector(0, 0, 0), rot.Axis, math.degrees(rot.Angle))
    return w


def _principal_angle(face):
    """In-plane angle (rad) of the section's long principal axis, or None
    if the section is rotationally near-symmetric (circle, square, ...)."""
    try:
        pp = face.PrincipalProperties
        axes = [pp["FirstAxisOfInertia"], pp["SecondAxisOfInertia"],
                pp["ThirdAxisOfInertia"]]
        moments = [float(m) for m in pp["Moments"]]
    except Exception:
        return None
    inplane = [(m, a) for m, a in zip(moments, axes) if abs(a.z) < 0.7]
    if len(inplane) != 2:
        return None
    (m1, a1), (m2, a2) = inplane
    big = max(abs(m1), abs(m2))
    if big <= 0.0 or abs(m1 - m2) < 0.02 * big:
        return None
    axis = a1 if m1 < m2 else a2
    return math.atan2(axis.y, axis.x)


def _sample_points(wire):
    pts = [v.Point for v in wire.Vertexes]
    try:
        pts += wire.discretize(Number=_SAMPLES)
    except Exception:
        for e in wire.Edges:
            pts += e.discretize(
                Number=max(8, _SAMPLES // max(1, len(wire.Edges))))
    return pts


def _clearance(face_a, wire_a, face_b, wire_b):
    """Signed minimum clearance of B inside A (see module docstring)."""
    outside = face_b.cut(face_a)
    if outside.Area <= max(1e-9, 1e-6 * face_b.Area):
        return wire_a.distToShape(wire_b)[0]
    worst = 0.0
    for pt in _sample_points(wire_b):
        if face_a.isInside(pt, 1e-7, True):
            continue
        d = Part.Vertex(pt).distToShape(wire_a)[0]
        if d > worst:
            worst = d
    return -max(worst, 1e-9)


def check_loops(wire_a, wire_b, tolerance=0.1, max_gap=None):
    """Compare two closed loops; B (inner) against A (outer).

    tolerance is the minimum acceptable clearance; below it the fit is
    flagged tight (blue).  max_gap, if set and non-zero, is the loose
    limit: when the widest gap anywhere around B's boundary exceeds it,
    the fit is flagged loose (yellow).  Tight wins over loose.

    Returns a dict with keys: verdict ('green'/'blue'/'yellow'/'red'),
    clearance (minimum gap, signed), gap_max (widest gap, None when B
    does not fit), angle (deg, best orientation of B), tolerance,
    max_gap, area_outer, area_inner, wire_outer, wire_inner (both
    mapped to the XY plane, wire_inner in its best orientation).
    """
    frame_a = _plane_frame(wire_a)
    frame_b = _plane_frame(wire_b)
    wa = map_to_xy(wire_a)
    wb = map_to_xy(wire_b)
    fa = _planar_face(wa)
    fb0 = _planar_face(wb)

    angles = {0.0, 90.0, 180.0, 270.0}
    pa = _principal_angle(fa)
    pb = _principal_angle(fb0)
    if pa is not None and pb is not None:
        base = math.degrees(pa - pb)
        for k in range(4):
            angles.add(round((base + 90.0 * k) % 360.0, 6))

    best = None
    for ang in sorted(angles):
        wb2 = wb.copy()
        if ang:
            wb2.rotate(App.Vector(0, 0, 0), App.Vector(0, 0, 1), ang)
        fb2 = _planar_face(wb2)
        c = _clearance(fa, wa, fb2, wb2)
        if best is None or c > best[0]:
            best = (c, ang, wb2)
    clearance, angle, wb_best = best

    gap_max = None
    if clearance >= 0.0:
        gap_max = clearance
        for pt in _sample_points(wb_best):
            d = Part.Vertex(pt).distToShape(wa)[0]
            if d > gap_max:
                gap_max = d

    if clearance < 0.0:
        verdict = "red"
    elif clearance < tolerance:
        verdict = "blue"
    elif max_gap and gap_max is not None and gap_max > max_gap:
        verdict = "yellow"
    else:
        verdict = "green"
    return {
        "verdict": verdict,
        "clearance": clearance,
        "gap_max": gap_max,
        "angle": angle % 360.0,
        "tolerance": tolerance,
        "max_gap": max_gap,
        "area_outer": fa.Area,
        "area_inner": fb0.Area,
        "wire_outer": wa,
        "wire_inner": wb_best,
        "frame_outer": frame_a,
        "frame_inner": frame_b,
    }


def insertion_placement(result, flip=False):
    """Placement that moves the inner body from its current position to
    the 'inserted' position: loop B's plane made coincident with loop
    A's plane, centroids matched, using the best-fit rotation found by
    the check.  Apply it to a copy of the inner body's global shape.

    flip turns the body 180 deg about the loop plane for when the
    default lands on the wrong side of the hole.  (For non-symmetric
    sections the flipped profile is the mirror of the checked one.)
    """
    ca, ra = result["frame_outer"]
    cb, rb = result["frame_inner"]
    rot = App.Rotation(App.Vector(0, 0, 1), result["angle"])
    if flip:
        rot = App.Rotation(App.Vector(1, 0, 0), 180).multiply(rot)
    total = ra.inverted().multiply(rot).multiply(rb)
    return App.Placement(ca - total.multVec(cb), total)


def check(shape_a, subs_a, shape_b, subs_b, tolerance=0.1, max_gap=None):
    """Full check from two body shapes plus their selected sub-shapes."""
    return check_loops(loop_from_selection(shape_a, subs_a),
                       loop_from_selection(shape_b, subs_b),
                       tolerance, max_gap)
