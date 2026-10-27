"""Apply the review's fixes to the control panel schematic.

python3 -I fix_schematic.py IN.kicad_sch OUT.kicad_sch

Every target is found by reference, label or traced connection, so the
script can be re-run on a newer save of the same drawing.
"""
import re
import sys

sys.path.insert(0, '/tmp/claude-1000/-home-orbitalreach-arm-ws/0bf533ed-0e2b-49e5-9e71-08518ba88db8/scratchpad')
import kisch
from kisch import fmt, new_uuid

LIB = '/tmp/.mount_kicadremp17350511091871881925/share/kicad/symbols'
SRC, DST = sys.argv[1], sys.argv[2]
t = open(SRC).read()

# ---------------------------------------------------------------- library
NEW_LIBS = [('Device', 'Fuse'), ('Connector_Generic', 'Conn_01x02'),
            ('Connector_Generic', 'Conn_01x04'), ('Connector_Generic', 'Conn_01x10')]
for lib, name in NEW_LIBS:
    if f'\t\t(symbol "{lib}:{name}"\n' in t:
        continue
    src = open(f'{LIB}/{lib}.kicad_symdir/{name}.kicad_sym').read()
    assert 'extends' not in src, name
    s = src.index(f'\t(symbol "{name}"\n')
    e = src.index('\n\t)\n', s) + 3
    blk = '\n'.join('\t' + l for l in src[s:e].split('\n'))
    blk = blk.replace(f'\t\t(symbol "{name}"\n', f'\t\t(symbol "{lib}:{name}"\n', 1)
    ls, le = kisch.lib_section(t)
    close = t.rindex('\n\t)', ls, le)  # the lib_symbols closing line
    t = t[:close] + '\n' + blk.rstrip('\n') + t[close:]
for lib, name in NEW_LIBS:
    assert t.count(f'\t\t(symbol "{lib}:{name}"\n') == 1, name

ROOT = kisch.root_uuid(t)
LP = kisch.lib_pins(t)
SYMS = kisch.placed_symbols(t)
WIRES = kisch.wires(t)
LABELS = kisch.anchors(t, 'label')
JUNCS = kisch.anchors(t, 'junction')

edits = []      # (start, end, replacement); replacement '' deletes
new_blocks = []
pending = {}   # symbol start -> (symbol, block text)


def sym(ref, unit=1):
    hits = [s for s in SYMS if s['ref'] == ref and s['unit'] == unit]
    assert len(hits) == 1, (ref, unit, len(hits))
    return hits[0]


def sym_lib(ref, lib_id):
    hits = [s for s in SYMS if s['ref'] == ref and s['lib_id'] == lib_id]
    assert len(hits) == 1, (ref, lib_id, len(hits))
    return hits[0]


def pin(s, n):
    return kisch.pin_points(s, LP)[n]


def power_at(p, lib_id=None):
    hits = [s for s in SYMS if s['lib_id'].startswith('power:') and (s['x'], s['y']) == p
            and (lib_id is None or s['lib_id'] == lib_id)]
    return hits


def translate(block, dx, dy, keep_uuid=True):
    b = re.sub(r'\(at ([-\d.]+) ([-\d.]+)',
               lambda m: f'(at {fmt(float(m.group(1)) + dx)} {fmt(float(m.group(2)) + dy)}', block)
    b = re.sub(r'\(xy ([-\d.]+) ([-\d.]+)\)',
               lambda m: f'(xy {fmt(float(m.group(1)) + dx)} {fmt(float(m.group(2)) + dy)})', b)
    if not keep_uuid:
        b = re.sub(r'\(uuid "[^"]+"\)', lambda m: f'(uuid "{new_uuid()}")', b)
    return b


def set_ref(block, ref):
    old = re.search(r'\(property "Reference" "([^"]*)"', block).group(1)
    n1 = block.count(f'(property "Reference" "{old}"')
    n2 = block.count(f'(reference "{old}")')
    assert n1 == 1 and n2 == 1, (old, n1, n2)
    return block.replace(f'(property "Reference" "{old}"', f'(property "Reference" "{ref}"') \
                .replace(f'(reference "{old}")', f'(reference "{ref}")')


def set_prop_value(block, name, value):
    pat = re.compile(r'\(property "' + name + r'" "((?:[^"\\]|\\.)*)"')
    assert len(pat.findall(block)) == 1, name
    value = value.replace('\\', '\\\\').replace('"', '\\"')
    return pat.sub(lambda m: f'(property "{name}" "{value}"', block)


