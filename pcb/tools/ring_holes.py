"""Give every hole copper on both sides, for LPKF CircuitPro.

$M/bin/python3.11 ring_holes.py in.kicad_pcb out.kicad_pcb

An unplated board keeps its pads on the bottom (finish_board.py), so on
the top 625 part holes and the 4 mounting holes had no copper round
them, and on the bottom 44. CircuitPro crashed adding fiducials with
copper and such holes loaded together ("attempted to read or write
protected memory", 2026-10-27): the 153 via holes, each in a top pad,
did not, and the 625 did. So:

- Each plated pad with no copper on a side gets a round ring there,
  RING mm of copper round its hole; a side that has copper keeps it as
  it was. On the top the nearest other copper is 0.60 mm from any of
  these holes' edges, so a 0.25 mm ring leaves 0.35 mm.
- The mounting holes become plated pads with the same ring, on no net.
- The top fill goes: it carried no net, and the board that worked in
  CircuitPro had none.
- The drill/place origin moves to the board's lower-left corner, so
  every coordinate is positive, as in the files that worked.
"""
import sys

import pcbnew

IN, OUT = sys.argv[1:3]
RING = 0.25
F, B = pcbnew.F_Cu, pcbnew.B_Cu

board = pcbnew.LoadBoard(IN)
board.BuildConnectivity()

ringed = {'top': 0, 'bottom': 0, 'mounting': 0}
for fp in board.GetFootprints():
    for p in fp.Pads():
        attr = p.GetAttribute()
        if attr not in (pcbnew.PAD_ATTRIB_PTH, pcbnew.PAD_ATTRIB_NPTH):
            continue
        dx, dy = p.GetDrillSizeX(), p.GetDrillSizeY()
        assert dx == dy, (fp.GetReference(), p.GetNumber(), dx, dy)
        ring = pcbnew.VECTOR2I(dx + pcbnew.FromMM(2 * RING), dx + pcbnew.FromMM(2 * RING))
        if attr == pcbnew.PAD_ATTRIB_NPTH:
            p.SetAttribute(pcbnew.PAD_ATTRIB_PTH)
            p.SetLayerSet(pcbnew.PAD.PTHMask())
            p.Padstack().SetMode(pcbnew.PADSTACK.MODE_NORMAL)
            p.SetShape(F, pcbnew.PAD_SHAPE_CIRCLE)
            p.SetSize(F, ring)
            p.SetUnconnectedLayerMode(pcbnew.UNCONNECTED_LAYER_MODE_KEEP_ALL)
            ringed['mounting'] += 1
            continue
        top, bot = p.FlashLayer(F), p.FlashLayer(B)
        if top and bot:
            continue
        # Plain numbers, not GetSize()'s VECTOR2I: that is a live reference,
        # and until the back has its own entry it is the front's, so it
        # shrank with the front's ring and the bottom pads with it (found
        # 2026-10-27 by the Gerber comparison). A back entry, once made,
        # starts as a circle of size 0: set its shape, size and rounding.
        bshape = p.GetShape(B)
        bw, bh = p.GetSize(B).x, p.GetSize(B).y
        bratio = p.GetRoundRectRadiusRatio(B)
        p.Padstack().SetMode(pcbnew.PADSTACK.MODE_FRONT_INNER_BACK)
        if bot:
            p.SetShape(B, bshape)
            p.SetSize(B, pcbnew.VECTOR2I(bw, bh))
            p.SetRoundRectRadiusRatio(B, bratio)
        else:
            p.SetShape(B, pcbnew.PAD_SHAPE_CIRCLE)
            p.SetSize(B, ring)
            ringed['bottom'] += 1
        if top:
            p.SetShape(F, bshape)
            p.SetSize(F, pcbnew.VECTOR2I(bw, bh))
            p.SetRoundRectRadiusRatio(F, bratio)
        else:
            p.SetShape(F, pcbnew.PAD_SHAPE_CIRCLE)
            p.SetSize(F, ring)
            ringed['top'] += 1
        p.SetUnconnectedLayerMode(pcbnew.UNCONNECTED_LAYER_MODE_KEEP_ALL)

tops = [z for z in board.Zones() if z.GetLayer() == F]
assert len(tops) == 1 and tops[0].GetNetCode() == 0, len(tops)
board.Remove(tops[0])

pts = [q for d in board.GetDrawings() if d.GetLayer() == pcbnew.Edge_Cuts
       for q in (d.GetStart(), d.GetEnd())]
xs, ys = [q.x for q in pts], [q.y for q in pts]
board.GetDesignSettings().SetAuxOrigin(pcbnew.VECTOR2I(min(xs), max(ys)))
pp = board.GetPlotOptions()
pp.SetUseAuxOrigin(True)
board.SetPlotOptions(pp)

filler = pcbnew.ZONE_FILLER(board)
assert filler.Fill(board.Zones())
pcbnew.SaveBoard(OUT, board)
print('RINGED', ringed, 'TOP FILL REMOVED, ORIGIN AT LOWER LEFT, SAVED', OUT)
