#!/usr/bin/env python3
"""
Put the team's half digger on the flexible gripper in place of its fins.

The half digger (`additional cad/half digger 3.0.SLDPRT`, 2026-12-01) is one
half of a clamshell scoop. The team prints two and fits them to the flexible
gripper in place of Elephant's fin-ray fingers ("we placed the original
fingers of the flexible gripper with these for scooping rocks", the user,
2026-12-01). The parts catalog (`additional cad/3D_Model_Catalog.docx`): "two
curved scoop halves close together to pick up and carry loose rocks", "Print
this file twice: the digger needs two identical halves".

This script reads the part's own triangles out of the SolidWorks file (the
reader is arm_end_from_solidworks.py's, see that file for the format), places
one copy on each jaw, and writes them, each in its jaw's frame, to
src/arm_description/meshes/flexible_gripper/half_digger_{left,right}.stl:

    python3 scripts/half_digger_from_solidworks.py "additional cad/half digger 3.0.SLDPRT"
    python3 scripts/half_digger_from_solidworks.py FILE --report   # numbers only

--report prints each jaw's collision box (the digger and its bracket), the
numbers flexible_gripper.yaml's digger_box_min/max take, beside what the YAML
says. Run it, fix the YAML, then write.

THE PART, in its own frame (millimetres; measured off the file 2026-12-01):

- a 2 mm shell, a half cylinder along the part's y, 41.65 mm wide
  (y -12.0 to 29.65), running x 0.7 to 54.4, its open side facing -z;
- a back plate across the open end at x -5.7 to 0, down to z -15.73;
- a mounting tab behind it, x -14.65 to -5.65, y 0 to 17.5, z -15.7 to 6.8,
  with three holes through it along y, at z +2, -4 and -10.

HOW IT IS PLACED: judgement calls, ESTIMATED. Nothing in the CAD says how
the tab meets the gripper's linkage, so each copy is put where the fin it
replaces was:

- its hollow toward the other jaw, so the two close into one scoop, as the
  catalog's picture and words have it: the part's -z points at the
  centreline, its +x along the jaw toward the tip, and its y (the holes'
  axis) along the jaw's pivot axis;
- the open side's plane (z -15.73, the back plate's edge) on the plane the
  fin's gripping face was on, the pad's inner face: closed, the two halves'
  back plates meet on the centreline where the pads did. Their far lips,
  at z -13.23, then stand 2.5 mm off it each;
- the tab's end (x -14.65) on the top of the jaw's bracket, where the fin's
  base was (z 36.41 mm on the +x jaw), so the tip lands 0.9 mm short of
  where the fin's did: the part is 69.0 mm long and the fin was 69.9;
- centred across, on the fin's centre.

Check it against the real gripper: if the tab sits lower on the linkage
than the fin did, or turned, change place() and re-run.
"""
import argparse
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from arm_end_from_solidworks import streams, triangles, write_stl  # noqa: E402, I100
import numpy as np  # noqa: E402, I100
import yaml  # noqa: E402

REPO = pathlib.Path(__file__).resolve().parent.parent
DESC = REPO / 'src' / 'arm_description'
OUT = DESC / 'meshes' / 'flexible_gripper'
CONFIG = DESC / 'config' / 'end_effectors' / 'flexible_gripper.yaml'

# The part's own frame, metres.
OPEN_SIDE_Z = -0.01573   # the back plate's lower edge: the open side's plane
TAB_END_X = -0.01465     # the mounting tab's far end


def part(path):
    """Return the half digger's triangles, (n, 3, 3), metres, in the part's frame."""
    tris = triangles(streams(path)['Contents/DisplayLists'][0])
    pts = tris.reshape(-1, 3)
    # The frame this script was written against: stop if the part was redrawn.
    assert abs(pts[:, 2].min() - OPEN_SIDE_Z) < 2e-5, pts[:, 2].min()
    assert abs(pts[:, 0].min() - TAB_END_X) < 2e-5, pts[:, 0].min()
    return tris


def place(tris, jaw, cfg):
    """One copy of the part in a jaw's frame (see the module docstring)."""
    j = cfg[jaw]
    sign = 1.0 if jaw == 'left' else -1.0          # the +x jaw is 'left'
    # Part z -> jaw x away from the centreline; part x -> jaw z; part y ->
    # jaw y, turned over on the +x jaw so the frame stays right-handed.
    rot = np.array([[0.0, 0.0, sign],
                    [0.0, -sign, 0.0],
                    [1.0, 0.0, 0.0]])
    face = j['pad_min'][0] if jaw == 'left' else j['pad_max'][0]
    seat = j['bracket_max'][2]
    pts = tris.reshape(-1, 3) @ rot.T
    pts += [face - sign * OPEN_SIDE_Z, 0.0, seat - TAB_END_X]
    across = (j['box_min'][1] + j['box_max'][1]) / 2.0
    pts[:, 1] += across - (pts[:, 1].min() + pts[:, 1].max()) / 2.0
    return pts.reshape(-1, 3, 3)


def collision_box(placed, jaw, cfg):
    """Return one box round the digger and its jaw's bracket, rounded out to 0.01 mm."""
    pts = placed.reshape(-1, 3)
    lo = np.minimum(pts.min(0), cfg[jaw]['bracket_min'])
    hi = np.maximum(pts.max(0), cfg[jaw]['bracket_max'])
    return np.floor(lo * 1e5) / 1e5, np.ceil(hi * 1e5) / 1e5


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    ap.add_argument('sldprt', type=pathlib.Path)
    ap.add_argument('--report', action='store_true', help='print, write nothing')
    args = ap.parse_args()
    cfg = yaml.safe_load(CONFIG.read_text())['flexible_gripper']
    tris = part(args.sldprt)
    print(f'{len(tris)} triangles')
    for jaw in ('left', 'right'):
        placed = place(tris, jaw, cfg)
        lo, hi = collision_box(placed, jaw, cfg)
        fmt = ', '.join
        print(f'{jaw}:\n  digger_box_min: [{fmt(f"{v:.5f}" for v in lo)}]'
              f'\n  digger_box_max: [{fmt(f"{v:.5f}" for v in hi)}]')
        have = (cfg[jaw].get('digger_box_min'), cfg[jaw].get('digger_box_max'))
        print(f'  the YAML has {have[0]} / {have[1]}')
        if not args.report:
            out = OUT / f'half_digger_{jaw}.stl'
            write_stl(out, placed)
            print(f'  wrote {out.relative_to(REPO)}')


if __name__ == '__main__':
    main()