def set_field(block, name, p, justify=None, hide=None):
    """Move a property's text, and set or clear its justification."""
    m = re.search(r'\t\t\(property "' + name + r'" .*?\n\t\t\)', block, re.S)
    assert m, name
    prop = m.group(0)
    prop = re.sub(r'\(at [-\d.]+ [-\d.]+ ([-\d.]+)\)', lambda a: f'(at {fmt(p[0])} {fmt(p[1])} {a.group(1)})', prop, count=1)
    prop = re.sub(r'\n\t\t\t\t\(justify [^)]*\)', '', prop)
    if justify:
        prop = prop.replace('\n\t\t\t\t\t(size 1.27 1.27)\n\t\t\t\t)',
                            f'\n\t\t\t\t\t(size 1.27 1.27)\n\t\t\t\t)\n\t\t\t\t(justify {justify})', 1)
        assert f'(justify {justify})' in prop, name
    if hide is True and '(hide yes)' not in prop:
        prop = prop.replace('\n\t\t\t(show_name', '\n\t\t\t(hide yes)\n\t\t\t(show_name', 1)
    return block[:m.start()] + prop + block[m.end():]


def set_flag(block, flag, value):
    assert block.count(f'\t\t({flag} ') == 1, flag
    return re.sub(r'\t\t\(' + flag + r' (yes|no)\)', f'\t\t({flag} {value})', block)


def replace_block(s, new_text):
    # symbols go through pending, so later steps edit the replaced text
    assert s['start'] not in pending, s['ref']
    pending[s['start']] = (s, new_text)


PWR_NUMS = [int(m) for m in re.findall(r'\(reference "#PWR0*(\d+)"\)', t)]
FLG_NUMS = [int(m) for m in re.findall(r'\(reference "#FLG0*(\d+)"\)', t)]
counters = {'#PWR': max(PWR_NUMS), '#FLG': max(FLG_NUMS)}


def next_ref(prefix):
    counters[prefix] += 1
    return f'{prefix}0{counters[prefix]}'


def template(lib_id, rot):
    for s in SYMS:
        if s['lib_id'] == lib_id and s['rot'] == rot:
            return s
    raise KeyError((lib_id, rot))


POWER_DESC = {}
for s in SYMS:
    if s['lib_id'].startswith('power:'):
        POWER_DESC[s['lib_id']] = s['props']['Description']


def power_symbol(name, p, rot, ref=None, hide_value=False):
    """A power symbol cloned from one of the same family and rotation."""
    lib_id = f'power:{name}'
    family = ['+3.3V', '+5V', '+12V']
    try:
        tpl = template(lib_id, rot)
    except KeyError:
        assert name in family, (name, rot)
        tpl = next(template(f'power:{f}', rot) for f in family
                   if any(s['lib_id'] == f'power:{f}' and s['rot'] == rot for s in SYMS))
    b = translate(tpl['text'], p[0] - tpl['x'], p[1] - tpl['y'], keep_uuid=False)
    if tpl['lib_id'] != lib_id:
        old = tpl['lib_id'].split(':')[1]
        b = b.replace(f'(lib_id "{tpl["lib_id"]}")', f'(lib_id "{lib_id}")')
        b = set_prop_value(b, 'Value', name)
        b = set_prop_value(b, 'Description', POWER_DESC.get(lib_id, POWER_DESC[tpl['lib_id']].replace(old, name)))
    b = set_ref(b, ref or next_ref('#FLG' if name == 'PWR_FLAG' else '#PWR'))
    if hide_value:
        b = set_field(b, 'Value', (p[0], p[1]), hide=True)
    return b


FOOTPRINTS = {}


def footprint(ref, fp):
    FOOTPRINTS[ref] = fp


# ------------------------------------------- 1. duplicate references
# The 74AHCT125 shares C4 with a capacitor: all five units become U4.
units = [s for s in SYMS if s['lib_id'] == '74xx:74AHCT125']
assert sorted(s['unit'] for s in units) == [1, 2, 3, 4, 5], [s['unit'] for s in units]
assert {s['ref'] for s in units} == {'C4'}
for s in units:
    pending[s['start']] = (s, set_ref(s['text'], 'U4'))
# The ADS1115 chip shares U1 with the first ULN2803. It lives on the
# breakout board, not this one: U5, kept as a drawing of what J15 plugs into.
ads = sym_lib('U1', 'Analog_ADC:ADS1115IDGS')
b = set_ref(ads['text'], 'U5')
b = set_flag(b, 'on_board', 'no')
b = set_prop_value(b, 'Footprint', '')
pending[ads['start']] = (ads, b)


