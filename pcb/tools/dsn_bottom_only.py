"""Make every component padstack in a Specctra DSN bottom-only.

KiCad's exporter gives through-hole pads copper on every layer, whatever
the board file says. On an unplated board a part is soldered underneath
only, so its pads must not take top-layer traces. Vias keep both layers.

python3 -I dsn_bottom_only.py IN.dsn OUT.dsn
"""
import re
import sys

src, dst = sys.argv[1], sys.argv[2]
t = open(src).read()
# optional: drills.json, {footprint id: {pad number: drill in um}}; the
# keepouts are then the drill plus 0.6 mm rather than the whole pad
import json
DRILLS = json.load(open(sys.argv[3])) if len(sys.argv) > 3 else None


def block_end(text, start):
    depth = 0
    for i in range(start, len(text)):
        if text[i] == '(':
            depth += 1
        elif text[i] == ')':
            depth -= 1
            if depth == 0:
                return i + 1
    raise ValueError('unbalanced')


out, last, stacks, removed = [], 0, 0, 0
for m in re.finditer(r'\(padstack (\S+)', t):
    s = m.start()
    e = block_end(t, s)
    name = m.group(1)
    blk = t[s:e]
    if not name.startswith('"Via') and not name.startswith('Via'):
        stacks += 1
        pieces, pos = [], 0
        for sm in re.finditer(r'\(shape \(\w+ F\.Cu', blk):
            ss = sm.start()
            se = block_end(blk, ss)
            # take the whitespace before it too
            ws = len(blk[:ss]) - len(blk[:ss].rstrip())
            pieces.append(blk[pos:ss - ws])
            pos = se
            removed += 1
        pieces.append(blk[pos:])
        blk = ''.join(pieces)
        assert 'F.Cu' not in blk, name
        assert 'B.Cu' in blk, name
    out.append(t[last:s])
    out.append(blk)
    last = e
out.append(t[last:])
t2 = ''.join(out)

# With its top copper gone, a pin's hole is invisible to the router on
# F.Cu, and it ran top traces straight over holes that will be drilled
# through them. Put a top-layer keepout the size of the pad on every pin,
# inside the footprint image so it moves with the part.
def pad_size(stack):
    dims = stack.split('Pad_', 1)[1].split('_', 1)[0]
    return max(float(v) for v in dims.split('x'))


pin_re = re.compile(r'\n(\s*)\(pin (\S+)(?: \(rotate [-\d.]+\))? (\S+) ([-\d.]+) ([-\d.]+)\)')
out, last, keepouts = [], 0, 0
for m in re.finditer(r'\(image ("[^"]+"|[^\s()]+)', t2):
    s = m.start()
    e = block_end(t2, s)
    blk = t2[s:e]
    fpid = m.group(1).strip('"').split('::')[0]
    adds = []
    for pm in pin_re.finditer(blk):
        indent, stack, name, x, y = pm.groups()
        if DRILLS is not None:
            dia = DRILLS[fpid][name.split('@')[0]] + 600
        else:
            dia = pad_size(stack)
        adds.append(f'\n{indent}(keepout "" (circle F.Cu {dia:.0f} {x} {y}))')
    keepouts += len(adds)
    close = blk.rstrip().rfind(')')
    blk = blk[:close].rstrip() + ''.join(adds) + '\n    )'
    out.append(t2[last:s])
    out.append(blk)
    last = e
out.append(t2[last:])
t2 = ''.join(out)
npins = len(re.findall(r'\(pin ', t2))
assert keepouts == npins, (keepouts, npins)

# Pull the routing boundary in 0.75 mm: the Hive asks for 1 mm of copper
# to edge, and the router keeps only its 0.3 mm clearance from the boundary.
b = re.search(r'\(boundary\s*\(path pcb 0\s+([-\d\s.]+)\)\s*\)', t2)
nums = [float(v) for v in b.group(1).split()]
xs, ys = nums[0::2], nums[1::2]
x0, x1, y0, y1 = min(xs) + 750, max(xs) - 750, min(ys) + 750, max(ys) - 750
assert len(set(xs)) == 2 and len(set(ys)) == 2, 'boundary is not a rectangle'
rect = f'(boundary\n      (path pcb 0  {x1:.0f} {y0:.0f}  {x0:.0f} {y0:.0f}  {x0:.0f} {y1:.0f}  {x1:.0f} {y1:.0f}  {x1:.0f} {y0:.0f})\n    )'
t2 = t2[:b.start()] + rect + t2[b.end():]
print(f'KEEPOUTS: {keepouts} pin keepouts on F.Cu; boundary pulled in 0.75 mm')
assert t2.count('(') == t2.count(')')
via = re.search(r'\(padstack "?Via[^\n]*\n(.*?)\n    \)', t2, re.S)
assert via and 'F.Cu' in via.group(0) and 'B.Cu' in via.group(0), 'via lost a layer'
open(dst, 'w').write(t2)
print(f'BOTTOM-ONLY: {stacks} padstacks, {removed} top shapes removed; via kept on both layers')
