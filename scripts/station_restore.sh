#!/usr/bin/env bash
#
# Restore the station computer from its kit onto a new disk. Run ON THE NEW
# STATION COMPUTER, somewhere with internet, from the kit's own folder, which
# the teachers' manual's paste unlocks into ~/Downloads (D-087):
#
#     cd ~/Downloads && gpg --decrypt "$(ls -t station-kit-*.gpg | head -n 1)" | tar -xz && bash station-kit/station_restore.sh
#
# The kit is made on the working station computer by
# `scripts/new_station_setup.py --kit`. This installs what needs the internet
# and puts the station's own files back; at the exhibit,
# new_station_setup.py on this computer then does the rest (its network
# ports, the control panel's wake-up call, its icons and automatic login)
# and checks everything.
#
#   1. checks: a PC (x86_64), Ubuntu 24.04, the user `orbitalreach`, room, internet
#   2. sudo, kept alive while it runs
#   3. Ubuntu's own updates, with unattended-upgrade stopped first
#      (camera-pi-runbook.md s8, step 3)
#   4. git, Python's venv (the voices and the manual need it), and chip-tool,
#      which switches the smart plugs (remote-power.md s15)
#   5. the station's code, cloned from the kit's git bundle
#   6. the station's own files: settings, missions, music, the plugs'
#      pairing, the SSH keys, the screens' layout
#   7. scripts/bootstrap.sh: ROS 2 and the build
#   8. the voices, the manual's offline copy, and ROS in every terminal
#   9. the board tools, for flashing a new lights or flashlight board at the
#      exhibit (install_board_tools.sh), and the serial ports' dialout group
#
# Safe to run again: each step checks first, and files the kit would change
# are kept beside it as <name>.before-restore. Once it says DONE it deletes
# the unlocked copy of the kit (the folder it runs from), which holds the
# keys in the clear; the locked .gpg file stays.
#
# STATUS (2026-12-08): rehearsed on the dev laptop against stand-ins for sudo,
# apt, snap and the internet (src/arm_station/test/test_station_restore.py).
# NOT YET RUN on a new station computer.
set -u

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SETTINGS="$HERE/settings.env"
# Stand-ins for the tests; on the station computer these are never set.
ARCH="${ARM_RESTORE_ARCH:-$(uname -m)}"
OS_RELEASE="${ARM_RESTORE_OS_RELEASE:-/etc/os-release}"
NET_HOST="${ARM_RESTORE_NET_HOST:-archive.ubuntu.com}"
NET_PORT="${ARM_RESTORE_NET_PORT:-80}"
NEED_KB=$(( ${ARM_RESTORE_NEED_GB:-40} * 1024 * 1024 ))
CHIP_TOOL="${ARM_RESTORE_CHIP_TOOL:-/snap/bin/chip-tool}"
MANUAL_URL="${ARM_RESTORE_MANUAL_URL:-https://github.com/orbital-reach/manual.git}"
WS="$HOME/arm_ws"
MANUAL="$HOME/arm_manual"
BOOTSTRAP="${ARM_RESTORE_BOOTSTRAP:-$WS/scripts/bootstrap.sh}"
VOICE="${ARM_RESTORE_VOICE:-$WS/scripts/install_voice.sh}"
BOARD_TOOLS="${ARM_RESTORE_BOARD_TOOLS:-$WS/scripts/install_board_tools.sh}"
TOTAL=9
FAILED=()
CHANGED=()

# Everything printed also goes to a record, for whoever is asked for help.
# Not in the kit's folder: that is deleted at the end.
LOG_DIR="$HOME/.local/share/arm_station/station_restore"
mkdir -p "$LOG_DIR" 2>/dev/null || LOG_DIR="$HOME"
LOG="$LOG_DIR/station_restore_$(date +%Y-%m-%d_%H%M%S).log"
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
    say 'Fix them, then paste the same command again: what is already done is skipped.'
  else
    say 'DONE: this station computer is restored. Take it to the exhibit, and run'
    say 'its set-up program there, as the manual says.'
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
[ -f "$SETTINGS" ] && [ -f "$HERE/arm_ws.bundle" ] && [ -d "$HERE/home" ] || \
  stop "The kit's folder is not complete ($HERE). Download the kit again."
