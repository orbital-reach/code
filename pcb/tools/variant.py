"""A test copy of the board for the Hive: origin at the board's lower-left
corner, so every coordinate is positive; optionally without the top fill
(nofill), and optionally plotting the plainest Gerbers KiCad writes
(plain: no aperture macros, no X2 attributes, no netlist attributes).

$M/bin/python3.11 variant.py in.kicad_pcb out.kicad_pcb [nofill] [plain]
"""
import sys

import pcbnew

IN, OUT = sys.argv[1:3]
FLAGS = set(sys.argv[3:])
assert FLAGS <= {'nofill', 'plain'}, FLAGS
NOFILL = 'nofill' in FLAGS
board = pcbnew.LoadBoard(IN)
# the outline's own end points: a bounding box includes the line's width
pts = [p for d in board.GetDrawings() if d.GetLayer() == pcbnew.Edge_Cuts
       for p in (d.GetStart(), d.GetEnd())]
xs, ys = [p.x for p in pts], [p.y for p in pts]
assert round(pcbnew.ToMM(max(xs) - min(xs)), 3) == 210.0, pcbnew.ToMM(max(xs) - min(xs))
assert round(pcbnew.ToMM(max(ys) - min(ys)), 3) == 175.0, pcbnew.ToMM(max(ys) - min(ys))
corner = pcbnew.VECTOR2I(min(xs), max(ys))
board.GetDesignSettings().SetAuxOrigin(corner)
pp = board.GetPlotOptions()
pp.SetUseAuxOrigin(True)
if 'plain' in FLAGS:
    pp.SetDisableGerberMacros(True)       # KiCad's RoundRect pads drawn as regions
    pp.SetUseGerberX2format(False)
    pp.SetIncludeGerberNetlistInfo(False)
board.SetPlotOptions(pp)
if NOFILL:
    top = [z for z in board.Zones() if z.GetLayer() == pcbnew.F_Cu]
    assert len(top) == 1, len(top)
    assert top[0].GetNetCode() == 0
    board.Remove(top[0])
    assert not [z for z in board.Zones() if z.GetLayer() == pcbnew.F_Cu]
assert len([z for z in board.Zones() if z.GetLayer() == pcbnew.B_Cu]) == 1
pcbnew.SaveBoard(OUT, board)
print('AUX ORIGIN', pcbnew.ToMM(corner.x), pcbnew.ToMM(corner.y), 'NOFILL' if NOFILL else 'FILL KEPT',
      'PLAIN' if 'plain' in FLAGS else '', 'SAVED', OUT)
