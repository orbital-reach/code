"""Place the control panel board from the schematic's netlist.

Run with KiCad's own Python:
  $M/bin/python3.11 make_board.py pcb.net pcb.kicad_pcb

Every component pad is made bottom-layer only: on the Hive's unplated
boards every part is soldered underneath, so a top trace could never
reach it. The top layer is for crossings between vias (1 mm holes, a
header pin soldered on both sides, as the Hive recommends).
"""
import re
import sys

sys.path.insert(0, '/tmp/claude-1000/-home-orbitalreach-arm-ws/0bf533ed-0e2b-49e5-9e71-08518ba88db8/scratchpad')
import pcbnew
from netparse import load, sexp, find, first

FPLIB = '/tmp/.mount_kicadremp17350511091871881925/share/kicad/footprints/'
NET, OUT = sys.argv[1], sys.argv[2]
mm = pcbnew.FromMM
W, H = 210.0, 175.0
OX, OY = 30.0, 30.0          # the board's top-left corner on the page

comps, nets = load(NET)
tree = sexp(open(NET).read())
uuid_of, fields_of = {}, {}
for c in find(first(tree, 'components'), 'comp'):
    ts = first(c, 'tstamps')
    ref = first(c, 'ref')[1]
    uuid_of[ref] = ts[1]
    fields_of[ref] = [(f[1][1], f[2] if len(f) > 2 else '') for f in find(first(c, 'fields'), 'field')]

board = pcbnew.LoadBoard(OUT)
assert len(board.GetFootprints()) == 0, 'board not empty'
board.SetCopperLayerCount(2)

# ---------------------------------------------------------------- rules
ds = board.GetDesignSettings()
ns = ds.m_NetSettings
dflt = ns.GetDefaultNetclass()
dflt.SetClearance(mm(0.3))
dflt.SetTrackWidth(mm(0.3))
dflt.SetViaDiameter(mm(2.0))
dflt.SetViaDrill(mm(1.0))
power = pcbnew.NETCLASS('Power')
power.SetClearance(mm(0.3))
power.SetTrackWidth(mm(0.8))
power.SetViaDiameter(mm(2.0))
power.SetViaDrill(mm(1.0))
ns.SetNetclass('Power', power)
ds.m_MinClearance = mm(0.15)
ds.m_TrackMinWidth = mm(0.25)
ds.m_MinThroughDrill = mm(0.4)
ds.m_CopperEdgeClearance = mm(1.0)
ds.m_ViasMinSize = mm(1.2)
ds.SetBoardThickness(mm(1.55))

# ---------------------------------------------------------------- nets
netinfo = {}
for name in nets:
    ni = pcbnew.NETINFO_ITEM(board, name)
    board.Add(ni)
    netinfo[name] = ni
POWER_NETS = {'GND', '+3.3V', '+5V', '+12V', '/12V Switched'}
pin_net = {}
for name, nodes in nets.items():
    for r, p, *_ in nodes:
        pin_net[(r, p)] = name
if ('J2', '1') in pin_net:        # the jack's own net, while it was on the board
    POWER_NETS.add(pin_net[('J2', '1')])
for n in POWER_NETS:
    ns.SetNetclassPatternAssignment(n, 'Power')

# ---------------------------------------------------------------- footprints
BOTTOM = pcbnew.LSET()
BOTTOM.AddLayer(pcbnew.B_Cu)
BOTTOM.AddLayer(pcbnew.B_Mask)
placed = {}