def edit_sym(s, fn):
    cur = pending.get(s['start'], (s, s['text']))[1]
    pending[s['start']] = (s, fn(cur))


# ------------------------------------------- 2. pull-ups: a single 10k per input, where each network was
# Each network becomes eight resistors. A resistor's pin 2 sits on the
# network pin it replaces, so every wire to it is unchanged; its pin 1 is on
# a bus to +3.3V where the network's common pin was. R1nn pulls up IN nn.
R_FP = 'Resistor_THT:R_Axial_DIN0207_L6.3mm_D2.5mm_P10.16mm_Horizontal'
r_tpl = template('Device:R', 90.0)


def set_size(block, name, size):
    m = re.search(r'\t\t\(property "' + name + r'" .*?\n\t\t\)', block, re.S)
    assert m and m.group(0).count('(size 1.27 1.27)') == 1, name
    return block[:m.start()] + m.group(0).replace('(size 1.27 1.27)', f'(size {size} {size})') + block[m.end():]


PULLUPS = {}
for rn in ('RN1', 'RN2', 'RN3', 'RN4', 'RN5'):
    s = sym(rn)
    pts = kisch.pin_points(s, LP)
    p = pts['1']
    g = power_at(p, 'power:GND')
    assert len(g) == 1, (rn, g)
    g = g[0]
    assert g['rot'] == 270, (rn, g['rot'])   # pointing left; +3.3V pointing left is rot 90
    replace_block(g, power_symbol('+3.3V', p, 90, ref=g['ref']))
    replace_block(s, '')
    xs = {pts[k][0] for k in '23456789'}
    assert len(xs) == 1, (rn, xs)
    xp = xs.pop()
    xb = round(xp - 7.62, 2)
    rows = sorted(pts[k][1] for k in '23456789')        # top first
    assert p[1] == rows[-1] and p[0] < xb, (rn, p, xb)  # the common pin, level with the bottom row
    # nothing else in the network's old place
    for w in WIRES:
        for q in w['pts']:
            assert not (p[0] < q[0] < xp and rows[0] <= q[1] <= rows[-1]), (rn, 'wire end at', q)
    nums = []
    for k in '23456789':
        q = pts[k]
        _, found = kisch.trace(t, q)
        names = {f[1] for f in found if f[0] == 'label'}
        assert len(names) == 1, (rn, k, names)
        n = int(re.fullmatch(r'IN ?(\d+)', names.pop()).group(1))
        ref = f'R{100 + n}'
        ctr = (round(xp - 3.81, 3), q[1])
        b = translate(r_tpl['text'], ctr[0] - r_tpl['x'], ctr[1] - r_tpl['y'], keep_uuid=False)
        b = set_ref(b, ref)
        b = set_prop_value(b, 'Value', '10k')
        b = set_prop_value(b, 'Footprint', R_FP)
        b = set_size(set_field(b, 'Reference', ctr), 'Reference', 1)   # inside the body: rows are 2.54 apart
        b = set_field(b, 'Value', ctr, hide=True)                         # the note above says 10k
        rs = dict(r_tpl, x=ctr[0], y=ctr[1])
        assert pin(rs, '2') == q and pin(rs, '1') == (xb, q[1]), (ref, pin(rs, '1'), pin(rs, '2'))
        new_blocks.append(b)
        footprint(ref, R_FP)
        PULLUPS[n] = ref
        nums.append(n)
    for a, b2 in zip(rows, rows[1:]):
        new_blocks.append(kisch.wire_block((xb, a), (xb, b2)))
    for y in rows[1:]:
        new_blocks.append(kisch.junction_block((xb, y)))
    new_blocks.append(kisch.wire_block((xb, p[1]), p))
    new_blocks.append(kisch.text_block(f'R{100 + min(nums)}-R{100 + max(nums)}: 10k', (p[0], rows[0] - 3.81)))
assert sorted(PULLUPS) == list(range(1, 41)), sorted(PULLUPS)

