#!/usr/bin/env python3
"""
Read Elephant's Atom firmware (the myCobot 280's end board, an ESP32) without
running it: which servo registers it writes, and from where.

    python3 scripts/atom_firmware_scan.py segments FW.bin
    python3 scripts/atom_firmware_scan.py writes   FW.bin        # every fixed-register servo write
    python3 scripts/atom_firmware_scan.py refs     FW.bin ADDR   # what loads, calls or lists ADDR
    python3 scripts/atom_firmware_scan.py func     FW.bin ADDR   # the function holding ADDR
    python3 scripts/atom_firmware_scan.py dis      FW.bin START END

Written on 2026-10-20 to answer "does Elephant's code ever change the gripper's
torque limit?" - the findings are in docs/gripper-handoff.md, under
"Who sets the gripper's torque cap". The firmware images live in the arm backup,
~/mycobot-jn-irreplaceable-2026-09-30.tar.gz, under mycobottesttool/ino/
(v6.4 and v6.5; the arm itself reports 7.3, which is not published). It reads
the file and nothing else; nothing here talks to the arm.

Needs capstone 6 (the first with Xtensa), which is not a dependency of this
workspace. Keep it in a venv outside the repo:

    python3 -m venv /tmp/fwvenv && /tmp/fwvenv/bin/pip install 'capstone>=6'
    /tmp/fwvenv/bin/python scripts/atom_firmware_scan.py writes FW.bin

THE TRAPS, each of which cost a step the first time:

- Linear disassembly loses sync on the literal pools and tables between
  functions, silently, and then misses most references. So `refs` scans
  EVERY byte offset for an l32r or call8 encoding that lands on the address,
  and `func` takes function bounds from .eh_frame (records 0x18 long:
  length, CIE pointer, pc_begin, pc_range).
- Those .eh_frame records hold function addresses, so a function's address
  found in data is usually its unwind record, NOT a vtable.
- call8 passes arguments in a10 (this), a11, a12, ... Feetech's SCServo
  wrappers take (this, id, register, value or buffer, length), so a12 is the
  register. A constant next to it is not necessarily a servo id: the 7 beside
  register 41 is the LENGTH of SMS_STS::WritePosEx's buffer.
- memset(buf, 0, 16) also has a12 = 16. `writes` therefore only counts calls
  into the servo library's own wrappers, which it finds as the callers of
  writeBuf (the target called with instruction 3 and 4 in a15). Read and
  ping go through writeBuf too, so a row can be a read: in v6.5, wrapper
  0x400e1e74 at register 56 with length 15 is the status read.
- `writes` sees only fixed register addresses. A register chosen at run time
  (set_servo_data's, or a value passed in, like the torque in setMaxTorque)
  shows up as the wrapper call with no a12, so follow the call chain with
  `refs` from the fixed-address write upwards.
"""
import argparse
import re
import struct
import sys


def load(path):
    data = open(path, 'rb').read()
    if data[0] != 0xE9:
        sys.exit('%s: not an ESP32 app image (magic %#x)' % (path, data[0]))
    segs, off = [], 24
    for _ in range(data[1]):
        addr, size = struct.unpack_from('<II', data, off)
        segs.append((addr, size, off + 8))
        off += 8 + size
    return data, segs


def is_code(addr):
    return 0x40080000 <= addr < 0x40400000


def word(data, segs, addr):
    for a, s, o in segs:
        if a <= addr < a + s - 3:
            return struct.unpack_from('<I', data, o + addr - a)[0]
    return None


def call_target(pc, b):
    raw = b[0] | (b[1] << 8) | (b[2] << 16)
    off18 = raw >> 6
    if off18 & 0x20000:
        off18 -= 0x40000
    return (pc & ~3) + (off18 << 2) + 4


def l32r_literal(pc, b):
    imm16 = b[1] | (b[2] << 8)
    return ((pc + 3) & ~3) + ((imm16 - 0x10000) << 2)


def disassembler():
    try:
        import capstone
    except ImportError:
        sys.exit('needs capstone >= 6 (Xtensa); see the docstring')
    if not hasattr(capstone, 'CS_ARCH_XTENSA'):
        sys.exit('this capstone has no Xtensa; install capstone >= 6')
    return capstone.Cs(capstone.CS_ARCH_XTENSA, capstone.CS_MODE_LITTLE_ENDIAN)


def fdes(data, segs):
    """[(pc_begin, pc_range)] from every .eh_frame record in the data segments."""
    out = []
    for a, s, o in segs:
        if is_code(a):
            continue
        for i in range(0, s - 16, 4):
            ln, _, pc, rng = struct.unpack_from('<IIII', data, o + i)
            if 0x10 <= ln <= 0x40 and is_code(pc) and 0 < rng < 0x20000:
                out.append((pc, rng))
    return out


def functions(data, segs, md):
    """Yield (entry address, [instructions]) for each function, from its .eh_frame bounds."""
    for pc, rng in sorted(set(fdes(data, segs))):
        for a, s, o in segs:
            if a <= pc < a + s:
                yield pc, list(md.disasm(data[o + pc - a:o + pc - a + rng], pc))


ARGS = ('a10', 'a11', 'a12', 'a13', 'a14', 'a15')


