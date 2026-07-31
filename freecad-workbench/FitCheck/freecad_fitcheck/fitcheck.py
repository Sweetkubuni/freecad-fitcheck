"""Core fit-check math - importable headless (no GUI dependencies).

Given two closed planar edge loops, decide whether the profile bounded
by loop B ("inner", the part) fits inside the profile bounded by loop A
("outer", the hole).  The comparison is placement-independent: both
sections are mapped onto the XY plane about their area centroids and
the best relative placement (rotation *and* in-plane offset) is
searched for, so irregular outlines that only mate at one particular
angle/position are found.

Sign convention for the returned clearance (mm):
  > 0   B fits inside A with that much minimum gap
  = 0   the boundaries touch
  < 0   B pokes out of A by that much at the worst point
"""

import collections
import math

import FreeCAD as App
import Part

_SAMPLES = 240          # boundary samples for the final, reported numbers
_SCREEN_SAMPLES = 32    # samples while ranking candidate orientations
_REFINE_SAMPLES = 64    # samples during the local placement search
_BINS = 72              # polar bins for the fast orientation screen
_CANDIDATES = 4         # orientations kept from the polar screen
_REFINE_TOP = 2         # orientations taken into the local search
_MIN_STEP = 0.005       # mm; the local search stops below this step

#: A resolved edge loop plus a human-readable note on how it was found.
Loop = collections.namedtuple("Loop", "wire desc")


class FitCheckError(RuntimeError):
    """Raised for unusable selections (open loops, non-planar, ...)."""


# ---------------------------------------------------------------- loops

def _is_planar(wire):
    try:
        return isinstance(Part.Face(wire).Surface, Part.Plane)
    except Exception:
        return False


def _area(wire):
    try:
        return Part.Face(wire).Area
    except Exception:
        return float("nan")


def _desc(wire, kind):
    n = len(wire.Edges)
    area = _area(wire)
    plural = "" if n == 1 else "s"
    if area == area:  # not NaN
        return "%s, %d edge%s, area %.1f mm2" % (kind, n, plural, area)
    return "%s, %d edge%s" % (kind, n, plural)


def _chain_wire(edges):
    """Wire built from the selected edges themselves, when they already
    form one closed planar chain.  Handles irregular loops whose edges
    span several faces and so are not a single wire of the body."""
    if len(edges) < 2:
        return None
    try:
        groups = Part.sortEdges(list(edges))
    except Exception:
        return None
    if len(groups) != 1:
        return None
    try:
        wire = Part.Wire(groups[0])
    except Exception:
        return None
    if not wire.isClosed() or not _is_planar(wire):
        return None
    return wire


def _loop_from_face(face, role):
    """Loop of a selected face.  For the outer role (the hole) a face
    that has holes in it resolves to the hole, not to its outline."""
    if isinstance(face.Surface, Part.Plane):
        outer = face.OuterWire
        inner = [w for w in face.Wires
                 if not w.isSame(outer) and w.isClosed()]
        if role == "outer" and inner:
            if len(inner) > 1:
                raise FitCheckError(
                    "the selected face has %d holes - select the edges of "
                    "the one you mean" % len(inner))
            return Loop(inner[0], _desc(inner[0], "hole in the face"))
        return Loop(outer, _desc(outer, "outer boundary of the face"))

    # Non-planar face (the cylindrical wall of a hole, a tapered pocket
    # side, ...): use its closed planar loops.  The tightest section
    # limits a hole, the widest section limits a part.
    loops = [w for w in face.Wires if w.isClosed() and _is_planar(w)]
    loops += [Part.Wire([e]) for e in face.Edges
              if e.isClosed() and _is_planar(Part.Wire([e]))]
    loops = [w for w in loops if _area(w) == _area(w)]
    if not loops:
        raise FitCheckError(
            "the selected face has no closed planar loop - select an "
            "edge loop instead")
    loops.sort(key=_area)
    wire = loops[0] if role == "outer" else loops[-1]
    kind = "tightest section of the face" if role == "outer" \
        else "widest section of the face"
    return Loop(wire, _desc(wire, kind))


