# FitCheck — FreeCAD fit-checking workbench

Pick one closed edge loop on each of two bodies and check whether the
profile bounded by the second loop (**inner B**, the part) fits inside the
profile bounded by the first loop (**outer A**, the hole/pocket).

![The Fit Check dialog](docs/dialog.png)

| Indicator | Meaning |
| --- | --- |
| **Green** | B fits with the gap inside the band: min clearance ≤ gap ≤ max gap |
| **Blue** | Too tight — B fits, but the minimum gap is below the min clearance |
| **Yellow** | Too loose — the *widest* gap anywhere around the boundary exceeds the max gap, so the part rattles (a fit snug in one direction but sloppy in another is still flagged) |
| **Red** | B does not fit — the reported number is the worst-point interference |

Tight wins over loose when both apply. Set *Max gap* to 0 ("off") to
disable the loose check.

![A too-loose verdict: Ø10 pin in a Ø12 hole](docs/verdict-loose.png)

## Install

```
git clone https://github.com/Sweetkubuni/freecad-fitcheck
cd freecad-fitcheck
install_workbench.bat
```

Restart FreeCAD and pick the **Fit Check** workbench from the workbench
dropdown. The single toolbar button opens the dialog.

The script installs into every FreeCAD user Mod folder on the machine:
`%APPDATA%\FreeCAD\Mod` (FreeCAD 1.0) plus each versioned
`%APPDATA%\FreeCAD\v*\Mod` (FreeCAD 1.1+ keeps per-version user dirs,
e.g. `v1-1` for 1.1.x). Verified on FreeCAD 1.0.1 and 1.1.1.

On Linux/macOS (untested) copy `freecad-workbench/FitCheck` into your
FreeCAD Mod directory by hand — e.g.
`~/.local/share/FreeCAD/Mod/FitCheck` (1.0) or
`~/.local/share/FreeCAD/v1-1/Mod/FitCheck` (1.1), and
`~/Library/Application Support/FreeCAD/...` on macOS.

## Usage

1. Select a loop on the first body and click **Use selection** for
   *Outer loop A* (or pre-select both loops before opening the dialog).
   A loop can be:
   - a **closed edge** (a circular hole or shaft rim) — used directly,
   - a **face** — for the part, its outer boundary; for the hole, the
     hole *through* that face if it has one, so clicking the top face of
     a plate picks the pocket rather than the plate's outline (a face
     with several holes is ambiguous and asks you to pick edges),
   - the **cylindrical or tapered wall of a hole** — resolves to its rim;
     on a tapered wall the tightest section limits the hole and the
     widest limits the part,
   - **the edges of one loop** — any number of them, so a rectangular or
     irregular outline can be picked edge by edge. They need not be a
     wire of the body: any set of edges forming one closed planar chain
     works, even across faces,
   - **some of the edges of a loop** — the smallest closed planar loop of
     the body containing all of them is used. Two edges are enough to
     disambiguate a straight edge, which always borders two faces.

   The dialog reports which loop it resolved to, with its edge count and
   area, so a wrong pick is visible before you check.

   ![An L-shaped peg seated in an L-shaped pocket](docs/irregular.png)
2. Same for *Inner loop B* on the second body.
3. Set *Min clearance* and *Max gap* (persisted between sessions) and
   click **Check fit**.

**Quick tolerance** presets fill the clearance band (min / loose-above,
mm) for common fabrication processes — Bambu Lab P1S/X1C/A1 (0.15/0.40),
Prusa MK3S/MK4 (0.20/0.45), Ender-class FDM (0.30/0.60), large-nozzle
FDM (0.35/0.70), resin MSLA (0.05/0.20), SLS nylon (0.30/0.60), CNC
(0.05/0.15), laser-cut acrylic (0.10/0.30). These are recommended snug
mating bands for a well-tuned machine, not positional resolutions.
Editing either value by hand switches the dropdown back to *Custom*;
the last preset is remembered.

![Insertion preview: ghost shaft seated in the plate's hole](docs/preview.png)

**Show insertion preview** (a toggle, enabled after a successful check)
places a ghost copy of body B — `FitCheck_Preview`, colored by verdict,
transparent — seated in body A: loop planes coincident, centroids
matched, best-fit rotation applied. **Flip direction** turns it 180° if
it lands on the wrong side of the hole (note: for non-symmetric
sections the flipped profile is the mirror of the orientation that was
checked). While toggled on, the ghost refreshes on every re-check;
toggling off, changing loops, or closing the dialog removes it — the
ghost never outlives the tool.

## How it compares the loops

The check is placement-independent — the bodies can be anywhere, in any
orientation — and it searches for the best way to seat the part, so
irregular outlines that only mate at one particular angle and position
are found:

1. Each loop must bound a planar face. Both sections are mapped onto the
   XY plane about their area centroids.
2. Candidate rotations are collected: principal axes of inertia, 90°
   steps, and a fast polar screen that compares the hole's smallest
   radius against the part's largest radius per angular sector. The
   screen is approximate (it assumes sections are star-shaped about
   their centroids) and only seeds the exact search.
3. The best seeds go into a local pattern search over **rotation and
   in-plane offset** together, maximising clearance. Centroid alignment
   alone is only optimal for symmetric pairs; an L in an L-pocket, for
   instance, seats at a small diagonal offset.
   The search includes diagonal moves — clearance is a minimax of
   distances, so two constraints (a side wall and an end wall, say) are
   routinely active at once and no single-axis move improves either.
4. Clearance: if B's face lies entirely inside A's, it is the exact
   minimum boundary-to-boundary distance; otherwise it is the negative
   worst protrusion of B beyond A (sampled along B, including all
   vertices, so polygon corners are exact).
5. Looseness: for fitting parts the widest gap around B's boundary is
   also measured (sampled); yellow when it exceeds the max gap.

Limitations: loops must be planar; only translation + rotation is
considered (no mirroring); the search is local from several seeds, so a
pathological outline could in principle have a better placement it does
not reach; the answer is "can it fit at all", not "does it fit in the
assembly's current relative position". A check on irregular profiles
takes a few seconds — the pattern search runs hundreds of exact distance
evaluations.

## Scripting / tests

The math lives in `freecad_fitcheck/fitcheck.py` and has no GUI imports:

```python
from freecad_fitcheck import fitcheck
result = fitcheck.check(shape_a, [edge_a], shape_b, [edge_b],
                        tolerance=0.1, max_gap=0.4)
# result["verdict"] -> "green" / "blue" / "yellow" / "red"
# result["clearance"] (min gap, signed) and result["gap_max"] in mm
# result["angle"] deg and result["offset"] (dx, dy) mm: the placement found
```

`refine=False` skips the placement search and compares centroid-aligned,
which is much faster and enough for round or symmetric sections.
`fitcheck.loop_from_selection(shape, subs, role)` returns a `Loop`
namedtuple of `wire` and a `desc` string explaining what was resolved;
`role` is `"outer"` (hole) or `"inner"` (part).

`fitcheck.insertion_placement(result, flip=False)` returns the
`App.Placement` that moves the inner body into its seated position.

Headless test suite (28 cases — circles, faces with holes, tapered and
cylindrical walls, multi-edge and partial-edge selection, loose edge
chains, L-shaped profiles found by rotation and offset, a rotated+tilted
rectangle, insertion placement, loose/tight bands, error paths):

```
"C:\Program Files\FreeCAD 1.0\bin\FreeCADCmd.exe" tests\run_tests.py
```

## License

MIT — see [LICENSE](LICENSE).
