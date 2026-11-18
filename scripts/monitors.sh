#!/bin/bash
# The station's monitors on or off by DDC/CI (D-071): panel_keeper runs it
# for the control panel's switch 2 (scripts/run_panel_keeper.sh passes it).
#
#   scripts/monitors.sh on|off
#
# Every monitor ddcutil finds, one at a time. VCP D6 is the power mode: 01
# on, 04 off. 04 ("DPM off") darkens the monitor and leaves it listening on
# DDC, so `on` brings it back, and so does the monitor's own power button.
# 05, a hard power-off, may leave a monitor deaf to `on` until its button is
# pressed: not used. Needs the ddcutil package, the i2c-dev module, and this
# user in the i2c group. Nothing of it tried on the OptiPlex's monitors yet:
# `ddcutil detect`, then `ddcutil getvcp D6`, then this, by hand, first.

case "${1:-}" in
  on) code=01 ;;
  off) code=04 ;;
  *) echo "usage: $0 on|off" >&2; exit 2 ;;
esac

displays=$(ddcutil detect --brief 2>/dev/null | sed -n 's/^Display \([0-9][0-9]*\).*/\1/p')
if [ -z "$displays" ]; then
  echo "monitors.sh: ddcutil found no monitor to switch (ddcutil installed? i2c-dev loaded? this user in group i2c?)" >&2
  exit 1
fi
rc=0
for display in $displays; do
  if ! ddcutil --display "$display" setvcp D6 "$code"; then
    echo "monitors.sh: display $display did not take D6 $code" >&2
    rc=1
  fi
done
exit $rc
