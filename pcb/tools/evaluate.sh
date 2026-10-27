#!/bin/bash
# evaluate.sh PLACED.kicad_pcb ROUTES.ses OUT_TAG
# Import a routes file, finish (labels, pours), and DRC it beside the
# install project file. Prints the vias, the violations and every
# unconnected pair; the finished board is routed<TAG>.kicad_pcb and the
# report check<TAG>/drc.json.
set -e
cd "$(dirname "$0")"
M=$(readlink ../kmnt)
PLACED=$1; SES=$2; TAG=$3
timeout -k 10 900 $M/bin/python3.11 finish_board.py "$PLACED" "$SES" "routed$TAG.kicad_pcb" 2>&1 | grep -vE "memory leak|Debug:" | grep -E 'IMPORTED|LABELS|SAVED'
rm -rf "check$TAG" && mkdir "check$TAG"
cp "routed$TAG.kicad_pcb" "check$TAG/pcb.kicad_pcb"
cp install.kicad_pro "check$TAG/pcb.kicad_pro"
cp pcb.kicad_sch "check$TAG/"
(cd "check$TAG" && $M/bin/kicad-cli pcb drc --severity-all --schematic-parity --format json -o drc.json pcb.kicad_pcb >/dev/null 2>&1 || true)
python3 -I - "check$TAG/drc.json" <<'PYEOF'
import json, collections, sys
d = json.load(open(sys.argv[1]))
print('violations:', collections.Counter((v['type'], v['severity']) for v in d['violations']).most_common())
print('UNCONNECTED:', len(d['unconnected_items']), ' parity:', len(d['schematic_parity']))
for u in d['unconnected_items']:
    print('  ', ' || '.join(i['description'][:70] for i in u['items']))
for v in d['violations']:
    if v['type'] != 'isolated_copper':
        print('  ', v['type'], '|', ' || '.join(i['description'][:60] for i in v['items']))
PYEOF