# ------------------------------------------- 3. the 595s' capacitors off the VCC line
for c, ic in (('C1', 'OR1'), ('C2', 'OR2'), ('C3', 'OR3')):
    s = sym(c)
    p1, p2 = pin(s, '1'), pin(s, '2')
    assert p2 == pin(sym(ic), '16'), (c, p2)
    assert power_at(p1, 'power:+3.3V'), c
    dx, dy = -7.62, -7.62
    b = translate(s['text'], dx, dy)
    n1, n2 = (p1[0] + dx, p1[1] + dy), (p2[0] + dx, p2[1] + dy)
    b = set_field(b, 'Reference', (n1[0] - 2.54, n1[1] + 2.54), justify='right')
    b = set_field(b, 'Value', (n1[0] - 2.54, n1[1] + 5.08), justify='right')
    replace_block(s, b)
    new_blocks.append(kisch.wire_block(p1, p2))          # +3.3V straight to pin 16
    new_blocks.append(power_symbol('+3.3V', n1, 0))
    new_blocks.append(power_symbol('GND', n2, 0))

# ------------------------------------------- 4. MAX7219 capacitors side by side
for big, small in (('C5', 'C6'), ('C7', 'C8'), ('C9', 'C10')):
    sb, ss = sym(big), sym(small)
    mid = pin(sb, '2')
    assert mid == pin(ss, '1'), (big, small)
    far = pin(ss, '2')
    g = power_at(far, 'power:GND')
    assert len(g) == 1 and g[0]['rot'] == 90, (small, g)
    # The joint between them becomes ground, and the small one's far end
    # +5V: each then sits across +5V and GND.
    new_blocks.append(power_symbol('GND', mid, 0, hide_value=True))
    replace_block(g[0], power_symbol('+5V', far, 270, ref=g[0]['ref']))
    assert 'mu' in sb['props']['Value'], sb['props']['Value']
    edit_sym(sb, lambda b: set_prop_value(b, 'Value', '100uF'))

# ------------------------------------------- 5. a 100nF beside each 74HC165
cnum = max(int(s['ref'][1:]) for s in SYMS if re.fullmatch(r'C\d+', s['ref'] or ''))
assert cnum == 10, cnum
cap_tpl = template('Device:C', 90.0)
for i, ic in enumerate(('IR1', 'IR2', 'IR3', 'IR4', 'IR5')):
    v = pin(sym(ic), '16')
    assert power_at(v, 'power:+3.3V'), ic
    ctr = (v[0] - 15.24, v[1] - 2.54)
    ref = f'C{cnum + 1 + i}'
    b = translate(cap_tpl['text'], ctr[0] - cap_tpl['x'], ctr[1] - cap_tpl['y'], keep_uuid=False)
    b = set_ref(b, ref)
    b = set_prop_value(b, 'Value', '100nF')
    b = set_prop_value(b, 'Footprint', 'Capacitor_THT:C_Disc_D5.0mm_W2.5mm_P5.00mm')
    b = set_field(b, 'Reference', (ctr[0], ctr[1] + 3.81))
    b = set_field(b, 'Value', (ctr[0], ctr[1] + 6.35))
    new_blocks.append(b)
    cs = dict(cap_tpl, x=ctr[0], y=ctr[1])
    new_blocks.append(power_symbol('+3.3V', pin(cs, '1'), 0))
    new_blocks.append(power_symbol('GND', pin(cs, '2'), 90))
    footprint(ref, 'Capacitor_THT:C_Disc_D5.0mm_W2.5mm_P5.00mm')

# ------------------------------------------- 6. the sliders' ends to +3.3V and GND
for pot_pin, name in (('1', '+3.3V'), ('3', 'GND')):
    a, b2 = pin(sym('Pot1'), pot_pin), pin(sym('Pot2'), pot_pin)
    seg = [w for w in WIRES if set(w['pts']) == {a, b2}]
    assert len(seg) == 1, (pot_pin, len(seg))
    m = (round((a[0] + b2[0]) / 2 / 1.27) * 1.27, a[1])
    m = (round(m[0], 2), m[1])
    edits.append((seg[0]['start'], seg[0]['end'], kisch.wire_block(a, m) + '\n' + kisch.wire_block(m, b2)))
    new_blocks.append(power_symbol(name, m, 0))

# ------------------------------------------- 7. the panel's own parts
# They stay on the board: their footprints are the pads their wires solder to (step 14).
assert sum(1 for s in SYMS if s['lib_id'] in ('Switch:SW_Push', 'Switch:SW_SPST')) == 42
assert sum(1 for s in SYMS if s['lib_id'] == 'Device:LED') == 21

