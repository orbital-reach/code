"""Bring Freerouting's routes in, then pour, label and save.

$M/bin/python3.11 finish_board.py placed.kicad_pcb routes.ses out.kicad_pcb

- B.Cu: a GND pour, 0.75 mm from everything (the Hive's recommended
  isolation), islands removed.
- F.Cu: a pour on no net. Every bit of copper left in place is copper the
  laser does not have to etch away, and the top layer carries only
  crossings between vias.
- Labels beside every set of wire pads, each moved aside if a top trace
  is in the way. On Cmts.User, a wiring map to print, not copper: they
  were F.Cu until 2026-10-27, when the Hive's machine had trouble with
  the top copper file and their PI suspected the text (not confirmed).
"""
import sys

import pcbnew

PLACED, SES, OUT = sys.argv[1:4]
mm = pcbnew.FromMM
OX, OY, W, H = 30.0, 30.0, 210.0, 175.0

board = pcbnew.LoadBoard(PLACED)
assert len(board.GetTracks()) == 0, 'placed board already has tracks'
ok = pcbnew.ImportSpecctraSES(board, SES)
assert ok, 'SES import failed'
# KiCad gives every plated pad copper on all layers when it loads a board,
# whatever the file said. On the Hive's unplated board a part is soldered
# underneath only, so drop each pad's copper on layers where nothing meets
# it: no top trace meets any pad, so no pad keeps top copper, in DRC or in
# the Gerbers. Set after the routes are in, or every pad would lose both.
n_pads = 0
for fp in board.GetFootprints():
    for pad in fp.Pads():
        if pad.GetAttribute() == pcbnew.PAD_ATTRIB_PTH:
            pad.SetUnconnectedLayerMode(pcbnew.UNCONNECTED_LAYER_MODE_REMOVE_ALL)
            n_pads += 1
print(f'PADS: {n_pads} plated pads keep copper only where something connects')
tracks = [t for t in board.GetTracks() if t.GetClass() == 'PCB_TRACK']
vias = [t for t in board.GetTracks() if t.GetClass() == 'PCB_VIA']
top = [t for t in tracks if t.GetLayer() == pcbnew.F_Cu]
print(f'IMPORTED {len(tracks)} track segments ({len(top)} on top), {len(vias)} vias')


def V(x, y):
    return pcbnew.VECTOR2I(mm(OX + x), mm(OY + y))


# ---------------------------------------------------------------- labels
F_ITEMS = top + vias
CLEAR = mm(0.45)


def collides(txt):
    box = txt.GetBoundingBox()
    box.Inflate(CLEAR)
    for t in F_ITEMS:
        if t.GetClass() == 'PCB_TEXT':                 # a label placed earlier
            if box.Intersects(t.GetBoundingBox()):
                return True
            continue
        if t.GetClass() == 'PCB_VIA':
            r = t.GetWidth(pcbnew.F_Cu) // 2
            c = t.GetPosition()
            b2 = pcbnew.BOX2I(pcbnew.VECTOR2I(c.x - r, c.y - r), pcbnew.VECTOR2L(2 * r, 2 * r))
            if box.Intersects(b2):
                return True
            continue
        a, b = t.GetStart(), t.GetEnd()
        half = t.GetWidth() // 2
        n = max(1, int(max(abs(b.x - a.x), abs(b.y - a.y)) / mm(0.15)))
        for i in range(n + 1):
            x = a.x + (b.x - a.x) * i // n
            y = a.y + (b.y - a.y) * i // n
            pb = pcbnew.BOX2I(pcbnew.VECTOR2I(x - half, y - half), pcbnew.VECTOR2L(2 * half, 2 * half))
            if box.Intersects(pb):
                return True
    for p in board.GetPads():
        if box.Contains(p.GetPosition()):        # a hole under the text
            return True
    return False


placed_labels, skipped = 0, []


def label(text, candidates, size=1.5, angle=0):
    """Put text at the first candidate (x, y) that clears the top copper."""
    global placed_labels
    for (x, y) in candidates:
        if not (2.5 <= x <= W - 2.5 and 2.5 <= y <= H - 2.5):
            continue                 # the Hive wants 1 mm from copper to edge
        t = pcbnew.PCB_TEXT(board)
        t.SetText(text)
        t.SetLayer(pcbnew.Cmts_User)
        t.SetTextSize(pcbnew.VECTOR2I(mm(size), mm(size)))
        t.SetTextThickness(mm(max(0.3, size * 0.15) if size >= 1.5 else 0.25))
        t.SetTextAngleDegrees(angle)
        t.SetPosition(V(x, y))
        if not collides(t):
            board.Add(t)
            F_ITEMS.append(t)
            placed_labels += 1
            return True
    skipped.append(text)
    return False


def pos(fp, pad):
    p = fp.FindPadByNumber(pad).GetPosition()
    return pcbnew.ToMM(p.x) - OX, pcbnew.ToMM(p.y) - OY


fps = {f.GetReference(): f for f in board.GetFootprints()}


def net_of(ref, pad):
    return fps[ref].FindPadByNumber(pad).GetNetname()


