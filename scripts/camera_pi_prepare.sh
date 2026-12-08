#!/usr/bin/env bash
#
# Prepare a new camera computer for the station. Run ON THE NEW RASPBERRY PI 4,
# from the USB stick that `scripts/new_camera_pi_setup.py --stick` made on the
# station computer, somewhere with internet. The exhibit has none, and this
# needs it: Ubuntu's updates, ROS 2 and the workspace's other parts are
# downloaded. Then, at the exhibit, new_camera_pi_setup.py on the station
# computer finishes the job and checks the cameras.
#
#     bash /media/$USER/*/arm-setup/camera_pi_prepare.sh
#
# The teachers' manual has the step by step ("Camera Computer Replacement");
# the engineering notes are docs/camera-pi-runbook.md section 9. It does on
# the Pi what section 8 did by hand for the second camera Pi (2026-11-19):
#
#   1. checks: a Raspberry Pi 4, Ubuntu 24.04, the user `orbitalreach`, internet
#   2. sudo, kept alive while it runs
#   3. Ubuntu's own updates, with unattended-upgrade stopped first: on
#      2026-11-19 it was still running 47 minutes after it started, and an
#      apt-get that waited 15 minutes for the dpkg lock gave up (s8, step 3)
#   4. git and an SSH server (Ubuntu Desktop has none: s8, step 1)
#   5. the station's code, cloned from the stick's git bundle (s5, s8 step 6)
#   6. scripts/bootstrap.sh: ROS 2 and the build (s8, step 8)
#   7. the settings the station needs on it: the video group, the shutdown
#      rule (remote-power.md s14), ros.env and fastdds.xml (camera-pipeline.md
#      s9), the station's SSH key, a text-only start (s0), ~/.bashrc's lines
#   8. its fixed address, as a NetworkManager profile that takes over at its
#      next start (D-086)
#   9. the camera service, arm-cameras, enabled for its next start (s0)
#
# Every setting comes from the stick's files, which new_camera_pi_setup.py
# wrote from the station computer's own: nothing here repeats them.
#
# Safe to run again: each step checks first. Leave the window open until it
# says DONE. ESTIMATED at about an hour: on the second Pi bootstrap.sh alone
# took 24 minutes (s8, step 8), and the upgrade before it was not timed.
#
# STATUS (2026-12-07): rehearsed on the dev laptop against stand-ins for sudo,
# apt, systemd, NetworkManager and the Pi
# (src/arm_station/test/test_camera_pi_prepare.py). NOT YET RUN on a Pi.
set -u

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SETTINGS="$HERE/settings.env"
# Stand-ins for the tests; on a Pi these are never set.
MODEL_FILE="${ARM_PREPARE_MODEL_FILE:-/proc/device-tree/model}"
OS_RELEASE="${ARM_PREPARE_OS_RELEASE:-/etc/os-release}"
NET_HOST="${ARM_PREPARE_NET_HOST:-ports.ubuntu.com}"
NET_PORT="${ARM_PREPARE_NET_PORT:-80}"
NEED_KB=$(( ${ARM_PREPARE_NEED_GB:-10} * 1024 * 1024 ))
SSHD="${ARM_PREPARE_SSHD:-/usr/sbin/sshd}"
WS="$HOME/arm_ws"
BOOTSTRAP="${ARM_PREPARE_BOOTSTRAP:-$WS/scripts/bootstrap.sh}"
CONFIG="${XDG_CONFIG_HOME:-$HOME/.config}/arm_station"
TOTAL=9
FAILED=()
CHANGED=()

# Everything printed also goes to a record on the stick, for whoever is asked
# for help. sudo asks for the password on the terminal itself, never here.
LOG_DIR="$HERE/logs"
mkdir -p "$LOG_DIR" 2>/dev/null || LOG_DIR="$HOME"
LOG="$LOG_DIR/camera_pi_prepare_$(date +%Y-%m-%d_%H%M%S).log"
exec > >(tee -a "$LOG") 2>&1

if [ -t 1 ] || [ -t 0 ]; then
  GREEN=$'\033[32m'; RED=$'\033[31m'; BOLD=$'\033[1m'; PLAIN=$'\033[0m'
else
  GREEN=''; RED=''; BOLD=''; PLAIN=''
fi

say() { printf '%s\n' "$*"; }
step() { say ''; say "${BOLD}Step $1 of $TOTAL: $2${PLAIN}"; }
ok() { say "  ${GREEN}[ OK ]${PLAIN} $*"; }
changed() { CHANGED+=("$*"); say "  ${GREEN}[ OK ]${PLAIN} $* (done now)"; }
fail() { FAILED+=("$*"); say "  ${RED}[FAIL]${PLAIN} $*"; }

