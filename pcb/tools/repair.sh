#!/bin/bash
# repair.sh PLACED.kicad_pcb ROUTES.ses TAG
# Keep a run's routes and give Freerouting 1.9.0 only what they left
# unconnected: import the routes into a copy of the placed board, export
# that (wires included) bottom-only, and route it. Writes repair<TAG>.ses.
set -e
cd "$(dirname "$0")"
M=$(readlink ../kmnt)
PLACED=$1; SES=$2; TAG=$3
cp "$PLACED" "repair$TAG.kicad_pcb"
cp "${PLACED%.kicad_pcb}.kicad_pro" "repair$TAG.kicad_pro"     # the board's own rules
timeout -k 10 300 $M/bin/python3.11 - "repair$TAG.kicad_pcb" "$SES" "repair$TAG.dsn" 2>&1 <<'PYEOF' | grep -vE "memory leak|Debug:"
import sys, pcbnew
b = pcbnew.LoadBoard(sys.argv[1])
assert len(b.GetTracks()) == 0
assert pcbnew.ImportSpecctraSES(b, sys.argv[2])
assert pcbnew.ExportSpecctraDSN(b, sys.argv[3])
print('kept', len(b.GetTracks()), 'tracks and vias')
PYEOF
python3 -I dsn_bottom_only.py "repair$TAG.dsn" "repair${TAG}_bottom.dsn" drills.json | tail -1
grep -m1 -q '(via "Via\[0-1\]_2000:1000_um"' "repair${TAG}_bottom.dsn"
grep -q '(class Power' "repair${TAG}_bottom.dsn"
echo "RULES OK"
rm -f "repair$TAG.ses"
env -i HOME="$HOME" USER="$USER" PATH=/usr/local/bin:/usr/bin:/bin XDG_RUNTIME_DIR=/run/user/1000 \
  WAYLAND_DISPLAY=wayland-0 XDG_SESSION_TYPE=wayland DISPLAY=:0 \
  XAUTHORITY="$(systemctl --user show-environment | sed -n 's/^XAUTHORITY=//p')" \
  timeout -k 30 540 java -jar ../dl/freerouting-1.9.0/freerouting-1.9.0.jar \
  -de "repair${TAG}_bottom.dsn" -do "repair$TAG.ses" -mp 100 -mt 0 -da -dct 0 > "repair$TAG.log" 2>&1 || true
grep -E 'completed in|Saving' "repair$TAG.log" | cut -c1-120
ls -la "repair$TAG.ses"
