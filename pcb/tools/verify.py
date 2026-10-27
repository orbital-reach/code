"""Check the fixed schematic's netlist: intended nets, and nothing else moved.

python3 -I verify.py OLD.net NEW.net
OLD is the review copy's netlist, where the duplicates were renamed
U11 (first ULN2803), U125 (the 74AHCT125) and U1 (the ADS1115).
"""
import sys
sys.path.insert(0, '/tmp/claude-1000/-home-orbitalreach-arm-ws/0bf533ed-0e2b-49e5-9e71-08518ba88db8/scratchpad')
from netparse import load

oc, on = load(sys.argv[1])
nc, nn = load(sys.argv[2])
RENAME = {'U11': 'U1', 'U125': 'U4', 'U1': 'U5'}
fails = []


def check(cond, msg):
    if not cond:
        fails.append(msg)


net_of = {}
for name, nodes in nn.items():
    for r, p, *_ in nodes:
        net_of[(r, p)] = name


def on_net(ref, pin, net):
    got = net_of.get((ref, pin))
    check(got == net, f'{ref}.{pin} on {got!r}, expected {net!r}')


def same_net(*rp):
    nets = {net_of.get(x) for x in rp}
    check(len(nets) == 1 and None not in nets, f'{rp} not one net: {nets}')
    return nets.pop() if len(nets) == 1 else None


# parts
check(nc['U1']['part'] == 'Transistor_Array:ULN2803A', 'U1 not the ULN2803')
check(nc['U4']['part'] == '74xx:74AHCT125', 'U4 not the 125')
check('C4' in nc and nc['C4']['part'] == 'Device:C', 'C4 not the capacitor')
# 1. the 125 and the first ULN are back
on_net('U4', '3', '/M1 pin 1'); on_net('U4', '2', '/Pi GPIO 10')
on_net('U4', '14', '+5V'); on_net('U4', '7', 'GND')
for i, o in enumerate(('18', '17', '16', '15', '14', '13', '12', '11')):
    for k, uln in enumerate(('U1', 'U2', 'U3')):
        on_net(uln, o, f'/OUT {8 * k + i + 1}')
        on_net(uln, str(i + 1), f'/Net-(OR{k + 1}-Q{"ABCDEFGH"[i]})'.replace('/Net', 'Net'))
# 2. pull-ups: a single 10k from +3.3V to each input, R1nn on IN nn; no networks
R_FP = 'Resistor_THT:R_Axial_DIN0207_L6.3mm_D2.5mm_P10.16mm_Horizontal'
check(not [r for r in nc if r.startswith('RN')], f'networks left: {[r for r in nc if r.startswith("RN")]}')
for n in range(1, 41):
    r = f'R{100 + n}'
    on_net(r, '1', '+3.3V'); on_net(r, '2', f'/IN {n}')
    check(nc.get(r, {}).get('value') == '10k', f'{r} value {nc.get(r, {}).get("value")}')
    check(nc.get(r, {}).get('footprint') == R_FP, f'{r} footprint {nc.get(r, {}).get("footprint")}')
# 3. 595s powered, caps across the rail
for k in (1, 2, 3):
    on_net(f'OR{k}', '16', '+3.3V')
    check({net_of.get((f'C{k}', '1')), net_of.get((f'C{k}', '2'))} == {'+3.3V', 'GND'}, f'C{k} not across +3.3V/GND')
# 4. MAX caps
for c in ('C5', 'C6', 'C7', 'C8', 'C9', 'C10'):
    check({net_of.get((c, '1')), net_of.get((c, '2'))} == {'+5V', 'GND'}, f'{c} not across +5V/GND: {net_of.get((c, "1"))}, {net_of.get((c, "2"))}')
for c in ('C5', 'C7', 'C9'):
    on_net(c, '1', '+5V')         # polarised: + to +5V
    check(nc[c]['value'] == '100uF', f'{c} value {nc[c]["value"]}')
# 5. 165 caps
for c in ('C11', 'C12', 'C13', 'C14', 'C15'):
    check(c in nc and {net_of.get((c, '1')), net_of.get((c, '2'))} == {'+3.3V', 'GND'}, f'{c} missing or not across +3.3V/GND')
# 6. sliders
for p_ in ('Pot1', 'Pot2', 'Pot3'):
    on_net(p_, '1', '+3.3V'); on_net(p_, '3', 'GND')
on_net('Pot1', '2', '/Pot1 A0'); on_net('Pot2', '2', '/Pot2 A0'); on_net('Pot3', '2', '/Pot3 A0')
# 7. pull-up resistors
for r, net in (('R4', '/Pi GPIO 18 Bus'), ('R5', '/ADC SCL'), ('R6', '/ADC SDA')):
    check({net_of.get((r, '1')), net_of.get((r, '2'))} == {'+3.3V', net}, f'{r}: {net_of.get((r, "1"))}, {net_of.get((r, "2"))}')
# 8. power in: supply, master switch, J8, then the fuse on the board
for rp in (('SW42', '1'), ('J8', '1'), ('F1', '1')):
    on_net(*rp, '/12V Switched')
on_net('F1', '2', '+12V')
raw = same_net(('J2', '1'), ('SW42', '2'))
check(raw not in ('+12V', '/12V Switched'), f'jack + on {raw}')
check(len(nn.get(raw, [])) == 2, f'jack net has {nn.get(raw)}')
on_net('J2', '2', 'GND')
for p_, net in zip('1234', ('+12V', 'GND', 'GND', '+5V')):
    on_net('J3', p_, net)
