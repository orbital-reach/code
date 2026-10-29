#!/usr/bin/env bash
#
# Show Elephant's own gamepad scheme on the myCobot: their F310 jog script,
# run on the arm's Jetson with the gamepad plugged into the ARM, not the
# OptiPlex (docs/vendor-gamepad-test.md section 9).
#
#     scripts/vendor_gamepad_demo.sh               # jog speed 50, the vendor's
#     scripts/vendor_gamepad_demo.sh --speed 20    # any whole number 1-50
#     scripts/vendor_gamepad_demo.sh --check       # the checks only; nothing runs
#
# Ctrl-C here stops it: the script sends stop() as it exits. If the SSH link
# drops instead, the script dies without that stop, and a jog already running
# may keep going: the power switch is the stop then.
#
# THIS MOVES THE ARM, and nothing in the vendor script knows our enclosure:
# the firmware's own limits are all there is. LB and RB swing the arm at
# speed 50 straight to a fixed pose (RB [0,0,-90,0,0,0], LB all zeros) from
# wherever it is; press them only with the path clear. The triggers are
# switched off in our copy (a full squeeze would make the arm go limp).
#
# Needs: the ARMTEST stick in the arm (pygame lives on it, so nothing is
# installed on the arm), the F310 in the arm with its switch on X, and the
# arm's serial port free - the station closed or on the screen arm (SWITCH
# TO SIMULATION), and no relay. Each run copies scripts/
# mycobot_vendor_handle_f310.py onto the stick first, so the stick always
# runs this checkout's copy.
#
# Override with MYCOBOT_HOST.

set -euo pipefail

arm=${MYCOBOT_HOST:-192.168.50.2}
stick=/media/er/ARMTEST
here=$(cd "$(dirname "$0")" && pwd)
script="$here/mycobot_vendor_handle_f310.py"
speed=50
check_only=0

while [ $# -gt 0 ]; do
    case "$1" in
        --speed) speed=${2:-}; shift 2 || { echo "--speed needs a number" >&2; exit 2; } ;;
        --check) check_only=1; shift ;;
        -h|--help) sed -n '2,29p' "$0"; exit 0 ;;
        *) echo "unknown argument: $1 (try --help)" >&2; exit 2 ;;
    esac
done
# The script checks this too; checking here as well stops before the copy.
if ! [[ "$speed" =~ ^[0-9]+$ ]] || [ "$speed" -lt 1 ] || [ "$speed" -gt 50 ]; then
    echo "--speed must be a whole number 1-50, got '$speed'" >&2
    exit 2
fi

ssh_arm() { ssh -o BatchMode=yes -o ConnectTimeout=8 "er@$arm" "$@"; }

# Read-only, on the arm. Each failure says what to do about it.
echo "checking the arm at $arm ..."
problems=$(ssh_arm "
    mountpoint -q $stick || echo 'the ARMTEST stick is not mounted on the arm: plug it into the arm'
    [ -d $stick/pylib/pygame ] || echo 'no pygame on the stick ($stick/pylib): see docs/vendor-gamepad-test.md section 3'
    [ -e /dev/input/js0 ] || echo 'no gamepad on the arm (/dev/input/js0): plug the F310 into the arm, switch on X'
    held=\$(fuser /dev/ttyTHS1 2>/dev/null) && echo \"the arm's serial port is in use (pid\$held): close the station or press SWITCH TO SIMULATION\"
    true
") || { echo "cannot reach the arm at $arm over SSH" >&2; exit 1; }
if [ -n "$problems" ]; then
    echo "$problems" >&2
    exit 1
fi
echo "ok: stick, pygame and gamepad are there, and the serial port is free"
[ "$check_only" = 1 ] && exit 0

# Onto the stick, never the arm's own card: the mountpoint check above is
# what keeps this from writing into an empty /media/er/ARMTEST folder.
scp -q -o BatchMode=yes "$script" "er@$arm:$stick/"

echo "starting Elephant's gamepad script at jog speed $speed - Ctrl-C to stop"
# -t so Ctrl-C reaches the script as SIGINT and its stop() runs.
exec ssh -t -o ConnectTimeout=8 "er@$arm" \
    "cd /tmp && SDL_VIDEODRIVER=dummy PYTHONPATH=$stick/pylib python3 -B $stick/$(basename "$script") --speed $speed"
