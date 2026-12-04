#!/usr/bin/env bash
# Run scripts/panel_display_check.py on the control panel's Pi, in this
# terminal, and keep a log here. It asks what each display shows, so it
# needs `ssh -t`; the script goes on the command line (base64), which leaves
# stdin to the person typing. Nothing is written on the Pi.
#
#   scripts/panel_display_check.sh [checker args, e.g. --hold-us 100]
#
# PANEL_PI names the Pi (default pi@192.168.0.73, panel.toml's host).
here=$(cd "$(dirname "$0")" && pwd)
target=${PANEL_PI:-pi@192.168.0.73}
log=/tmp/panel_display_check-$(date +%Y%m%d-%H%M%S).log
code=$(base64 -w0 "$here/panel_display_check.py")
echo "log: $log"
ssh -t "$target" "python3 -u -c 'import base64,sys; exec(base64.b64decode(sys.argv.pop(1)))' $code $*" | tee "$log"
echo "log: $log"