# shellcheck disable=SC1090
. "$SETTINGS"
for name in KIT_USER BRANCH STATION_COMMIT ORIGIN_URL; do
  [ -n "${!name:-}" ] || stop "The kit's settings have no $name. Download the kit again, or make a new one."
done
say "  The kit was made on ${MADE:-?}, with the station's code at ${STATION_COMMIT:0:7}."
[ "$ARCH" = x86_64 ] || stop "This computer is $ARCH, not a PC (x86_64). The station needs a PC like the Dell OptiPlex it replaces."
ok 'This computer: a PC (x86_64).'
codename="$(. "$OS_RELEASE" 2>/dev/null; echo "${VERSION_CODENAME:-}")"
pretty="$(. "$OS_RELEASE" 2>/dev/null; echo "${PRETTY_NAME:-unknown}")"
[ "$codename" = noble ] || stop "This computer has $pretty. The station needs Ubuntu 24.04: install it again, as the manual says."
ok "Its system: $pretty."
[ "$(id -un)" = "$KIT_USER" ] || stop "This computer's user is \"$(id -un)\", and the kit's is \"$KIT_USER\": install Ubuntu again, and type $KIT_USER as the username."
ok "Its user: $KIT_USER."
avail_kb="$(df --output=avail -k "$HOME" 2>/dev/null | tail -n 1 | tr -d ' ')"
[ "${avail_kb:-0}" -ge "$NEED_KB" ] || stop "The disk has $(( ${avail_kb:-0} / 1024 / 1024 )) GB free, and this needs $(( NEED_KB / 1024 / 1024 )) GB. Use a disk of 120 GB or more."
ok "Space on the disk: $(( avail_kb / 1024 / 1024 )) GB free."
if timeout 15 bash -c "exec 3<>/dev/tcp/$NET_HOST/$NET_PORT" 2>/dev/null; then
  ok 'It reaches the internet.'
else
  stop "It does not reach the internet ($NET_HOST). Connect it: the Wi-Fi menu at the top right of the screen, or a network cable to a router with internet."
fi

# --- 2. sudo --------------------------------------------------------------------

step 2 'permission to change it'
say "  Type this computer's password, then press Enter. Nothing shows as you type."
sudo -v || stop 'sudo refused the password.'
# Kept alive, so a step past sudo's 15 minutes does not stop to ask again.
# Its output goes nowhere: its sleep would hold the record's pipe open after
# this script has ended.
( while kill -0 $$ 2>/dev/null; do sudo -n true; sleep 50; done ) >/dev/null 2>&1 &
KEEPER=$!
trap 'kill "$KEEPER" 2>/dev/null' EXIT
ok 'sudo: allowed.'

# --- 3. Ubuntu's updates ----------------------------------------------------------

step 3 "Ubuntu's own updates"
# Stopped, not disabled: they are back after the next start
# (camera-pi-runbook.md s8, step 3).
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

# --- 4. git, venv and chip-tool -----------------------------------------------------

step 4 'git, Python venv, and the smart plugs program (chip-tool)'
if command -v git >/dev/null 2>&1 && python3 -c 'import ensurepip' 2>/dev/null; then
  ok 'git and Python venv are installed.'
elif "${APT[@]}" install -y git python3-venv; then
  changed 'Installed git and Python venv'
else
  stop 'Could not install git and Python venv (above).'
fi
if [ -x "$CHIP_TOOL" ]; then
  ok 'chip-tool is installed.'
elif sudo snap install chip-tool; then
  changed 'Installed chip-tool'
else
  fail 'Could not install chip-tool: the station cannot switch its smart plugs without it.'
fi

# --- 5. the code -----------------------------------------------------------------

step 5 "the station's code"
if [ ! -d "$WS/.git" ]; then
  if git clone -q --no-checkout "$HERE/arm_ws.bundle" "$WS" \
      && git -C "$WS" checkout -q -B "$BRANCH" "$STATION_COMMIT" \
      && git -C "$WS" remote set-url origin "$ORIGIN_URL"; then
    changed "Copied the station's code to $WS (${STATION_COMMIT:0:7})"
  else
    stop "Could not copy the station's code from the kit (above)."
  fi
elif [ "$(git -C "$WS" rev-parse HEAD 2>/dev/null)" = "$STATION_COMMIT" ]; then
  ok "The station's code is here, the kit's version (${STATION_COMMIT:0:7})."