summary() {
  say ''
  say '================================================================'
  if [ "${#CHANGED[@]}" -gt 0 ]; then
    say 'Changed:'
    for line in "${CHANGED[@]}"; do say "  - $line"; done
  fi
  if [ "${#FAILED[@]}" -gt 0 ]; then
    say "NOT DONE: ${#FAILED[@]} problem(s) to fix:"
    for line in "${FAILED[@]}"; do say "  - $line"; done
    say 'Fix them, then run this again: what is already done is skipped.'
  else
    say 'DONE: this camera computer is prepared. Take it to the exhibit, and run'
    say 'the set-up program on the station computer, as the manual says.'
  fi
  say "A record of this run is in $LOG"
  say '================================================================'
}

# Stop here: a step the later ones cannot do without.
stop() {
  fail "$*"
  summary
  exit 1
}

# --- 1. checks ----------------------------------------------------------------

step 1 'check this computer'
[ "$(id -u)" != 0 ] || stop 'Run it as yourself, without sudo in front: paste the command exactly as the manual gives it.'
[ -f "$SETTINGS" ] && [ -f "$HERE/arm_ws.bundle" ] || \
  stop "The stick's folder is not complete ($HERE). Make the stick again on the station computer."
# shellcheck disable=SC1090
. "$SETTINGS"
for name in PI_USER PI_ADDRESS PI_PREFIX PROFILE_NAME NM_SETTINGS SERVICE SUDOERS_FILE \
            BRANCH STATION_COMMIT ORIGIN_URL; do
  [ -n "${!name:-}" ] || stop "The stick's settings have no $name. Make the stick again on the station computer."
done
say "  The stick was made on the station computer on ${MADE:-?}, with its code at ${STATION_COMMIT:0:7}."

model="$(tr -d '\0' < "$MODEL_FILE" 2>/dev/null)"
case "$model" in
  'Raspberry Pi 4'*) ok "This board: $model." ;;
  *) stop "This board is \"${model:-not a Raspberry Pi}\". The station needs a Raspberry Pi 4 Model B." ;;
esac
codename="$(. "$OS_RELEASE" 2>/dev/null; echo "${VERSION_CODENAME:-}")"
pretty="$(. "$OS_RELEASE" 2>/dev/null; echo "${PRETTY_NAME:-unknown}")"
[ "$codename" = noble ] || stop "This card has $pretty. The station needs Ubuntu 24.04: write the card again, as the manual says."
ok "Its system: $pretty."
[ "$(id -un)" = "$PI_USER" ] || stop "This card's user is \"$(id -un)\". The station logs in as \"$PI_USER\": write the card again, and type $PI_USER as the username."
ok "Its user: $PI_USER."
avail_kb="$(df --output=avail -k "$HOME" 2>/dev/null | tail -n 1 | tr -d ' ')"
[ "${avail_kb:-0}" -ge "$NEED_KB" ] || stop "The card has $(( ${avail_kb:-0} / 1024 / 1024 )) GB free, and this needs $(( NEED_KB / 1024 / 1024 )) GB. Use a card of 32 GB or more."
ok "Space on the card: $(( avail_kb / 1024 / 1024 )) GB free."
if timeout 15 bash -c "exec 3<>/dev/tcp/$NET_HOST/$NET_PORT" 2>/dev/null; then
  ok 'It reaches the internet.'
else
  why="It does not reach the internet ($NET_HOST). Connect it: the Wi-Fi menu at the top right of the screen, or a network cable to a router with internet."
  # An earlier run's address profile takes the cable from the next start on,
  # with no gateway: after a restart, only the Wi-Fi reaches the internet here.
  if [ -n "$(nmcli -g ipv4.addresses connection show "$PROFILE_NAME" 2>/dev/null)" ]; then
    why="$why An earlier run set its network cable for the exhibit, which has no internet: from its next start the cable has none here either, so use the Wi-Fi."
  fi
  stop "$why"
fi

# --- 2. sudo --------------------------------------------------------------------

step 2 'permission to change it'
say "  Type this camera computer's password, then press Enter. Nothing shows as you type."
sudo -v || stop 'sudo refused the password.'
# Kept alive, so a step past sudo's 15 minutes does not stop to ask again.
# Its output goes nowhere: its sleep would hold the record's pipe open after
# this script has ended.
( while kill -0 $$ 2>/dev/null; do sudo -n true; sleep 50; done ) >/dev/null 2>&1 &
KEEPER=$!
trap 'kill "$KEEPER" 2>/dev/null' EXIT
ok 'sudo: allowed.'

