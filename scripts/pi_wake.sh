#!/usr/bin/env bash
#
# Wake the camera Pi from a clean halt, by asking the remote-power ESP32 to
# pulse its relay across the Pi's header pins 5 (GPIO3) and 6 (GND).
#
#     scripts/pi_wake.sh            # press, then report whether the Pi answers
#
# Halt the Pi first with `sudo shutdown -h now`. A pulse on a running Pi does
# nothing, so running this twice is harmless. It cannot recover a *hung* Pi:
# that needs the J2 reset line, which is not built yet. docs/remote-power.md
# has the whole plan; firmware/remote_power/remote-power.yaml is the firmware.
#
# The web password lives in firmware/remote_power/secrets.yaml, which git
# ignores. Override the addresses with REMOTE_POWER_HOST / CAMERA_PI_HOST.

set -euo pipefail

here=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
secrets="$here/firmware/remote_power/secrets.yaml"
esp=${REMOTE_POWER_HOST:-remote-power.local}
pi=${CAMERA_PI_HOST:-192.168.0.246}

if [[ ! -r $secrets ]]; then
    echo "pi_wake: no $secrets - see docs/remote-power.md section 11" >&2
    exit 1
fi
pw=$(sed -n 's/^web_password: *"\(.*\)"$/\1/p' "$secrets")
if [[ -z $pw ]]; then
    echo "pi_wake: no web_password in $secrets" >&2
    exit 1
fi

if ping -c1 -W1 "$pi" >/dev/null 2>&1; then
    echo "pi_wake: $pi already answers ping; pressing anyway (harmless on a running Pi)"
fi

# -d '' matters: without a body curl sends no Content-Length, and the ESP32
# answers 411 Length Required before it even checks the password.
code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 \
    --digest -u "admin:$pw" -d '' "http://$esp/button/Wake%20Pi/press") || code=000

case $code in
    200) echo "pi_wake: relay pulsed via $esp" ;;
    401) echo "pi_wake: $esp rejected the password in $secrets" >&2; exit 1 ;;
    000) echo "pi_wake: could not reach $esp - is it powered and on arm-wireless?" >&2; exit 1 ;;
    *)   echo "pi_wake: $esp answered HTTP $code" >&2; exit 1 ;;
esac

echo "pi_wake: a halted Pi takes about a minute to boot; then try: ping $pi"
