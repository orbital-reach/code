"""Parse a KiCad s-expression netlist into components and nets."""
import re
import sys


def sexp(text):
    tokens = re.findall(r'\(|\)|"(?:[^"\\]|\\.)*"|[^\s()]+', text)
    stack = [[]]
    for tok in tokens:
        if tok == '(':
            stack.append([])
        elif tok == ')':
            done = stack.pop()
            stack[-1].append(done)
        else:
            stack[-1].append(tok[1:-1] if tok.startswith('"') else tok)
    return stack[0][0]


def find(node, key):
    return [c for c in node if isinstance(c, list) and c and c[0] == key]


def first(node, key, default=None):
    f = find(node, key)
    return f[0] if f else default


def load(path):
    tree = sexp(open(path).read())
    comps = {}
    for c in find(first(tree, 'components'), 'comp'):
        ref = first(c, 'ref')[1]
        val = first(c, 'value')[1]
        fp = first(c, 'footprint')
        lib = first(c, 'libsource')
        comps[ref] = dict(value=val, footprint=fp[1] if fp else '',
                          part=f"{first(lib, 'lib')[1]}:{first(lib, 'part')[1]}")
    nets = {}
    for n in find(first(tree, 'nets'), 'net'):
        name = first(n, 'name')[1]
        nodes = []
        for nd in find(n, 'node'):
            ref = first(nd, 'ref')[1]
            pin = first(nd, 'pin')[1]
            pf = first(nd, 'pinfunction')
            pt = first(nd, 'pintype')
            nodes.append((ref, pin, pf[1] if pf else '', pt[1] if pt else ''))
        nets[name] = nodes
    return comps, nets


if __name__ == '__main__':
    comps, nets = load(sys.argv[1])
    what = sys.argv[2] if len(sys.argv) > 2 else 'all'
    if what in ('comps', 'all'):
        for ref in sorted(comps, key=lambda r: (re.sub(r'\d', '', r), int(re.sub(r'\D', '', r) or 0))):
            c = comps[ref]
            print(f"{ref:8} {c['value']:24} {c['part']:34} {c['footprint'] or '-'}")
    if what in ('nets', 'all'):
        for name in sorted(nets):
            nodes = nets[name]
            print(f"{name}  [{len(nodes)}]: " + ', '.join(f'{r}.{p}({f})' if f else f'{r}.{p}' for r, p, f, _ in nodes))
