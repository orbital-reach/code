#!/bin/bash
# rebuild.sh BASE: run the fix, export, ERC, verify, and make the view copy
set -e
D=/tmp/claude-1000/-home-orbitalreach-arm-ws/0bf533ed-0e2b-49e5-9e71-08518ba88db8/scratchpad
M=/tmp/.mount_kicadremp17350511091871881925
cd $D
python3 -I fix_schematic.py "$1" out/pcb.kicad_sch
(cd out && $M/bin/kicad-cli sch export netlist --format kicadsexpr -o new.net pcb.kicad_sch 2>&1 | tail -2; $M/bin/kicad-cli sch erc --severity-all -o erc.rpt pcb.kicad_sch 2>&1 | tail -2)
sed 's/(on_board no)/(on_board yes)/' out/pcb.kicad_sch > outtest/pcb.kicad_sch
(cd outtest && $M/bin/kicad-cli sch export netlist --format kicadsexpr -o test.net pcb.kicad_sch 2>&1 | tail -2)
python3 -I verify.py pcbcopy/pcb2.net outtest/test.net
python3 -I - <<'PYEOF'
import sys, re
sys.path.insert(0, '/tmp/claude-1000/-home-orbitalreach-arm-ws/0bf533ed-0e2b-49e5-9e71-08518ba88db8/scratchpad')
from kisch import fmt
from netparse import load
c, n = load('out/new.net')
print('on board:', len(c), 'without footprint:', sorted(r for r, v in c.items() if not v['footprint']))
t = open('out/pcb.kicad_sch').read()
ls = t.index('\n\t(lib_symbols'); le = t.index('\n\t)', ls + 1) + 3
head, lib, body = t[:ls], t[ls:le], t[le:]
body = re.sub(r'\(at ([-\d.]+) ([-\d.]+)', lambda m: f'(at {fmt(float(m.group(1)) + 70)} {fmt(float(m.group(2)))}', body)
body = re.sub(r'\(xy ([-\d.]+) ([-\d.]+)\)', lambda m: f'(xy {fmt(float(m.group(1)) + 70)} {fmt(float(m.group(2)))})', body)
open('view/pcb.kicad_sch', 'w').write(head.replace('(paper "A4")', '(paper "User" 480 620)') + lib + body)
PYEOF
(cd view && $M/bin/kicad-cli sch export pdf --no-background-color -o view.pdf pcb.kicad_sch 2>&1 | tail -1)