def loop_from_selection(shape, subs, role="inner"):
    """Resolve selected sub-shapes of one body to a closed planar loop.

    role is "outer" for the hole/pocket or "inner" for the part; it only
    decides which loop to take when a selection is ambiguous (a face
    with holes, a tapered wall).

    Accepts a face (its boundary, or its hole for the outer role), a
    closed wire, a closed edge, edges that themselves form a closed
    chain, or a partial set of edges - then the smallest closed planar
    loop of the body containing all of them is used.
    """
    if not subs:
        raise FitCheckError("nothing selected")

    faces = [s for s in subs if isinstance(s, Part.Face)]
    wires = [s for s in subs if isinstance(s, Part.Wire)]
    edges = [s for s in subs if isinstance(s, Part.Edge)]

    if faces:
        if len(faces) > 1 or wires or edges:
            raise FitCheckError(
                "select a single face, or edges of one loop - not a mix")
        return _loop_from_face(faces[0], role)

    if wires:
        if len(wires) > 1 or edges:
            raise FitCheckError(
                "select a single wire, or edges of one loop - not a mix")
        wire = wires[0]
        if not wire.isClosed():
            raise FitCheckError("the selected wire is not closed")
        return Loop(wire, _desc(wire, "selected wire"))

    if not edges:
        raise FitCheckError("select a face, a wire, or edge(s) of one loop")

    if len(edges) == 1 and edges[0].isClosed():
        wire = Part.Wire([edges[0]])
        return Loop(wire, _desc(wire, "closed edge"))

    wire = _chain_wire(edges)
    if wire is not None:
        return Loop(wire, _desc(wire, "selected edges"))

    candidates = []
    for wire in shape.Wires:
        if not wire.isClosed():
            continue
        if not all(any(e.isSame(s) for e in wire.Edges) for s in subs):
            continue
        area = _area(wire)
        if area != area:  # NaN: not planar
            continue
        candidates.append((len(wire.Edges), area, wire))
    if not candidates:
        raise FitCheckError(
            "the selected edges do not form a closed loop, and no closed "
            "planar loop of the body contains them all - select the whole "
            "loop or the face")
    candidates.sort(key=lambda c: (c[0], c[1]))
    wire = candidates[0][2]
    return Loop(wire, _desc(wire, "loop through the selected edges"))


# ------------------------------------------------------------- geometry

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