def calls_with_constants(insns):
    """[(call address, target, {arg register: constant set by movi before it})]."""
    out, regs = [], {}
    for ins in insns:
        ops = [x.strip() for x in ins.op_str.split(',')]
        if ins.mnemonic in ('movi', 'movi.n') and len(ops) == 2 and ops[0] in ARGS:
            try:
                regs[ops[0]] = int(ops[1], 0)
            except ValueError:
                regs.pop(ops[0], None)
        elif ins.mnemonic in ('call4', 'call8', 'call12'):
            out.append((ins.address, call_target(ins.address, ins.bytes), dict(regs)))
            regs = {}
        elif ins.mnemonic.startswith('callx'):
            regs = {}
        elif ops and ops[0] in regs:
            regs.pop(ops[0], None)
    return out


def cmd_segments(data, segs, args):
    for i, (a, s, o) in enumerate(segs):
        print('seg %d  addr %#010x  size %#8x  file offset %#8x  %s'
              % (i, a, s, o, 'code' if is_code(a) else 'data'))


def cmd_writes(data, segs, args):
    md = disassembler()
    sites = []
    for fn, insns in functions(data, segs, md):
        for a, t, r in calls_with_constants(insns):
            sites.append((fn, a, t, r))
    by_target = {}
    for fn, a, t, r in sites:
        if r.get('a15') in (3, 4):
            by_target.setdefault(t, set()).add(r['a15'])
    writebuf = [t for t, v in by_target.items() if v == {3, 4}]
    if len(writebuf) != 1:
        sys.exit('writeBuf not found uniquely: %s' % [hex(t) for t in writebuf])
    writebuf = writebuf[0]
    wrappers = {fn for fn, a, t, r in sites if t == writebuf}
    print('writeBuf %#x; its callers (the servo library wrappers): %s'
          % (writebuf, ' '.join('%#x' % w for w in sorted(wrappers))))
    rows = sorted((r['a12'], a, fn, t, r) for fn, a, t, r in sites
                  if t in wrappers and fn not in wrappers and 'a12' in r)
    for reg, a, fn, t, r in rows:
        print('register %3d  call %#x in function %#x -> wrapper %#x  constants %s'
              % (reg, a, fn, t, r))


def cmd_refs(data, segs, args):
    target = int(args.addr, 16)
    lits = []
    for a, s, o in segs:
        blob = data[o:o + s]
        i = blob.find(struct.pack('<I', target))
        while i >= 0:
            lits.append(a + i)
            i = blob.find(struct.pack('<I', target), i + 1)
    for lit in lits:
        if is_code(lit):
            print('code literal at %#x holds %#x' % (lit, target))
        elif word(data, segs, lit - 8) == 0x18:
            print('data word at %#x holds %#x: its .eh_frame record, not a vtable' % (lit, target))
        else:
            print('data word at %#x holds %#x: a vtable or function pointer?' % (lit, target))
    want = set(lits)
    for a, s, o in segs:
        if not is_code(a):
            continue
        code = data[o:o + s]
        for p in range(len(code) - 2):
            b0, pc = code[p], a + p
            if b0 & 0x0F == 1 and l32r_literal(pc, code[p:p + 3]) in want:
                print('l32r a%d at %#x loads the literal at %#x' % (b0 >> 4, pc, l32r_literal(pc, code[p:p + 3])))
            if b0 & 0x0F == 5 and (b0 >> 4) & 3 and call_target(pc, code[p:p + 3]) == target:
                print('call%d at %#x' % (4 * ((b0 >> 4) & 3), pc))


def cmd_func(data, segs, args):
    addr = int(args.addr, 16)
    hits = [(pc, rng) for pc, rng in fdes(data, segs) if pc <= addr < pc + rng]
    for pc, rng in hits:
        print('function %#x, %#x bytes' % (pc, rng))
    if not hits:
        print('no .eh_frame record covers %#x' % addr)


def cmd_dis(data, segs, args):
    md = disassembler()
    start, end = int(args.start, 16), int(args.end, 16)
    for a, s, o in segs:
        if a <= start < a + s:
            break
    else:
        sys.exit('%#x is in no segment' % start)
    for ins in md.disasm(data[o + start - a:o + end - a], start):
        note = ''
        if ins.mnemonic == 'l32r':
            lit = l32r_literal(ins.address, ins.bytes)
            v = word(data, segs, lit)
            note = '  ; [%#x] = %s' % (lit, '?' if v is None else hex(v))
        elif ins.mnemonic in ('call4', 'call8', 'call12', 'j') or re.match(r'b', ins.mnemonic):
            m = re.search(r'\. ([+-])(0x[0-9a-f]+|\d+)', ins.op_str)
            if ins.mnemonic.startswith('call'):
                note = '  ; -> %#x' % call_target(ins.address, ins.bytes)
            elif m:
                note = '  ; -> %#x' % (ins.address + int(m.group(2), 0) * (1 if m.group(1) == '+' else -1))
        print('%08x: %-8s %s%s' % (ins.address, ins.mnemonic, ins.op_str, note))


def main():
    p = argparse.ArgumentParser(description=__doc__.split('\n')[1])
    sub = p.add_subparsers(dest='cmd', required=True)
    for name in ('segments', 'writes'):
        sub.add_parser(name).add_argument('firmware')
    for name in ('refs', 'func'):
        s = sub.add_parser(name)
        s.add_argument('firmware')
        s.add_argument('addr', help='hex address, e.g. 400e1100')
    s = sub.add_parser('dis')
    s.add_argument('firmware')
    s.add_argument('start')
    s.add_argument('end')
    args = p.parse_args()
    data, segs = load(args.firmware)
    globals()['cmd_' + args.cmd](data, segs, args)


if __name__ == '__main__':
    main()
