"""Delete the vias and track stubs KiCad's DRC calls dangling.

$M/bin/python3.11 cleanup.py board.kicad_pcb drc.json

KiCad decides what is dangling; this only removes the items it named,
by their uuids, and prints how many. Run DRC again afterwards: removing
a dangling via can leave its stub dangling in turn.
"""
import json
import sys

import pcbnew

BOARD, REPORT = sys.argv[1], sys.argv[2]
board = pcbnew.LoadBoard(BOARD)
d = json.load(open(REPORT))
doomed = {it['uuid'] for v in d['violations'] if v['type'] in ('via_dangling', 'track_dangling')
          for it in v['items']}
gone = 0
for t in list(board.GetTracks()):
    if t.m_Uuid.AsString() in doomed:
        board.Remove(t)
        gone += 1
assert gone == len(doomed), (gone, len(doomed))
if gone:
    pcbnew.ZONE_FILLER(board).Fill(board.Zones())
    pcbnew.SaveBoard(BOARD, board)
print(f'CLEANUP removed {gone} dangling items')