def _sample_points(wire, count=_SAMPLES):
    pts = [v.Point for v in wire.Vertexes]
    try:
        pts += wire.discretize(Number=max(8, int(count)))
    except Exception:
        per = max(4, int(count) // max(1, len(wire.Edges)))
        for e in wire.Edges:
            pts += e.discretize(Number=per)
    return pts


def _probe_point(wire):
    if wire.Vertexes:
        return wire.Vertexes[0].Point
    return _sample_points(wire, 8)[0]


def _clearance(face_a, wire_a, wire_b, samples=_SAMPLES):
    """Signed minimum clearance of B inside A (see module docstring).

    Positive is the exact wire-to-wire distance; negative is the worst
    protrusion of B beyond A, sampled along B's boundary.
    """
    d = wire_a.distToShape(wire_b)[0]
    if d > 1e-9 and face_a.isInside(_probe_point(wire_b), 1e-7, True):
        return d
    worst = 0.0
    for pt in _sample_points(wire_b, samples):
        if face_a.isInside(pt, 1e-7, True):
            continue
        dd = Part.Vertex(pt).distToShape(wire_a)[0]
        if dd > worst:
            worst = dd
    return -worst  # 0.0 when B is inside A but touching its boundary


def _placed(wire, angle=0.0, tx=0.0, ty=0.0):
    w = wire.copy()
    if angle:
        w.rotate(App.Vector(0, 0, 0), App.Vector(0, 0, 1), angle)
    if tx or ty:
        w.translate(App.Vector(tx, ty, 0.0))
    return w


def _radial(wire, mode):
    """Radial extent of the section per angular bin about the origin.

    mode "max" (used for the part) and "min" (used for the hole) keep
    the conservative extreme in each bin.  Empty bins inherit the
    nearest filled one.
    """
    empty = 0.0 if mode == "max" else float("inf")
    bins = [empty] * _BINS
    for p in _sample_points(wire, 360):
        i = int(math.atan2(p.y, p.x) % (2 * math.pi)
                / (2 * math.pi) * _BINS) % _BINS
        d = math.hypot(p.x, p.y)
        if (d > bins[i]) if mode == "max" else (d < bins[i]):
            bins[i] = d
    filled = [i for i, v in enumerate(bins) if v != empty]
    if not filled:
        return None
    for i, v in enumerate(bins):
        if v == empty:
            j = min(filled, key=lambda k: min(abs(k - i),
                                              _BINS - abs(k - i)))
            bins[i] = bins[j]
    return bins


def _screened_angles(wire_a, wire_b):
    """Candidate rotations of B, best first, from a fast polar screen.

    Compares the hole's smallest radius against the part's largest
    radius per angular bin, which ranks orientations without any solid
    modelling.  Approximate (it assumes the sections are star-shaped
    about their centroids), so it only seeds the exact search.
    """
    ra = _radial(wire_a, "min")
    rb = _radial(wire_b, "max")
    if ra is None or rb is None:
        return []
    scored = []
    for shift in range(_BINS):
        margin = min(ra[(i + shift) % _BINS] - rb[i] for i in range(_BINS))
        scored.append((margin, shift * 360.0 / _BINS))
    scored.sort(key=lambda s: -s[0])
    return [ang for _m, ang in scored[:_CANDIDATES]]


def _candidate_angles(wire_a, wire_b, face_a, face_b):
    angles = [0.0, 90.0, 180.0, 270.0]
    pa = _principal_angle(face_a)
    pb = _principal_angle(face_b)
    if pa is not None and pb is not None:
        base = math.degrees(pa - pb)
        angles += [(base + 90.0 * k) % 360.0 for k in range(4)]
    angles += _screened_angles(wire_a, wire_b)
    out = []
    for ang in angles:
        ang %= 360.0
        if not any(abs(ang - k) < 0.1 or abs(abs(ang - k) - 360.0) < 0.1
                   for k in out):
            out.append(ang)
    return out


def _moves(step, astep):
    """Search directions: the four axes, the four diagonals, and the two
    rotations.  The diagonals matter - the objective is a minimax of
    distances, so two constraints (say a side wall and an end wall) are
    routinely active at once and no single-axis move improves either."""
    return ((0.0, step, 0.0), (0.0, -step, 0.0),
            (0.0, 0.0, step), (0.0, 0.0, -step),
            (0.0, step, step), (0.0, step, -step),
            (0.0, -step, step), (0.0, -step, -step),
            (astep, 0.0, 0.0), (-astep, 0.0, 0.0))


def _compass(face_a, wire_a, wire_b, angle0, size):
    """Local pattern search over (rotation, in-plane offset) maximising
    clearance.  Steps shrink until below _MIN_STEP."""
    step = max(size * 0.05, _MIN_STEP)
    astep = 5.0
    ang, tx, ty = angle0, 0.0, 0.0
    best = _clearance(face_a, wire_a, _placed(wire_b, ang, tx, ty),
                      _REFINE_SAMPLES)
    while step > _MIN_STEP:
        improved = False
        for dang, dx, dy in _moves(step, astep):
            cand = (ang + dang, tx + dx, ty + dy)
            s = _clearance(face_a, wire_a, _placed(wire_b, *cand),
                           _REFINE_SAMPLES)
            if s > best + 1e-9:
                best, (ang, tx, ty) = s, cand
                improved = True
                break
        if not improved:
            step *= 0.5
            astep *= 0.5
    return best, ang, tx, ty


def check_loops(wire_a, wire_b, tolerance=0.1, max_gap=None, refine=True):
    """Compare two closed loops; B (inner) against A (outer).

    tolerance is the minimum acceptable clearance; below it the fit is
    flagged tight (blue).  max_gap, if set and non-zero, is the loose
    limit: when the widest gap anywhere around B's boundary exceeds it,
    the fit is flagged loose (yellow).  Tight wins over loose.

    refine runs the local placement search (rotation + offset).  Turn it
    off for a faster, centroid-aligned comparison.

    Returns a dict with keys: verdict ('green'/'blue'/'yellow'/'red'),
    clearance (minimum gap, signed), gap_max (widest gap, None when B
    does not fit), angle (deg) and offset ((dx, dy) mm) of the best
    placement, tolerance, max_gap, area_outer, area_inner, wire_outer,
    wire_inner (both mapped to the XY plane, wire_inner placed).
    """
    frame_a = _plane_frame(wire_a)
    frame_b = _plane_frame(wire_b)
    wa = map_to_xy(wire_a)
    wb = map_to_xy(wire_b)
    fa = _planar_face(wa)
    fb0 = _planar_face(wb)

    scored = []
    for ang in _candidate_angles(wa, wb, fa, fb0):
        s = _clearance(fa, wa, _placed(wb, ang), _SCREEN_SAMPLES)
        scored.append((s, ang))
    scored.sort(key=lambda s: -s[0])

    if refine:
        best = None
        size = math.sqrt(max(fa.Area, 1e-9))
        for _s, ang in scored[:_REFINE_TOP]:
            cand = _compass(fa, wa, wb, ang, size)
            if best is None or cand[0] > best[0]:
                best = cand
        _s, angle, tx, ty = best
    else:
        angle, tx, ty = scored[0][1], 0.0, 0.0

    wb_best = _placed(wb, angle, tx, ty)
    clearance = _clearance(fa, wa, wb_best, _SAMPLES)

    gap_max = None
    if clearance >= 0.0:
        gap_max = clearance
        for pt in _sample_points(wb_best, _SAMPLES):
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
        "offset": (tx, ty),
        "tolerance": tolerance,
        "max_gap": max_gap,
        "area_outer": fa.Area,
        "area_inner": fb0.Area,
        "wire_outer": wa,
        "wire_inner": wb_best,
        "frame_outer": frame_a,
        "frame_inner": frame_b,
    }