# ------------------------------------------- 8. lights: room for an OUT label on every output
OUT_DX = 15.24
uln_first = sym_lib('U1', 'Transistor_Array:ULN2803A')
moved_led_refs = set()
out_n = 0
for uln in (uln_first, sym('U2'), sym('U3')):
    pts = kisch.pin_points(uln, LP)
    leds = []
    for o in ('18', '17', '16', '15', '14', '13', '12', '11'):   # O1 .. O8
        out_n += 1
        p = pts[o]
        here = [s for s in SYMS if s['lib_id'] == 'Device:LED' and pin(s, '1') == p]
        assert len(here) <= 1, (uln['ref'], o)
        new_blocks.append(kisch.label_block(f'OUT {out_n}', p, 0))
        if here:
            leds.append(here[0])
            new_blocks.append(kisch.wire_block(p, (p[0] + OUT_DX, p[1])))
    assert len(leds) == 7, (uln['ref'], len(leds))
    # the group's +12V wiring: everything wired to the anodes
    ws, found = kisch.trace(t, pin(leds[0], '2'))
    led_refs = {f[1] for f in found if f[0] == 'pin' and f[3] == 'Device:LED'}
    others = [f for f in found if f[0] == 'pin' and f[3] != 'Device:LED']
    assert led_refs == {l['ref'] for l in leds}, (led_refs, [l['ref'] for l in leds])
    assert len(others) == 1 and others[0][3] == 'power:+12V', others
    assert all(f[0] in ('pin', 'junction') for f in found), found
    for l in leds:
        edit_sym(l, lambda b: translate(b, OUT_DX, 0))
        moved_led_refs.add(l['ref'])
    p12 = [s for s in SYMS if s['ref'] == others[0][1]][0]
    replace_block(p12, translate(p12['text'], OUT_DX, 0))
    traced_pts = set()
    for w in ws:
        traced_pts.update(w['pts'])
        edits.append((w['start'], w['end'], translate(w['text'], OUT_DX, 0)))
    for j in JUNCS:
        if (j['x'], j['y']) in traced_pts:
            edits.append((j['start'], j['end'], translate(j['text'], OUT_DX, 0)))
assert out_n == 24 and len(moved_led_refs) == 21

# ------------------------------------------- 9. the Pi: unused pins, and its 3.3 V flagged
j1 = sym('J1')
jp = kisch.pin_points(j1, LP)
assert jp['2'] == jp['4']
for n in ('2', '3', '7', '8', '10', '21', '26', '27', '28', '29', '31', '32', '33', '35', '36', '37'):
    new_blocks.append(kisch.no_connect_block(jp[n]))
p33 = jp['1']
assert power_at(p33, 'power:+3.3V'), p33
flag_end = (p33[0] + 10.16, p33[1])
new_blocks.append(kisch.wire_block(p33, flag_end))
new_blocks.append(power_symbol('PWR_FLAG', flag_end, 0))

# ------------------------------------------- 10. the key switch: room for a label on GPIO 3
sw41 = sym('SW41')
k1, k2 = pin(sw41, '1'), pin(sw41, '2')
assert k1 == jp['5'], (k1, jp['5'])
g = power_at(k2, 'power:GND')
assert len(g) == 1, g
KDX = 12.7
edit_sym(sw41, lambda b: translate(b, KDX, 0))
replace_block(g[0], translate(g[0]['text'], KDX, 0))
new_blocks.append(kisch.wire_block(k1, (k1[0] + KDX, k1[1])))
new_blocks.append(kisch.label_block('Pi GPIO 3', (k1[0] + 1.27, k1[1]), 0))

# ------------------------------------------- 11. power in: supply and master switch off the board, fuse on it
# The supply's + is not +12V until it has been through the master switch and
# the fuse. The switch's wire comes to the board as 12V Switched (J8), and
# F1, on the board, makes it +12V (step 13).
j2, sw42 = sym('J2'), sym('SW42')
j2p1 = pin(j2, '1')
s1, s2 = pin(sw42, '1'), pin(sw42, '2')
assert s2 == j2p1, (s2, j2p1)
p12 = power_at(j2p1, 'power:+12V')
flg = power_at(s1, 'power:PWR_FLAG')
assert len(p12) == 1 and len(flg) == 1, (p12, flg)
replace_block(p12[0], '')
for j in JUNCS:
    if (j['x'], j['y']) == j2p1:
        edits.append((j['start'], j['end'], ''))
new_blocks.append(kisch.label_block('12V Switched', s1, 0))