for ref, fp in fps.items():
    if ref.startswith('SW') and ref not in ('SW41', 'SW42'):
        n = net_of(ref, '2').split('IN ')[1]
        name = f'IN{n}'
    elif ref.startswith('D') or ref in ('J5', 'J6', 'J7'):
        n = net_of(ref, '1').split('OUT ')[1]
        name = f'OUT{n}'
    else:
        continue
    (x1, y1), (x2, y2) = pos(fp, '1'), pos(fp, '2')       # a vertical pair: 1 above 2
    cy = (y1 + y2) / 2
    if not label(name, [(x1 + 2.5, cy), (x1 - 2.5, cy), (x1 + 3.2, cy), (x1 - 3.2, cy)], angle=90):
        skipped.pop()
        if not label(name, [(x1, y1 - 2.6), (x1, y2 + 2.6), (x1, y1 - 3.2), (x1, y2 + 3.2)], size=1.2):
            skipped.pop()
            # beside the pads again, nudged along them, then smaller
            label(name, [(x1 + dx, cy + dy) for dy in (-1.5, 1.5, -3.0, 3.0) for dx in (2.5, -2.5, 3.2, -3.2)]
                  + [(x1 + dx, cy) for dx in (2.2, -2.2)], size=1.2, angle=90)

for ref, name in (('SW41', 'KEY'),):          # the master switch is wiring, off the board
    (x1, y1), (x2, y2) = pos(fps[ref], '1'), pos(fps[ref], '2')
    label(name, [(x2 + 3.5 + len(name) * 0.65, y1), ((x1 + x2) / 2, y1 - 2.6)], size=1.2)
for k, ref in enumerate(('Pot1', 'Pot2', 'Pot3')):
    (x2, y2) = pos(fps[ref], '2')
    (x3, y3) = pos(fps[ref], '3')
    label(f'SL{k + 1}', [(x3 + 4.5, y3), (x2, y2 - 2.6)], size=1.2)
for pad, txt in zip('1234', ('+12', 'G', 'G', '+5')):
    x, y = pos(fps['J3'], pad)
    label(txt, [(x, y - 2.4), (x, y + 2.4)], size=1.2)
x, y = pos(fps['J3'], '4')
label('BUCK', [(x + 5.5, y)], size=1.2)
# the 12 V supply's wires, after the master switch; then the fuse
for pad, txt in zip('12', ('+12', 'G')):
    x, y = pos(fps['J8'], pad)
    label(txt, [(x, y + 2.8), (x, y - 2.8)], size=1.2)
x, y = pos(fps['J8'], '2')
label('12V IN', [(x + 7.0, y)], size=1.2)
x1, y = pos(fps['F1'], '1')
x2 = max(pcbnew.ToMM(p.GetPosition().x) - OX for p in fps['F1'].Pads())
label('FUSE 3A', [((x1 + x2) / 2, y - 2.4), ((x1 + x2) / 2, y + 2.0), ((x1 + x2) / 2, y)], size=1.2)
for ref in ('L1', 'L2', 'L3'):
    (x1, y1), (x12, y12) = pos(fps[ref], '1'), pos(fps[ref], '12')
    if not label('DISP' + ref[1], [(x1 - 3.0, (y1 + y12) / 2), (x1 - 4.0, (y1 + y12) / 2),
                                   (x1 + 2.6, (y1 + y12) / 2), (x1 - 3.0, y1 + 8), (x1 - 3.0, y12 - 8)], angle=90):
        skipped.pop()
        label('DISP' + ref[1], [(x1 - 2.0, y1 - 3.2), (x1 - 2.0, y12 + 3.2), (x1 - 6.0, y1 - 3.2), (x1 - 6.0, y12 + 3.2)])
    label('1', [(x1 - 2.4, y1), (x1 + 0.0, y1 - 2.4)], size=1.2)
x, y = pos(fps['J4'], '1')
label('ADC', [(x + 3.0, y), (x - 3.5, y), (x, y - 2.6), (x + 3.0, y - 2.6), (x - 3.5, y - 2.6)]
      + [(x + dx, y + 2.54 * k) for k in range(1, 10) for dx in (3.2, -3.6)], size=1.2)
x, y = pos(fps['J1'], '1')
label('PI 1', [(x - 0.5, y - 7.5), (x + 6, y - 7.5)], size=1.2)
GRID = [(x, y) for y in range(54, 116, 2) for x in range(60, 140, 4)]
label('ORBITAL REACH', GRID, size=5.0)      # the team
label('SQUARE PAD = GND, OR A LIGHT\'S MINUS SIDE', GRID, size=1.5)
label('SLIDERS: 1 = +3.3V  2 = WIPER  3 = GND', GRID, size=1.2)
label('ARM CONTROL PANEL  REV A  2026-10', GRID, size=2.0)
print(f'LABELS {placed_labels} placed, skipped: {skipped}')


# ---------------------------------------------------------------- pours
def pour(layer, netname, islands):
    z = pcbnew.ZONE(board)
    z.SetLayer(layer)
    if netname:
        z.SetNet(board.FindNet(netname))
    else:
        z.SetNetCode(0)
    ol = z.Outline()
    ol.NewOutline()
    # 1 mm inside the edge: a pour drawn on the edge filled to 0.5 mm of it
    for x, y in ((1, 1), (W - 1, 1), (W - 1, H - 1), (1, H - 1)):
        ol.Append(mm(OX + x), mm(OY + y))
    z.SetLocalClearance(mm(0.75))
    z.SetMinThickness(mm(0.3))
    z.SetThermalReliefGap(mm(0.5))
    z.SetThermalReliefSpokeWidth(mm(0.6))
    z.SetPadConnection(pcbnew.ZONE_CONNECTION_THERMAL)
    z.SetIslandRemovalMode(islands)
    z.SetAssignedPriority(0)
    board.Add(z)
    return z


pour(pcbnew.B_Cu, 'GND', pcbnew.ISLAND_REMOVAL_MODE_ALWAYS)
pour(pcbnew.F_Cu, None, pcbnew.ISLAND_REMOVAL_MODE_NEVER)
filler = pcbnew.ZONE_FILLER(board)
filler.Fill(board.Zones())
pcbnew.SaveBoard(OUT, board)
print('SAVED', OUT)