def check(shape_a, subs_a, shape_b, subs_b, tolerance=0.1, max_gap=None,
          refine=True):
    """Full check from two body shapes plus their selected sub-shapes."""
    loop_a = loop_from_selection(shape_a, subs_a, "outer")
    loop_b = loop_from_selection(shape_b, subs_b, "inner")
    result = check_loops(loop_a.wire, loop_b.wire, tolerance, max_gap,
                         refine)
    result["desc_outer"] = loop_a.desc
    result["desc_inner"] = loop_b.desc
    return result


def insertion_placement(result, flip=False):
    """Placement that moves the inner body from its current position to
    the 'inserted' position: loop B's plane made coincident with loop
    A's plane, using the best-fit rotation and offset found by the
    check.  Apply it to a copy of the inner body's global shape.

    flip turns the body 180 deg about the loop plane for when the
    default lands on the wrong side of the hole.  (For non-symmetric
    sections the flipped profile is the mirror of the checked one.)
    """
    ca, ra = result["frame_outer"]
    cb, rb = result["frame_inner"]
    tx, ty = result.get("offset", (0.0, 0.0))
    rot = App.Rotation(App.Vector(0, 0, 1), result["angle"])
    if flip:
        rot = App.Rotation(App.Vector(1, 0, 0), 180).multiply(rot)
    total = ra.inverted().multiply(rot).multiply(rb)
    base = ca + ra.inverted().multVec(App.Vector(tx, ty, 0.0))
    return App.Placement(base - total.multVec(cb), total)