elif git -C "$WS" fetch -q "$HERE/arm_ws.bundle" "$BRANCH" \
    && git -C "$WS" merge -q --ff-only "$STATION_COMMIT"; then
  changed "Brought the station's code up to the kit's (${STATION_COMMIT:0:7})"
else
  stop "$WS has changes of its own that the kit's code does not follow on from. Tell the team, and send the record file."
fi

# --- 6. the station's own files ---------------------------------------------------

step 6 "the station's own files: settings, missions, the plugs' pairing, keys"
# rsync skips files already the same, so a second run changes nothing; one it
# would change is kept beside it as <name>.before-restore.
count="$(cd "$HERE/home" && find . -type f | wc -l | tr -d ' ')"
# rsync -a gives the home folder itself the mode of the kit's home folder
# (755 as unpacked), which would open Ubuntu's 750 home to everyone.
chmod --reference="$HOME" "$HERE/home"
differ="$(rsync -a --dry-run --itemize-changes "$HERE/home/" "$HOME/" | grep -c '^>f')"
if [ "$differ" = 0 ]; then
  ok "The station's own files are here, as in the kit ($count files)."
elif rsync -a --backup --suffix=.before-restore "$HERE/home/" "$HOME/"; then
  # Each file's and folder's mode is the kit's (tar and rsync -a keep them):
  # .ssh 700, its keys 600.
  changed "Put back the station's own files ($differ of $count)"
else
  stop "Could not put back the station's own files (above)."
fi

# --- 7. ROS and the build ---------------------------------------------------------

step 7 'ROS 2, and building the code (the longest step)'
if "$BOOTSTRAP"; then
  ok 'ROS 2 is installed and the code is built.'
else
  stop 'Installing ROS 2 or building the code failed (above). Check the internet, then run this again.'
fi

# --- 8. voices, the manual, terminals ------------------------------------------------

step 8 "the station's voices, the manual's offline copy, and ROS in every terminal"
if "$VOICE"; then
  ok "The station's voices are installed."
else
  fail "Could not install the station's voices (above): it reads aloud with a robot voice until they are."
fi
if [ -d "$MANUAL/.git" ] || git clone -q "$MANUAL_URL" "$MANUAL"; then
  if "$MANUAL/scripts/install-offline.sh"; then
    ok "The manual's offline copy is built, with its icon."
  else
    fail "Could not build the manual's offline copy (above)."
  fi
else
  fail "Could not download the manual from $MANUAL_URL."
fi
MARK='# Robot arm exhibit: ROS in every terminal (scripts/station_restore.sh)'
if grep -qF -- 'scripts/station_env.sh' "$HOME/.bashrc" 2>/dev/null; then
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

# --- 9. the board tools ------------------------------------------------------------

step 9 'the board tools, for a new lights or flashlight board'
if id -nG "$(id -un)" | tr ' ' '\n' | grep -qx dialout; then
  ok 'Its user can use the USB serial ports (dialout).'
elif sudo usermod -aG dialout "$(id -un)"; then
  changed 'Its user can now use the USB serial ports (dialout), from its next login'
else
  fail 'Could not add its user to the dialout group.'
fi
if "$BOARD_TOOLS"; then
  ok "The board tools are installed, with both boards' programs built once."
else
  fail 'Could not install the board tools (above): a new board could not be flashed at the exhibit.'
fi

summary
if [ "${#FAILED[@]}" -gt 0 ]; then
  exit 1
fi
# The unlocked copy holds the keys in the clear; every file in it is now in
# its place, and the locked .gpg file stays.
# Only ever a folder named station-kit that holds a kit (step 1 checked its
# files): never, say, the code's own scripts folder.
if [ "$(basename "$HERE")" = station-kit ] && [ -f "$HERE/settings.env" ] && [ -d "$HERE/home" ]; then
  rm -rf "$HERE" && say 'Deleted the unlocked copy of the kit (the station-kit folder). The locked file stays.'
fi
say ''
read -r -p 'Switch this computer off now? [Y/n] ' answer
case "${answer,,}" in
  ''|y|yes)
    say 'Switching off.'
    systemctl poweroff
    ;;
  *)
    say 'Left on. Switch it off before taking it to the exhibit.'
    ;;
esac
exit 0