# ------------------------------------------- 12. IN4 is spelt like the others
in4 = [a for a in LABELS if a['name'] == 'IN4']
assert len(in4) == 1 and not [a for a in LABELS if a['name'] == 'IN 4']
edits.append((in4[0]['start'], in4[0]['end'], in4[0]['text'].replace('(label "IN4"', '(label "IN 4"', 1)))

# ------------------------------------------- 13. the board's own connectors
# The panel's switches, lights, sliders and displays are wired straight
# to the board: each has a footprint of solder pads (step 14), so its
# symbol is where its wires land. What is left needs symbols of its own.
G = 1.27


def connector(lib_name, ref, value, X, Y, pins_spec, fp):
    """pins_spec: list of (kind, name) per pin: ('label', 'IN 1'), ('power', 'GND'), ('nc', None)."""
    lib_id = f'Connector_Generic:{lib_name}'
    n = len(pins_spec)
    spec = LP[lib_id]
    top = max(py for *_, py in spec)
    bot = min(py for *_, py in spec)
    blk = kisch.symbol_block(lib_id, (X, Y), 0, ref, value, [str(i) for i in range(1, n + 1)], ROOT,
                             footprint=fp, ref_at=(X, Y - top - 2.54), value_at=(X, Y - bot + 2.54))
    new_blocks.append(blk)
    s = dict(lib_id=lib_id, x=X, y=Y, rot=0, unit=1)
    pts = kisch.pin_points(s, LP)
    for i, (kind, name) in enumerate(pins_spec, start=1):
        p = pts[str(i)]
        if kind == 'label':
            new_blocks.append(kisch.label_block(name, p, 180))
        elif kind == 'power':
            new_blocks.append(power_symbol(name, p, 270 if name == 'GND' else 90))
        elif kind == 'nc':
            new_blocks.append(kisch.no_connect_block(p))
    footprint(ref, fp)


WIRE2 = 'Connector_Wire:SolderWire-0.5sqmm_1x02_P4.6mm_D0.9mm_OD2.1mm'
WIRE3 = 'Connector_Wire:SolderWire-0.5sqmm_1x03_P4.6mm_D0.9mm_OD2.1mm'
WIRE4 = 'Connector_Wire:SolderWire-0.5sqmm_1x04_P4.6mm_D0.9mm_OD2.1mm'
row1, row3 = 48 * G, 66 * G
cols = [32 * G, 68 * G, 104 * G, 140 * G, 176 * G]
connector('Conn_01x04', 'J3', 'Buck', cols[0], row1,
          [('power', '+12V'), ('power', 'GND'), ('power', 'GND'), ('power', '+5V')], WIRE4)
connector('Conn_01x10', 'J4', 'ADS1115 breakout', cols[1], row1,
          [('power', '+3.3V'), ('power', 'GND'), ('label', 'ADC SCL'), ('label', 'ADC SDA'), ('power', 'GND'),
           ('nc', None), ('label', 'Pot1 A0'), ('label', 'Pot2 A0'), ('label', 'Pot3 A0'), ('nc', None)],
          'Connector_PinSocket_2.54mm:PinSocket_1x10_P2.54mm_Vertical')
# the three outputs with no light yet, so one can be added without rework
for k, out in enumerate((8, 16, 24)):
    connector('Conn_01x02', f'J{5 + k}', 'Spare light', cols[2], row1 - 6 * G + k * 8 * G,
              [('label', f'OUT {out}'), ('power', '+12V')], WIRE2)
# J8: the supply's two wires, after the master switch
connector('Conn_01x02', 'J8', '12V in', cols[2], row1 + 18 * G,
          [('label', '12V Switched'), ('power', 'GND')],
          'Connector_Wire:SolderWire-1sqmm_1x02_P5.4mm_D1.4mm_OD2.7mm')
# F1: the fuse, on the board, between J8 and everything on +12V
FUSE_FP = 'Fuse:Fuseholder_Clip-5x20mm_Littelfuse_111_Inline_P20.00x5.00mm_D1.05mm_Horizontal'
fuse_ctr = (cols[2], row1 + 32 * G)
fb = kisch.symbol_block('Device:Fuse', fuse_ctr, 90, 'F1', '3A slow-blow, 5x20mm', ['1', '2'], ROOT,
                        footprint=FUSE_FP, description='Fuse',
                        ref_at=(fuse_ctr[0], fuse_ctr[1] - 2.54), value_at=(fuse_ctr[0], fuse_ctr[1] + 2.54))
