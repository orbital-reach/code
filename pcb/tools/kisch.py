"""Read and edit a KiCad 10 .kicad_sch as text, block by block.

Top-level items are found by their tab-indented opening line, so edits
replace, delete or insert whole blocks and leave the rest byte for byte.
"""
import math
import re
import uuid as uuidlib

from netparse import sexp, find, first

ROOT_UUID_RE = re.compile(r'^\t\(uuid "([^"]+)"\)', re.M)


def new_uuid():
    return str(uuidlib.uuid4())


def blocks(text, kind):
    """(start, end, block_text) for every top-level item of a kind."""
    out = []
    for m in re.finditer(r'\n\t\(' + kind + r'\b', text):
        s = m.start() + 1
        e = text.index('\n\t)', s) + 3
        out.append((s, e, text[s:e]))
    return out


def lib_section(text):
    s = text.index('\n\t(lib_symbols') + 1
    e = text.index('\n\t)', s) + 3
    return s, e


def lib_pins(text):
    """{lib_id: [(unit, number, name, x, y)]} from the lib_symbols cache."""
    s, e = lib_section(text)
    tree = sexp(text[s:e])
    pins = {}
    for sym in find(tree, 'symbol'):
        name = sym[1]
        base = name.split(':', 1)[1]
        lst = []
        for sub in find(sym, 'symbol'):
            m = re.match(re.escape(base) + r'_(\d+)_(\d+)$', sub[1])
            unit, style = int(m.group(1)), int(m.group(2))
            if style not in (0, 1):
                continue
            for p in find(sub, 'pin'):
                at = first(p, 'at')
                num = first(p, 'number')[1]
                pname = first(p, 'name')[1]
                lst.append((unit, num, pname, float(at[1]), float(at[2])))
        pins[name] = lst
    return pins


def placed_symbols(text):
    out = []
    for s, e, blk in blocks(text, 'symbol'):
        if '\t\t(lib_id' not in blk[:80]:
            continue
        tree = sexp(blk)
        at = first(tree, 'at')
        props = {p[1]: p[2] for p in find(tree, 'property')}
        out.append(dict(start=s, end=e, text=blk,
                        lib_id=first(tree, 'lib_id')[1],
                        x=float(at[1]), y=float(at[2]), rot=float(at[3]),
                        unit=int(first(tree, 'unit')[1]),
                        ref=props.get('Reference'), value=props.get('Value'),
                        props=props))
    return out


def pin_points(sym, libpins, sign=1):
    """{pin number: (x, y)} on the sheet for one placed symbol."""
    r = math.radians(sym['rot']) * sign
    pts = {}
    for unit, num, name, px, py in libpins[sym['lib_id']]:
        if unit not in (0, sym['unit']):
            continue
        # library y points up, the sheet's y points down
        lx, ly = px, -py
        x = sym['x'] + lx * math.cos(r) + ly * math.sin(r)
        y = sym['y'] - lx * math.sin(r) + ly * math.cos(r)
        pts[num] = (round(x, 2), round(y, 2))
    return pts


def wires(text):
    out = []
    for s, e, blk in blocks(text, 'wire'):
        xy = [(round(float(a), 2), round(float(b), 2))
              for a, b in re.findall(r'\(xy ([-\d.]+) ([-\d.]+)\)', blk)]
        out.append(dict(start=s, end=e, text=blk, pts=xy))
    return out


def anchors(text, kind):
    out = []
    for s, e, blk in blocks(text, kind):
        m = re.search(r'\(at ([-\d.]+) ([-\d.]+)', blk)
        name = re.match(r'\t\(' + kind + r' "([^"]*)"', blk)
        out.append(dict(start=s, end=e, text=blk,
                        x=round(float(m.group(1)), 2), y=round(float(m.group(2)), 2),
                        name=name.group(1) if name else None))
    return out


def fmt(v):
    s = f'{v:.4f}'.rstrip('0').rstrip('.')
    return '0' if s == '-0' else s


def wire_block(p1, p2):
    return (f'\t(wire\n\t\t(pts\n\t\t\t(xy {fmt(p1[0])} {fmt(p1[1])}) (xy {fmt(p2[0])} {fmt(p2[1])})\n'
            f'\t\t)\n\t\t(stroke\n\t\t\t(width 0)\n\t\t\t(type default)\n\t\t)\n'
            f'\t\t(uuid "{new_uuid()}")\n\t)')


def label_block(name, p, angle=0):
    just = {0: 'left bottom', 180: 'right bottom', 90: 'left bottom', 270: 'right bottom'}[angle]
    return (f'\t(label "{name}"\n\t\t(at {fmt(p[0])} {fmt(p[1])} {angle})\n'
            f'\t\t(effects\n\t\t\t(font\n\t\t\t\t(size 1.27 1.27)\n\t\t\t)\n'
            f'\t\t\t(justify {just})\n\t\t)\n\t\t(uuid "{new_uuid()}")\n\t)')


def no_connect_block(p):
    return f'\t(no_connect\n\t\t(at {fmt(p[0])} {fmt(p[1])})\n\t\t(uuid "{new_uuid()}")\n\t)'