def add(ref, x, y, rot=0):
    c = comps[ref]
    lib, name = c['footprint'].split(':')
    fp = pcbnew.FootprintLoad(FPLIB + lib + '.pretty', name)
    assert fp is not None, c['footprint']
    fp.SetFPID(pcbnew.LIB_ID(lib, name))
    fp.SetReference(ref)
    fp.SetValue(c['value'])
    fp.SetPath(pcbnew.KIID_PATH('/' + uuid_of[ref]))
    # the symbol's own fields, as Update PCB from Schematic would copy them
    for fname, fval in fields_of[ref]:
        if fname == 'Footprint':
            continue
        fp.SetField(fname, fval)
        fp.GetField(fname).SetVisible(False)
    # KiCad's wire-pad footprints are excluded from the BOM; the symbols are not
    fp.SetAttributes(fp.GetAttributes() & ~pcbnew.FP_EXCLUDE_FROM_BOM)
    fp.SetPosition(pcbnew.VECTOR2I(mm(OX + x), mm(OY + y)))
    fp.SetOrientationDegrees(rot)
    for pad in fp.Pads():
        if pad.GetAttribute() == pcbnew.PAD_ATTRIB_PTH:
            pad.SetLayerSet(BOTTOM)
            net = pin_net.get((ref, pad.GetNumber()))
            if net:
                pad.SetNet(netinfo[net])
    board.Add(fp)
    placed[ref] = fp
    return fp


def add_hole(name, x, y):
    fp = pcbnew.FootprintLoad(FPLIB + 'MountingHole.pretty', 'MountingHole_3.2mm_M3')
    fp.SetFPID(pcbnew.LIB_ID('MountingHole', 'MountingHole_3.2mm_M3'))
    fp.SetReference(name)
    fp.SetAttributes(fp.GetAttributes() | pcbnew.FP_BOARD_ONLY | pcbnew.FP_EXCLUDE_FROM_BOM)
    fp.SetPosition(pcbnew.VECTOR2I(mm(OX + x), mm(OY + y)))
    board.Add(fp)


def users_of(net):
    return [r for r, p, *_ in nets[net]]


def sw_on(net):
    hits = [r for r in users_of(net) if r.startswith('SW')]
    assert len(hits) == 1, (net, hits)
    return hits[0]


def pullup_on(net):
    hits = [r for r in users_of(net) if re.fullmatch(r'R1\d\d', r)]
    assert len(hits) == 1, (net, hits)
    return hits[0]


def light_on(net):
    hits = [r for r in users_of(net) if r.startswith('D') or r in ('J5', 'J6', 'J7')]
    assert len(hits) == 1, (net, hits)
    return hits[0]


# --- left column: power in, the key, the Pi, the 125, the ADC
add('SW41', 4, 38)                  # key switch pads
add('J1', 16, 56)                   # the Pi's ribbon, 10 mm in: its left column's only way out is left
add('R4', 26, 69, 90)               # the lights' enable pull-up
add('U4', 32, 74)                   # 74AHCT125
add('C4', 43, 74, 90)
add('J4', 21, 113)                  # ADS1115 breakout socket
add('R5', 3, 117)
add('R6', 3, 121)
for k, pot in enumerate(('Pot1', 'Pot2', 'Pot3')):
    add(pot, 3, 128 + 6 * k)
# power in, next to the light pads it mostly feeds: the 12 V supply's wires
# (after the master switch, off the board), the fuse, and the buck
add('J3', 3, 150)                   # buck pads
add('J8', 3, 158)                   # 12V in
add('F1', 12, 170.5)                # fuse clips along the bottom edge, under the lights

# --- top: the five input chips, each under its 8 pad pairs and 8 pull-ups
# The pull-ups lie flat side by side, IN end up, +3.3V end down. An input's
# track comes down from its pads to the IN end and runs on under the
# resistors, between their legs, so their bodies are the crossings; the
# +3.3V ends join along the bottom and go left to the chip's VCC. Left to
# right, the order that reaches the chip's pins without crossing: D7-D4
# through the gaps of the near row, D3-D0 on it (pins 14 to 11).
IN_PINS = ['11', '12', '13', '14', '6', '5', '4', '3']       # D0-D3, D7-D4: the IN order
ORDER = [7, 3, 6, 2, 5, 1, 4, 0]                            # IN_PINS indices, left to right
SW_Y0 = 4.0
# variants for routing trials: PANEL_SW_Y0=3 (run 15's height), PANEL_ORDER=old (run 15's order)
import os
SW_Y0 = float(os.environ.get('PANEL_SW_Y0', SW_Y0))
if os.environ.get('PANEL_ORDER') == 'old':
    ORDER = [0, 4, 1, 5, 2, 6, 3, 7]