for name in ('Reference', 'Value'):       # a field's angle is the symbol's own: 90 reads level here
    fb, n = re.subn(r'(\(property "' + name + r'" "[^"]*"\n\t\t\t\(at [-\d.]+ [-\d.]+) 0\)', r'\1 90)', fb)
    assert n == 1, (name, n)
new_blocks.append(fb)
fs = dict(lib_id='Device:Fuse', x=fuse_ctr[0], y=fuse_ctr[1], rot=90.0, unit=1)
f_in, f_out = pin(fs, '1'), pin(fs, '2')
assert f_in[0] < f_out[0] and f_in[1] == f_out[1] == fuse_ctr[1], (f_in, f_out)
new_blocks.append(kisch.label_block('12V Switched', f_in, 180))
f_end = (f_out[0] + 7.62, f_out[1])
new_blocks.append(kisch.wire_block(f_out, f_end))
new_blocks.append(power_symbol('+12V', f_end, 270))
new_blocks.append(power_symbol('PWR_FLAG', f_end, 0))
footprint('F1', FUSE_FP)
# +5V comes from the buck through J3: flag it as driven
stub_a, stub_b = (cols[0] - 16 * G, row1 + 12 * G), (cols[0] - 8 * G, row1 + 12 * G)
new_blocks.append(kisch.wire_block(stub_a, stub_b))
new_blocks.append(power_symbol('+5V', stub_a, 0))
new_blocks.append(power_symbol('PWR_FLAG', stub_b, 0))

# pull-ups: the lights' enable (section 10), and I2C on GPIO 20/21
for k, (ref, val, net) in enumerate((('R4', '10k', 'Pi GPIO 18 Bus'), ('R5', '4.7k', 'ADC SCL'), ('R6', '4.7k', 'ADC SDA'))):
    ctr = (cols[3] + 4 * G, row1 - 6 * G + k * 8 * G)
    b = translate(r_tpl['text'], ctr[0] - r_tpl['x'], ctr[1] - r_tpl['y'], keep_uuid=False)
    b = set_ref(b, ref)
    b = set_prop_value(b, 'Value', val)
    b = set_prop_value(b, 'Footprint', 'Resistor_THT:R_Axial_DIN0207_L6.3mm_D2.5mm_P10.16mm_Horizontal')
    new_blocks.append(b)
    rs = dict(r_tpl, x=ctr[0], y=ctr[1])
    a1, a2 = pin(rs, '1'), pin(rs, '2')
    left, right = (a1, a2) if a1[0] < a2[0] else (a2, a1)
    new_blocks.append(power_symbol('+3.3V', left, 90))
    new_blocks.append(kisch.label_block(net, right, 0))
    footprint(ref, 'Resistor_THT:R_Axial_DIN0207_L6.3mm_D2.5mm_P10.16mm_Horizontal')

NOTES = [
    ((cols[0] - 25 * G, row1 - 20 * G),
     'WIRES SOLDER STRAIGHT TO THE BOARD. Every switch (SW), light (D), slider (Pot) and display (L)\n'
     'on this sheet is mounted on the panel, not the board: its footprint is the solder pads its wires go to.\n'
     'The 12 V supply (J2) and the master switch (SW42) are wiring, off the board:\n'
     'the wires from the master switch solder to J8, and the fuse F1 on the board protects everything after it.\n'
     'Switches and lights: 2 pads each. Lights: pad 1 (square) is the light\'s minus side, pad 2 is +12V.\n'
     'Sliders: 3 pads (1 = +3.3V end, 2 = wiper, 3 = GND end). Displays: 12 pads, numbered as the display\'s own pins.'),
    ((cols[0] - 25 * G, row3),
     'J3: the buck converter is a module off this board, wired here.\n'
     'Set its output to 5.0 V with a meter BEFORE anything is connected to it.'),
    ((cols[0] - 25 * G, row3 + 5 * G),
     'J4: the ADS1115 breakout plugs in here (U5 is the chip on it).\n'
     'Check this pin order against your breakout before layout.'),
    ((cols[0] - 25 * G, row3 + 10 * G),
     'R4 keeps the lights dark until the Pi drives GPIO 18 low.\n'
     'R5, R6: I2C pull-ups for GPIO 20/21, which have none on the Pi.'),
]
for p, msg in NOTES:
    new_blocks.append(kisch.text_block(msg, p))

# ------------------------------------------- 14. footprints for the parts on the board
for r in ('IR1', 'IR2', 'IR3', 'IR4', 'IR5', 'OR1', 'OR2', 'OR3'):
    footprint(r, 'Package_DIP:DIP-16_W7.62mm_Socket_LongPads')