# --- 3. Ubuntu's updates ----------------------------------------------------------

step 3 "Ubuntu's own updates (the longest step)"
# Stopped, not disabled: they are back after the next start (runbook s8).
# Stopping apt-daily-upgrade.service sends unattended-upgrade the SIGTERM
# that s8 found it obeys after its current step.
sudo systemctl stop apt-daily.timer apt-daily-upgrade.timer 2>/dev/null
sudo systemctl stop unattended-upgrades.service apt-daily.service apt-daily-upgrade.service 2>/dev/null
APT=(sudo env DEBIAN_FRONTEND=noninteractive apt-get -o DPkg::Lock::Timeout=1800
     -o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold)
sudo dpkg --configure -a || true
if "${APT[@]}" update && "${APT[@]}" -y full-upgrade; then
  ok "Ubuntu's updates are in."
else
  stop "Ubuntu's updates failed (above). Check the internet, then run this again."
fi

# --- 4. git and SSH --------------------------------------------------------------

step 4 'git, and an SSH server for the station'
if command -v git >/dev/null 2>&1 && [ -x "$SSHD" ]; then
  ok 'git and the SSH server are installed.'
elif "${APT[@]}" install -y git openssh-server; then
  changed 'Installed git and the SSH server'
else
  stop 'Could not install git and the SSH server (above).'
fi
if systemctl is-enabled --quiet ssh 2>/dev/null; then
  ok 'The SSH server starts by itself.'
elif sudo systemctl enable --now ssh; then
  changed 'The SSH server now starts by itself'
else
  fail 'Could not start the SSH server.'
fi

# --- 5. the code -----------------------------------------------------------------

step 5 "the station's code"
if [ ! -d "$WS/.git" ]; then
  if git clone -q --no-checkout "$HERE/arm_ws.bundle" "$WS" \
      && git -C "$WS" checkout -q -B "$BRANCH" "$STATION_COMMIT" \
      && git -C "$WS" remote set-url origin "$ORIGIN_URL"; then
    changed "Copied the station's code to $WS (${STATION_COMMIT:0:7})"
  else
    stop "Could not copy the station's code from the stick (above)."
  fi
elif [ "$(git -C "$WS" rev-parse HEAD 2>/dev/null)" = "$STATION_COMMIT" ]; then
  ok "The station's code is here, the stick's version (${STATION_COMMIT:0:7})."
elif git -C "$WS" fetch -q "$HERE/arm_ws.bundle" "$BRANCH" \
    && git -C "$WS" merge -q --ff-only "$STATION_COMMIT"; then
  changed "Brought the station's code up to the stick's (${STATION_COMMIT:0:7})"
else
  stop "$WS has changes of its own that the stick's code does not follow on from. Tell the team, and send the record file."
fi

# --- 6. ROS and the build ---------------------------------------------------------

step 6 'ROS 2, and building the code (24 minutes on the last camera computer)'
if "$BOOTSTRAP"; then
  ok 'ROS 2 is installed and the code is built.'
else
  stop 'Installing ROS 2 or building the code failed (above). Check the internet, then run this again.'
fi

# --- 7. the settings the station needs --------------------------------------------

step 7 'the settings the station needs'
if id -nG | tr ' ' '\n' | grep -qx video; then
  ok 'Its user can open the cameras (video).'
elif sudo usermod -aG video "$PI_USER"; then
  changed 'Its user can now open the cameras (video)'
else
  fail 'Could not add its user to the video group.'
fi
# Compared as a file: with sudo's password still remembered, `sudo -n -l`
# would say yes without the rule.
if sudo cmp -s "$HERE/arm-camera-power" "$SUDOERS_FILE"; then
  ok 'The station can shut it down.'
elif sudo visudo -cf "$HERE/arm-camera-power" >/dev/null \
    && sudo install -m 0440 -o root -g root "$HERE/arm-camera-power" "$SUDOERS_FILE"; then
  changed "The station can now shut it down ($SUDOERS_FILE)"
else
  fail 'Could not let the station shut it down.'
fi
mkdir -p "$CONFIG"
for name in ros.env fastdds.xml; do
  if cmp -s "$HERE/$name" "$CONFIG/$name"; then
    ok "Its $name is the station's."
  else
    [ -f "$CONFIG/$name" ] && cp -p "$CONFIG/$name" "$CONFIG/$name.before-prepare"
    if cp "$HERE/$name" "$CONFIG/$name.tmp" && mv "$CONFIG/$name.tmp" "$CONFIG/$name"; then
      changed "Wrote its $name"
    else
      fail "Could not write $CONFIG/$name."
    fi
  fi