for g, ic in enumerate(('IR5', 'IR4', 'IR3', 'IR2', 'IR1')):
    gx = 30 + g * 35
    for k, i in enumerate(ORDER):
        net = pin_net[(ic, IN_PINS[i])]
        add(sw_on(net), gx + 3 + 4 * k, SW_Y0 + 9.2 * (k % 2), 270)   # pad 1 (GND) up, pad 2 (IN) down
        add(pullup_on(net), gx + 3 + 3.3 * k, 31.66, 90)          # pad 1 (+3.3V) down, pad 2 (IN) 10.16 up
    add(ic, gx + 8, 50, 90)          # pins 1-8 along the lower row, 16-9 the upper
for g, c in enumerate(('C15', 'C14', 'C13', 'C12', 'C11')):
    add(c, 30 + 35 * g + 4, 42, 270)   # pad 1 (+3.3V) level with the chip's VCC, pad 2 (GND) below

# --- bottom: three 595 + ULN2803 pairs, each above its 8 light pads
for g, (sr, uln, cap) in enumerate((('OR1', 'U1', 'C1'), ('OR2', 'U2', 'C2'), ('OR3', 'U3', 'C3'))):
    gx = 30 + g * 40
    add(sr, gx + 28, 122, 270)       # pins 8..1 on the upper row, 9..16 the lower
    add(uln, gx + 30, 142, 270)      # inputs 9..1 upper, outputs 10..18 lower
    add(cap, gx + 33, 126, 90)
    for i, o in enumerate(('18', '17', '16', '15', '14', '13', '12', '11')):
        lt = light_on(pin_net[(uln, o)])
        add(lt, gx + 37 - 5 * i, 161, 270)                      # pad 1 (OUT) up, pad 2 (+12V) down

# --- right: three MAX7219s, each beside its display's 12 pads at the edge
for g, (mx, disp, rset, cbig, csmall) in enumerate((('M1', 'L1', 'R1', 'C5', 'C6'),
                                                   ('M2', 'L2', 'R2', 'C7', 'C8'),
                                                   ('M3', 'L3', 'R3', 'C9', 'C10'))):
    y0 = 52 + g * 42
    add(mx, 166, y0)
    add(disp, 204, y0 + 1)
    add(rset, 153, y0 + 12, 90)
    add(csmall, 157, y0 + 8, 90)
    add(cbig, 160.5, y0 + 26, 90)

for name, (x, y) in (('H1', (25, 4)), ('H2', (W - 3.5, 4)), ('H3', (4, H - 4)), ('H4', (W - 3.5, H - 3.5))):
    add_hole(name, x, y)

missing = sorted(set(comps) - set(placed))
assert not missing, missing

# ---------------------------------------------------------------- outline
def edge(x1, y1, x2, y2):
    s = pcbnew.PCB_SHAPE(board)
    s.SetShape(pcbnew.SHAPE_T_SEGMENT)
    s.SetStart(pcbnew.VECTOR2I(mm(OX + x1), mm(OY + y1)))
    s.SetEnd(pcbnew.VECTOR2I(mm(OX + x2), mm(OY + y2)))
    s.SetLayer(pcbnew.Edge_Cuts)
    s.SetWidth(mm(0.1))
    board.Add(s)


edge(0, 0, W, 0); edge(W, 0, W, H); edge(W, H, 0, H); edge(0, H, 0, 0)

pcbnew.SaveBoard(OUT, board)
print('PLACED', len(placed), 'footprints;', len(nets), 'nets')