for r in ('U1', 'U2', 'U3'):
    footprint(r, 'Package_DIP:DIP-18_W7.62mm_Socket_LongPads')
footprint('U4', 'Package_DIP:DIP-14_W7.62mm_Socket_LongPads')
for r in ('M1', 'M2', 'M3'):
    footprint(r, 'Package_DIP:DIP-24_W7.62mm_Socket_LongPads')
for r in ('C1', 'C2', 'C3', 'C4', 'C6', 'C8', 'C10'):
    footprint(r, 'Capacitor_THT:C_Disc_D5.0mm_W2.5mm_P5.00mm')
for r in ('C5', 'C7', 'C9'):
    footprint(r, 'Capacitor_THT:CP_Radial_D6.3mm_P2.50mm')
for r in ('R1', 'R2', 'R3'):
    footprint(r, 'Resistor_THT:R_Axial_DIN0207_L6.3mm_D2.5mm_P10.16mm_Horizontal')
footprint('J1', 'Connector_IDC:IDC-Header_2x20_P2.54mm_Vertical')
# the 12 V supply and the master switch are wiring, off the board: J8 takes the wires
edit_sym(sym('J2'), lambda b: set_prop_value(set_prop_value(set_flag(b, 'on_board', 'no'), 'Footprint', ''),
                                             'Value', '12V supply'))
edit_sym(sym('SW42'), lambda b: set_flag(b, 'on_board', 'no'))
# the panel's parts: the pads their wires solder to
for s in SYMS:
    if s['lib_id'] in ('Switch:SW_Push', 'Device:LED'):
        footprint(s['ref'], WIRE2)
    elif s['lib_id'] == 'Device:R_Potentiometer':
        footprint(s['ref'], WIRE3)
for r in ('L1', 'L2', 'L3'):
    footprint(r, 'Connector_PinHeader_2.54mm:PinHeader_1x12_P2.54mm_Vertical')

for s in SYMS:
    r = s['ref']
    if s['lib_id'] == 'Analog_ADC:ADS1115IDGS':
        continue      # U5 now, off the board
    if s['lib_id'] == '74xx:74AHCT125':
        r = 'U4'
    if r in FOOTPRINTS:
        edit_sym(s, lambda b, fp=FOOTPRINTS[r]: set_prop_value(b, 'Footprint', fp))

# ---------------------------------------------------------------- apply
for start, (s, b) in pending.items():
    assert not any(e[0] == start for e in edits), s['ref']
    edits.append((s['start'], s['end'], b))
edits.sort()
for a, b in zip(edits, edits[1:]):
    assert a[1] <= b[0], ('overlapping edits', a[:2], b[:2])
out = []
last = 0
for s, e, rep in edits:
    out.append(t[last:s])
    out.append(rep)
    last = e
out.append(t[last:])
t2 = ''.join(out)
# drop blank lines left by deleted blocks
t2 = re.sub(r'\n\n+', '\n', t2)
ins = t2.index('\n\t(sheet_instances')
t2 = t2[:ins] + '\n' + '\n'.join(new_blocks) + t2[ins:]

# ---------------------------------------------------------------- gates, before writing
assert t2.count('(') == t2.count(')'), 'unbalanced'
assert len(re.findall(r'\(lib_id "74xx:74AHCT125"\)', t2)) == 5
assert len(re.findall(r'\(reference "U4"\)', t2)) == 5, len(re.findall(r'\(reference "U4"\)', t2))
assert len(re.findall(r'\(reference "U5"\)', t2)) == 1
assert len(re.findall(r'\(label "IN4"', t2)) == 0
assert len(re.findall(r'\(label "IN 4"', t2)) == 1, len(re.findall(r'\(label "IN 4"', t2))
assert '\\"mu\\"' not in t2 and 'mu\\"F' not in t2, 'mu left'
for sy in kisch.placed_symbols(t2):
    if sy['lib_id'].startswith('power:') or '(on_board no)' in sy['text']:
        continue
    assert sy['props'].get('Footprint'), ('no footprint', sy['ref'])
refs = re.findall(r'\(reference "([^"]+)"\)\s*\(unit (\d+)\)', t2)
dups = {r for r in refs if refs.count(r) > 1}
assert not dups, dups
open(DST, 'w').write(t2)
print('WRITTEN', DST, 'new blocks', len(new_blocks), 'edits', len(edits))