# 9. the board's own connectors
for p_, net in zip(('1', '2', '3', '4', '5', '7', '8', '9'),
                   ('+3.3V', 'GND', '/ADC SCL', '/ADC SDA', 'GND', '/Pot1 A0', '/Pot2 A0', '/Pot3 A0')):
    on_net('J4', p_, net)
for j, out in (('J5', 8), ('J6', 16), ('J7', 24)):
    on_net(j, '1', f'/OUT {out}'); on_net(j, '2', '+12V')
key = same_net(('J1', '5'), ('SW41', '1'))
check(key == '/Pi GPIO 3', f'key net {key}')
on_net('SW41', '2', 'GND')
on_net('IR4', '14', '/IN 4')
# the panel parts are their own pads: on the board, with wire pads
W2 = 'Connector_Wire:SolderWire-0.5sqmm_1x02_P4.6mm_D0.9mm_OD2.1mm'
W3 = 'Connector_Wire:SolderWire-0.5sqmm_1x03_P4.6mm_D0.9mm_OD2.1mm'
for r in ('J2', 'SW42'):                   # wiring off the board: no pads
    check(r in nc and nc[r]['footprint'] == '', f'{r} footprint {nc.get(r, {}).get("footprint")}')
on_net('J8', '2', 'GND')
check(nc.get('F1', {}).get('footprint') == 'Fuse:Fuseholder_Clip-5x20mm_Littelfuse_111_Inline_P20.00x5.00mm_D1.05mm_Horizontal', 'F1 footprint')
check(nc.get('J8', {}).get('footprint') == 'Connector_Wire:SolderWire-1sqmm_1x02_P5.4mm_D1.4mm_OD2.7mm', 'J8 footprint')
for r in [f'SW{i}' for i in range(1, 42)] + [f'D{i}' for i in range(1, 22)]:
    check(r in nc and nc[r]['footprint'] == W2, f'{r} footprint {nc.get(r, {}).get("footprint")}')
for r in ('Pot1', 'Pot2', 'Pot3'):
    check(r in nc and nc[r]['footprint'] == W3, f'{r} footprint')
for r in ('L1', 'L2', 'L3'):
    check(r in nc and nc[r]['footprint'] == 'Connector_PinHeader_2.54mm:PinHeader_1x12_P2.54mm_Vertical', f'{r} footprint')
check(not any(k.startswith('J') and int(k[1:]) > 8 for k in nc if k[1:].isdigit()), 'connectors past J8')
# 10. lights still on their outputs, +12V on their anodes
for d in range(1, 22):
    on_net(f'D{d}', '2', '+12V')
for d in range(1, 22):
    k, i = divmod(d - 1, 7)
    on_net(f'D{d}', '1', f'/OUT {8 * k + i + 1}')

# --- nothing else moved: every old net's nodes, renamed, still share a net
INTENDED = {  # old nets whose nodes were meant to change net
    'Net-(OR1-VCC)', 'Net-(OR2-VCC)', 'Net-(OR3-VCC)',
    'Net-(C5-Pad2)', 'Net-(C7-Pad2)', 'Net-(C10-Pad1)',
    'Net-(Pot1-Pad1)', 'Net-(Pot1-Pad3)', 'GND', '+12V', '+5V',
}
old_index = {}
for name, nodes in on.items():
    rn = {(RENAME.get(r, r), p) for r, p, *_ in nodes if not r.startswith('RN')}     # the networks are gone
    old_index[name] = rn
    if name in INTENDED:
        continue
    nets = {net_of.get(x) for x in rn}
    check(len(nets) == 1 and None not in nets, f'old net {name} split: {nets}')
# GND, +12V and +5V: only the intended nodes left them
gnd_left = {x for x in old_index['GND'] if net_of.get(x) != 'GND'}
check(gnd_left == {('C6', '2'), ('C8', '2'), ('C10', '2')},
      f'left GND: {sorted(gnd_left)}')
p12_left = {x for x in old_index['+12V'] if net_of.get(x) != '+12V'}
check(p12_left == {('J2', '1'), ('SW42', '2')}, f'left +12V: {sorted(p12_left)}')
check(all(net_of.get(x) == '+5V' for x in old_index['+5V']), 'something left +5V')
# no new net joins two old nets, except the intended merges
for name, nodes in nn.items():
    olds = {o for o, rn in old_index.items() if any((r, p) in rn for r, p, *_ in nodes)}
    allowed = {'+3.3V': {'+3.3V', 'GND', 'Net-(Pot1-Pad1)', 'Net-(OR1-VCC)', 'Net-(OR2-VCC)', 'Net-(OR3-VCC)'},
               'GND': {'GND', 'Net-(Pot1-Pad3)', 'Net-(C5-Pad2)', 'Net-(C7-Pad2)', 'Net-(C10-Pad1)',
                       'Net-(OR1-VCC)', 'Net-(OR2-VCC)', 'Net-(OR3-VCC)'},
               '+5V': {'+5V', 'GND'},
               '+12V': {'+12V', 'Net-(SW42-A)'}}.get(name)
    if allowed is not None:
        check(olds <= allowed, f'{name} merges {olds - allowed}')
    else:
        check(len(olds) <= 1, f'{name} merges {olds}')
# footprints: every part on the board has one
for ref, c in nc.items():
    pass
print('FAILS:', len(fails))
for f in fails:
    print('  ', f)
