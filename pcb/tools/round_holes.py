"""Round every hole to the Hive's drill sizes, 0.1 mm steps, upwards.

$M/bin/python3.11 round_holes.py in.kicad_pcb out.kicad_pcb

CircuitPro crashed adding fiducials ("attempted to read or write
protected memory") with 1.05, 1.15 and 1.75 mm holes loaded beside a
copper layer, and took 0.8 and 1.0 mm holes (the user, 2026-10-27); the
Hive's tool library has drills in 0.1 mm steps. So 1.05 -> 1.1 (the
fuse clips), 1.15 -> 1.2 (the panel's wire pads), 1.75 -> 1.8 (J8). A
ring that ring_holes.py added (hole + 0.5 mm, a circle) grows with its
hole; any other pad shape is left as it is.

The Hive has no 3.2 mm bit (3.0 mm at most, the user believes), so the
mounting holes become 1.0 mm pilots, a size CircuitPro took, to drill
out to 3.2 mm by hand (the user's idea). Their ring is 1.5 mm, and a
2.0 mm pad clearance keeps the GND pour off the hand-drilled hole and
from under a screw head or standoff.
"""
import sys

import pcbnew

IN, OUT = sys.argv[1:3]
NEW = {1.05: 1.1, 1.15: 1.2, 1.75: 1.8}
MOUNTING = {'H1', 'H2', 'H3', 'H4'}
PILOT, PILOT_RING, PILOT_CLEARANCE = 1.0, 1.5, 2.0
F, B = pcbnew.F_Cu, pcbnew.B_Cu
um = lambda v: round(pcbnew.ToMM(v), 3)

board = pcbnew.LoadBoard(IN)
moved, rings = {}, 0
for fp in board.GetFootprints():
    for p in fp.Pads():
        if not p.HasDrilledHole():
            continue
        d = um(p.GetDrillSizeX())
        assert d == um(p.GetDrillSizeY()), (fp.GetReference(), p.GetNumber())
        if fp.GetReference() in MOUNTING:
            assert d == 3.2 and p.Padstack().Mode() == pcbnew.PADSTACK.MODE_NORMAL, (fp.GetReference(), d)
            p.SetDrillSize(pcbnew.VECTOR2I(pcbnew.FromMM(PILOT), pcbnew.FromMM(PILOT)))
            p.SetSize(F, pcbnew.VECTOR2I(pcbnew.FromMM(PILOT_RING), pcbnew.FromMM(PILOT_RING)))
            p.SetLocalClearance(pcbnew.FromMM(PILOT_CLEARANCE))
            moved['pilot'] = moved.get('pilot', 0) + 1
            continue
        if d not in NEW:
            assert round(d * 10, 6) == int(round(d * 10)), (fp.GetReference(), p.GetNumber(), d)
            continue
        nd = pcbnew.FromMM(NEW[d])
        # plain numbers first: GetSize() is a live reference (ring_holes.py)
        sizes = {L: (p.GetSize(L).x, p.GetSize(L).y, p.GetShape(L)) for L in (F, B)}
        p.SetDrillSize(pcbnew.VECTOR2I(nd, nd))
        for L, (w, h, shape) in sizes.items():
            if shape == pcbnew.PAD_SHAPE_CIRCLE and um(w) == um(h) == round(d + 0.5, 3):
                p.SetSize(L, pcbnew.VECTOR2I(nd + pcbnew.FromMM(0.5), nd + pcbnew.FromMM(0.5)))
                rings += 1
            else:
                assert um(p.GetSize(L).x) == um(w) and um(p.GetSize(L).y) == um(h), (fp.GetReference(), p.GetNumber())
        moved[d] = moved.get(d, 0) + 1

filler = pcbnew.ZONE_FILLER(board)
assert filler.Fill(board.Zones())
pcbnew.SaveBoard(OUT, board)
print('ROUNDED', moved, 'rings grown', rings, 'SAVED', OUT)