done
key="$(head -n 1 "$HERE/station_key.pub")"
keys="$HOME/.ssh/authorized_keys"
if [ -f "$keys" ] && grep -qxF -- "$key" "$keys"; then
  ok "The station computer's key is on it."
else
  ( umask 077; mkdir -p "$HOME/.ssh"; touch "$keys" )
  if [ -s "$keys" ] && [ -n "$(tail -c 1 "$keys")" ]; then echo >> "$keys"; fi
  printf '%s\n' "$key" >> "$keys"
  chmod 700 "$HOME/.ssh"; chmod 600 "$keys"
  changed "The station computer's key is now on it"
fi
MARK='# Robot arm exhibit: ROS in every terminal (scripts/camera_pi_prepare.sh)'
if grep -qxF -- "$MARK" "$HOME/.bashrc" 2>/dev/null; then
  ok 'Its terminals start with ROS.'
else
  {
    echo ''
    echo "$MARK"
    echo '[ -f /opt/ros/jazzy/setup.bash ] && . /opt/ros/jazzy/setup.bash'
    echo '[ -f ~/arm_ws/install/setup.bash ] && . ~/arm_ws/install/setup.bash'
    echo '[ -f ~/arm_ws/scripts/station_env.sh ] && . ~/arm_ws/scripts/station_env.sh'
  } >> "$HOME/.bashrc"
  changed 'Its terminals now start with ROS (~/.bashrc)'
fi
if [ "$(systemctl get-default 2>/dev/null)" = multi-user.target ]; then
  ok 'It starts without a desktop.'
elif sudo systemctl set-default multi-user.target >/dev/null; then
  changed 'It now starts without a desktop, from its next start'
else
  fail 'Could not make it start without a desktop.'
fi

# --- 8. its fixed address -----------------------------------------------------------

step 8 "its fixed address on the exhibit's network"
dev="$(nmcli -t -f DEVICE,TYPE device status 2>/dev/null | sed -n 's/^\([^:]*\):ethernet$/\1/p' | head -n 1)"
dev="${dev:-eth0}"
have="$(nmcli -g ipv4.addresses connection show "$PROFILE_NAME" 2>/dev/null)"
want="$PI_ADDRESS/$PI_PREFIX"
# Not brought up now: the cable in it may be this place's internet. It takes
# over at the next start, at the exhibit.
if [ "$have" = "$want" ]; then
  ok "It takes $PI_ADDRESS on its network cable (profile \"$PROFILE_NAME\")."
elif [ -n "$have" ]; then
  # shellcheck disable=SC2086
  if sudo nmcli connection modify "$PROFILE_NAME" connection.interface-name "$dev" $NM_SETTINGS; then
    changed "It takes $PI_ADDRESS on its network cable from its next start"
  else
    fail "Could not set its address $PI_ADDRESS."
  fi
else
  # shellcheck disable=SC2086
  if sudo nmcli connection add type ethernet ifname "$dev" con-name "$PROFILE_NAME" $NM_SETTINGS >/dev/null; then
    changed "It takes $PI_ADDRESS on its network cable from its next start"
  else
    fail "Could not set its address $PI_ADDRESS."
  fi
fi

# --- 9. the camera service ------------------------------------------------------------

step 9 'the camera service'
if [ "$(systemctl is-enabled "$SERVICE" 2>/dev/null)" = enabled ]; then
  ok 'The camera service starts by itself.'
else
  unit="$(mktemp)"
  # Enabled, not started: it would wait for the exhibit's address here.
  if "$WS/scripts/run_cameras.sh" --print-service > "$unit" && grep -q '^ExecStart=' "$unit" \
      && sudo install -m 0644 "$unit" "/etc/systemd/system/$SERVICE.service" \
      && sudo systemctl daemon-reload && sudo systemctl enable "$SERVICE.service"; then
    changed 'The camera service starts by itself, from its next start'
  else
    fail 'Could not install the camera service.'
  fi
  rm -f "$unit"
fi

summary
if [ "${#FAILED[@]}" -gt 0 ]; then
  exit 1
fi
say ''
read -r -p 'Switch this camera computer off now? [Y/n] ' answer
case "${answer,,}" in
  ''|y|yes)
    say 'Switching off. Wait until its green light has stopped flashing, then unplug it.'
    sync
    sudo shutdown -h now
    ;;
  *) say 'Left on. Switch it off before you unplug it: sudo shutdown -h now' ;;
esac
exit 0