def junction_block(p):
    return (f'\t(junction\n\t\t(at {fmt(p[0])} {fmt(p[1])})\n\t\t(diameter 0)\n'
            f'\t\t(color 0 0 0 0)\n\t\t(uuid "{new_uuid()}")\n\t)')


def text_block(msg, p, size=1.27):
    msg = msg.replace('\\', '\\\\').replace('"', '\\"').replace('\n', '\\n')
    return (f'\t(text "{msg}"\n\t\t(exclude_from_sim no)\n\t\t(at {fmt(p[0])} {fmt(p[1])} 0)\n'
            f'\t\t(effects\n\t\t\t(font\n\t\t\t\t(size {size} {size})\n\t\t\t)\n'
            f'\t\t\t(justify left bottom)\n\t\t)\n\t\t(uuid "{new_uuid()}")\n\t)')


def prop_block(name, value, p, hide=False, rot=0, justify=None):
    value = value.replace('\\', '\\\\').replace('"', '\\"')
    lines = [f'\t\t(property "{name}" "{value}"',
             f'\t\t\t(at {fmt(p[0])} {fmt(p[1])} {rot})']
    if hide:
        lines.append('\t\t\t(hide yes)')
    lines += ['\t\t\t(show_name no)', '\t\t\t(do_not_autoplace no)',
              '\t\t\t(effects', '\t\t\t\t(font', '\t\t\t\t\t(size 1.27 1.27)', '\t\t\t\t)']
    if justify:
        lines.append(f'\t\t\t\t(justify {justify})')
    lines += ['\t\t\t)', '\t\t)']
    return '\n'.join(lines)


def symbol_block(lib_id, p, rot, ref, value, pins, root_uuid, unit=1,
                 footprint='', description='', on_board=True, ref_at=None,
                 value_at=None, ref_hidden=False, value_hidden=False,
                 justify=None, in_bom=True):
    """A placed symbol in KiCad 10's layout. pins: the pin numbers of the unit."""
    x, y = p
    ref_at = ref_at or (x + 2.54, y - 2.54)
    value_at = value_at or (x + 2.54, y + 2.54)
    parts = [f'\t(symbol\n\t\t(lib_id "{lib_id}")\n\t\t(at {fmt(x)} {fmt(y)} {rot})',
             f'\t\t(unit {unit})\n\t\t(body_style 1)\n\t\t(exclude_from_sim no)',
             f'\t\t(in_bom {"yes" if in_bom else "no"})\n\t\t(on_board {"yes" if on_board else "no"})',
             '\t\t(in_pos_files yes)\n\t\t(dnp no)',
             f'\t\t(uuid "{new_uuid()}")',
             prop_block('Reference', ref, ref_at, hide=ref_hidden, justify=justify),
             prop_block('Value', value, value_at, hide=value_hidden, justify=justify),
             prop_block('Footprint', footprint, (x, y), hide=True),
             prop_block('Datasheet', '', (x, y), hide=True),
             prop_block('Description', description, (x, y), hide=True)]
    for n in pins:
        parts.append(f'\t\t(pin "{n}"\n\t\t\t(uuid "{new_uuid()}")\n\t\t)')
    parts.append(f'\t\t(instances\n\t\t\t(project "pcb"\n\t\t\t\t(path "/{root_uuid}"\n'
                 f'\t\t\t\t\t(reference "{ref}")\n\t\t\t\t\t(unit {unit})\n\t\t\t\t)\n\t\t\t)\n\t\t)\n\t)')
    return '\n'.join(parts)


def root_uuid(text):
    return ROOT_UUID_RE.search(text).group(1)


def on_segment(p, a, b, tol=0.01):
    (x, y), (x1, y1), (x2, y2) = p, a, b
    if abs((x2 - x1) * (y - y1) - (y2 - y1) * (x - x1)) > tol * max(1, abs(x2 - x1) + abs(y2 - y1)):
        return False
    return min(x1, x2) - tol <= x <= max(x1, x2) + tol and min(y1, y2) - tol <= y <= max(y1, y2) + tol


def items_at_points(text):
    """Everything that connects at a point: pins, power symbols, labels, flags."""
    lp = lib_pins(text)
    items = []
    for s in placed_symbols(text):
        for n, p in pin_points(s, lp).items():
            items.append((p, ('pin', s['ref'], n, s['lib_id'], s['value'])))
    for k in ('label', 'no_connect', 'junction'):
        for a in anchors(text, k):
            items.append(((a['x'], a['y']), (k, a['name'])))
    return items


def trace(text, start):
    """Wires reached from a point, and the items on them."""
    ws = wires(text)
    items = items_at_points(text)
    seen_w, frontier, pts = set(), [start], {start}
    while frontier:
        p = frontier.pop()
        for i, w in enumerate(ws):
            if i in seen_w:
                continue
            a, b = w['pts']
            if on_segment(p, a, b) or any(on_segment(q, a, b) for q in (p,)):
                seen_w.add(i)
                for q in (a, b):
                    if q not in pts:
                        pts.add(q); frontier.append(q)
                # points of other items lying on this segment join it too
                for ip, it in items:
                    if ip not in pts and on_segment(ip, a, b):
                        pts.add(ip); frontier.append(ip)
    found = [it for ip, it in items if ip in pts]
    return [ws[i] for i in sorted(seen_w)], found
