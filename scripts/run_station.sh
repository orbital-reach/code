#!/usr/bin/env bash
#
# Bring the whole operator station up: control stack, supervisor, GUI.
#
# This is what the desktop icon runs, and that is the reason it exists rather
# than a line of documentation telling someone to run three commands.
#
# A DESKTOP ICON DOES NOT READ ~/.bashrc. Nothing is sourced for it: no
# ROS_DISTRO, no AMENT_PREFIX_PATH, no workspace overlay. Every one of those
# has to be established here, by this file, from absolute paths. That bug
# class has already shipped in this repo once - bootstrap.sh ran rosdep before
# sourcing ROS, and the dev box's ~/.bashrc hid it until the first real Pi
# (fixed 2026-09-19).
#
# So: TEST THIS UNDER A STRIPPED ENVIRONMENT, never from your own terminal,
# where your shell has already done the work for it:
#
#     env -i HOME="$HOME" PATH=/usr/bin:/bin scripts/run_station.sh --check
#
# `--check` does everything except start anything, which is what makes that
# testable at all. test_station_launcher.py runs exactly that command.
#
# Usage:
#   scripts/run_station.sh                    # the whole exhibit, built first if src/ changed (D-081)
#   scripts/run_station.sh --check            # verify the environment, start nothing, build nothing
#   scripts/run_station.sh --no-stack         # GUI only, against a stack already up
#   scripts/run_station.sh --splash           # the loading screen first (switch 2, panel_keeper)
#   scripts/run_station.sh --install-launcher # icon on the desktop AND in the menu
#
# WHICH ARM is per machine, like the ROS domain: ARM_HARDWARE in ros.env.
#   ARM_HARDWARE=mock      mock hardware (the default, and what a machine
#                          with no line gets)
#   ARM_HARDWARE=mycobot   the real myCobot 280 at MYCOBOT_HOST. With its plug
#                          (ARM_PLUG_NODE) the station opens on the arm on the
#                          screen, the real one on and resting, and connects it
#                          only when SWITCH TO REAL ARM is pressed (D-039).
#                          Without a plug there is no such button, so this
#                          script starts its relay over ssh first, and stops it
#                          last. If the arm cannot be reached, or its relay will
#                          not start, the station says so and runs on mock - the
#                          exhibit works with the arm unplugged.
# The environment wins, so `ARM_HARDWARE=mock scripts/run_station.sh` runs one
# session without the arm - for when it is unplugged, or has gone home.
set -eu

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WS_ROOT="$(dirname "$SCRIPT_DIR")"
ROS_DISTRO_SETUP="${ROS_DISTRO_SETUP:-/opt/ros/jazzy/setup.bash}"
DESKTOP_TEMPLATE="$SCRIPT_DIR/arm-station.desktop.in"
DESKTOP_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
DESKTOP_FILE="$DESKTOP_DIR/arm-station.desktop"

CHECK_ONLY=0
WITH_STACK=1
INSTALL_LAUNCHER=0
SPLASH=0

while [ $# -gt 0 ]; do
  case "$1" in
    --check) CHECK_ONLY=1; shift ;;
    --no-stack) WITH_STACK=0; shift ;;
    --install-launcher) INSTALL_LAUNCHER=1; shift ;;
    --splash) SPLASH=1; shift ;;
    -h|--help) sed -n '2,30p' "$0"; exit 0 ;;
    *) echo "error: unknown argument $1" >&2; exit 2 ;;
  esac
done

# GNOME Terminal closes an icon's window the moment this script exits (the
# profile's "When command exits", `close` by default, and so on
# orbitalreach-latitude, read 2026-11-30), so a station that failed to
# start took its reason with it, and the icon looked as if it did nothing.
# hold_window keeps the window open until Enter, which is what
# Terminal=true in the .desktop file is there for. Never under --check, and never without a terminal, so tests
# and scripts are not held. 129, 130 and 143 are the window being closed,
# Ctrl-C and kill_sim.sh: someone meant those.
#
# The loading screen goes first (end_splash, below), so it never stands over
# the reason.
hold_window() {
  end_splash
  case "$1" in 0|129|130|143) return 0 ;; esac
  { [ "$CHECK_ONLY" -eq 0 ] && [ -t 0 ] && [ -t 2 ]; } || return 0
  echo >&2
  echo "The station did not start (exit $1). The lines above say why." >&2
  echo "Press Enter to close this window." >&2
  read -r _ || true
}

die() { echo "error: $*" >&2; hold_window 1; exit 1; }

# The loading screen --splash puts up (below), ended by its PID, and only
# while that PID is still it: the station ends it once its windows are up,
# and by the time this runs the PID may be another program's.
SPLASH_PID=
end_splash() {
  if [ -n "${SPLASH_PID:-}" ]; then
    case "$(cat "/proc/$SPLASH_PID/cmdline" 2>/dev/null | tr '\0' ' ')" in
      *arm_station.ui.early_splash*) kill "$SPLASH_PID" 2>/dev/null || true ;;
    esac
    SPLASH_PID=
  fi
}

# ---- install the desktop entry, then stop ----------------------------------
# Done before the ROS checks on purpose: putting the icon in the menu is
# useful on a machine where the workspace is not built yet.
if [ "$INSTALL_LAUNCHER" -eq 1 ]; then
  [ -f "$DESKTOP_TEMPLATE" ] || die "$DESKTOP_TEMPLATE is missing."
  mkdir -p "$DESKTOP_DIR"
  # The Exec path has to be absolute: a .desktop file has no working
  # directory, and a relative path silently does nothing when clicked.
  sed "s|@WS_ROOT@|$WS_ROOT|g" "$DESKTOP_TEMPLATE" > "$DESKTOP_FILE"
  chmod +x "$DESKTOP_FILE"
  command -v update-desktop-database >/dev/null 2>&1 \
    && update-desktop-database "$DESKTOP_DIR" 2>/dev/null || true
  echo "installed $DESKTOP_FILE"
  echo "  -> $WS_ROOT/scripts/run_station.sh"

  # And an icon on the desktop itself, which is what an operator actually
  # looks for. The menu entry above is what a search finds; this is what is
  # there when the trailer is opened and nobody wants to go hunting.
  #
  # GNOME refuses to run a desktop launcher it does not trust - it shows
  # "Untrusted application launcher" and does nothing when clicked, with no
  # error anywhere. Being executable is not enough; the file needs the
  # metadata::trusted flag, which only gio can set. This is the step that is
  # easy to miss and looks like a broken script rather than a permissions
  # rule.
  DESKTOP_HOME="$(xdg-user-dir DESKTOP 2>/dev/null || echo "$HOME/Desktop")"
  if [ -d "$DESKTOP_HOME" ]; then
    ICON="$DESKTOP_HOME/arm-station.desktop"
    cp "$DESKTOP_FILE" "$ICON"
    chmod +x "$ICON"
    if command -v gio >/dev/null 2>&1; then
      gio set "$ICON" metadata::trusted true 2>/dev/null \
        && echo "installed $ICON (trusted)" \
        || echo "installed $ICON (could not mark trusted - right-click it and choose Allow Launching)"
    else
      echo "installed $ICON"
      echo "  note: gio is not available, so it is not marked trusted."
      echo "        Right-click it and choose Allow Launching."
    fi
  else
    echo "  (no desktop folder at $DESKTOP_HOME - menu entry only)"
  fi
  exit 0
fi

# ---- the loading screen, for switch 2 --------------------------------------
# panel_keeper starts the station with --splash. The station's own windows,
# which show the same splash, open only at the end of this script, after any
# build and the stack's 20 s, and until then nothing showed that the switch
# had worked (the user, 2026-12-01). From src/, as install/ is not sourced
# yet and may be about to be built; -P keeps the working folder off its
# path. It ends itself once this script has gone (--parent), and the
# station ends it once its windows are up (ARM_STATION_SPLASH_PID,
# arm_station/ui/early_splash.py). Its log: arm_station_splash.log.
#
# Since 2026-12-02 the keeper puts the loading screen up itself at switch 1
# (control-panel.md s16) and names it in ARM_STATION_SPLASH_PID: that one is
# taken over, not a second started. It is the keeper's child, so it does not
# end with this script; end_splash still ends it, by its PID, as below.
if [ "$SPLASH" -eq 1 ] && [ "$CHECK_ONLY" -eq 0 ]; then
  KEEPERS_SPLASH="${ARM_STATION_SPLASH_PID:-}"
  case "$KEEPERS_SPLASH" in ''|*[!0-9]*) KEEPERS_SPLASH=0 ;; esac
  case "$(cat "/proc/$KEEPERS_SPLASH/cmdline" 2>/dev/null | tr '\0' ' ')" in
    *arm_station.ui.early_splash*) SPLASH_PID="$KEEPERS_SPLASH" ;;
    *)
      PYTHONPATH="$WS_ROOT/src/arm_station${PYTHONPATH:+:$PYTHONPATH}" \
        python3 -P -m arm_station.ui.early_splash --parent $$ \
        > "${TMPDIR:-/tmp}/arm_station_splash.log" 2>&1 < /dev/null &
      SPLASH_PID=$! ;;
  esac
  export ARM_STATION_SPLASH_PID="$SPLASH_PID"
fi

# ---- the environment a desktop icon does not give us -----------------------
[ -f "$ROS_DISTRO_SETUP" ] || die "$ROS_DISTRO_SETUP not found. Is ROS 2 installed?
       Run $SCRIPT_DIR/bootstrap.sh first."

# ROS's generated setup scripts read unset variables, so -u must be off.
set +u
# shellcheck disable=SC1090
source "$ROS_DISTRO_SETUP"
set -u

# install/ catches up with src/ BEFORE it is sourced. Every Python package
# here is an egg-link and every launch, config and URDF file a symlink, so an
# edit is live at once, but a new file, node or package is not until its
# package is built - and a feature that edits a live file to name a new one
# stopped the icon that way, over and over (install_sync.py lists the times).
# It builds the whole workspace, in the mode it is in, only when src/ has
# changed since its last build, and a failed build is said and then started
# past: what was built before is what ran before.
if [ "$CHECK_ONLY" -eq 0 ]; then
  python3 "$SCRIPT_DIR/install_sync.py" "$WS_ROOT" || true
fi
[ -f "$WS_ROOT/install/setup.bash" ] || die "$WS_ROOT/install is missing - run 'colcon build' first."

set +u
# shellcheck disable=SC1091
source "$WS_ROOT/install/setup.bash"
set -u

command -v ros2 >/dev/null 2>&1 || die "ros2 is not on PATH even after sourcing. The install tree may be broken."

# The ROS graph this machine is on. It is per machine, and every terminal
# needs the same answer, so it comes from the one file both read -
# station_env.sh says why, and what a desktop icon did without it.
# shellcheck source=station_env.sh
source "$SCRIPT_DIR/station_env.sh"
if [ -z "${ROS_DOMAIN_ID:-}" ]; then
  echo "warning: no ROS_DOMAIN_ID, so the station joins domain 0 - the default" >&2
  echo "         every other ROS machine on this network shares. Set one in" >&2
  echo "         $ARM_STATION_ROS_ENV (see scripts/station_env.sh)." >&2
fi

# Which arm, and the args that select it: select_arm, in arm_stack.sh, which
# also starts and stops the stack - here at launch, and from arm_power when
# the station turns the arm on or off (D-024). ARM_CONFIGURED keeps the
# machine's answer, because start_arm falls ARM_HARDWARE back to mock when the
# arm cannot be reached, and the arm may be turned on later.
# shellcheck source=arm_stack.sh
source "$SCRIPT_DIR/arm_stack.sh"
select_arm
ARM_CONFIGURED="$ARM_HARDWARE"

# The station is a Qt app and needs somewhere to draw. A desktop session
# provides this; an SSH shell does not, which is the usual reason this fails.
# Checked rather than forced: guessing wayland-0 on a machine running X11
# would break a working setup. docs/station-gui-testing.md section 2.
if [ -z "${WAYLAND_DISPLAY:-}" ] && [ -z "${DISPLAY:-}" ]; then
  echo "warning: neither WAYLAND_DISPLAY nor DISPLAY is set - the GUI has nowhere" >&2
  echo "         to draw. From an SSH shell see docs/station-gui-testing.md sec 2." >&2
fi

# The room's LED strips (D-030) exist only where this machine has a
# lights.toml saying which strips it has; docs/led-strips/.
LIGHTS_TOML="${XDG_CONFIG_HOME:-$HOME/.config}/arm_station/lights.toml"
# Likewise the physical control panel (D-047): panel.toml says where its Pi is.
PANEL_TOML="${XDG_CONFIG_HOME:-$HOME/.config}/arm_station/panel.toml"
# A [speaker] table in it means speakers on that Pi too (D-060).
PANEL_SPEAKER_TABLE='^[[:space:]]*\[[[:space:]]*speaker[[:space:]]*\]'
# And the flashlight (D-056): flashlight.toml says where its ESP32 is plugged in.
FLASHLIGHT_TOML="${XDG_CONFIG_HOME:-$HOME/.config}/arm_station/flashlight.toml"
# The kernel's room for putting the camera Pi's pictures back together. Each
# corner frame crosses the cable as ~50 IP fragments, and on 2026-11-30 the
# kernel's default 4 MB for them filled: the four corners reached the station
# at 0.7-0.9 fps while the Pi sent 18, and 16.7-18.0 with 32 MB
# (docs/camera-pipeline.md s9). bootstrap.sh keeps it in /etc/sysctl.d;
# --check says what this machine has. ARM_IPFRAG_FILE is for its test.
CAMERA_IPFRAG_MIN=33554432
IPFRAG_FILE="${ARM_IPFRAG_FILE:-/proc/sys/net/ipv4/ipfrag_high_thresh}"

if [ "$CHECK_ONLY" -eq 1 ]; then
  echo "ok: ROS $(printf '%s' "${ROS_DISTRO:-unknown}") and the workspace both sourced"
  echo "    ros2            : $(command -v ros2)"
  echo "    arm_station     : $(ros2 pkg prefix arm_station 2>/dev/null || echo MISSING)"
  echo "    install         : $(python3 "$SCRIPT_DIR/install_sync.py" --check "$WS_ROOT" 2>&1)"
  echo "    display         : ${WAYLAND_DISPLAY:-${DISPLAY:-none}}"
  echo "    ros domain      : ${ROS_DOMAIN_ID:-unset, so 0}"
  echo "    ros.env         : $ARM_STATION_ROS_ENV$([ -f "$ARM_STATION_ROS_ENV" ] || echo ' (missing)')"
  echo "    dds profile     : ${FASTRTPS_DEFAULT_PROFILES_FILE:-none$([ -n "${ARM_DDS_PROFILE:-}" ] && echo ' (ARM_DDS_PROFILE set, but its address is not up)')}"
  ipfrag_high="$(cat "$IPFRAG_FILE" 2>/dev/null || true)"
  case "$ipfrag_high" in
    ''|*[!0-9]*)
      echo "    ip fragments    : unknown ($IPFRAG_FILE could not be read)" ;;
    *)
      if [ "$ipfrag_high" -ge "$CAMERA_IPFRAG_MIN" ]; then
        echo "    ip fragments    : ipfrag_high_thresh $ipfrag_high"
      else
        echo "    ip fragments    : ipfrag_high_thresh $ipfrag_high, UNDER the $CAMERA_IPFRAG_MIN the camera Pi's corners came back at (docs/camera-pipeline.md s9; bootstrap.sh sets it)"
      fi ;;
  esac
  # Reported, never contacted: --check starts nothing and reaches nothing.
  if [ "$ARM_HARDWARE" = mycobot ] && [ -n "${ARM_PLUG_NODE:-}" ]; then
    echo "    arm             : mycobot at $MYCOBOT_HOST:${MYCOBOT_PORT:-9000} (opens on the arm on the screen; SWITCH TO REAL ARM connects it)"
  elif [ "$ARM_HARDWARE" = mycobot ]; then
    echo "    arm             : mycobot at $MYCOBOT_HOST:${MYCOBOT_PORT:-9000} (its relay is started over ssh; mock if the arm cannot be reached)"
  fi
  if [ "$ARM_HARDWARE" = mycobot ]; then
    echo "    end effector    : $ARM_END_EFFECTOR (the station's last choice, else ARM_END_EFFECTOR in ros.env)"
    # Where the real lidar is plugged in (docs/lidar.md s18). Read by
    # robot.launch.xml, with the lidar as the tool on the real arm.
    echo "    real lidar      : ${ARM_LIDAR_ON:-jetson} (ARM_LIDAR_ON in ros.env: jetson, pi or none)"
    if [ -n "${ARM_PLUG_NODE:-}" ]; then
      echo "    arm power       : Matter plug node $ARM_PLUG_NODE (TURN ARM ON / OFF)"
    else
      echo "    arm power       : none (no ARM_PLUG_NODE in ros.env)"
    fi
  else
    echo "    arm             : $ARM_HARDWARE"
  fi
  if [ -f "$LIGHTS_TOML" ]; then
    echo "    lights          : $LIGHTS_TOML (the lights node drives the LED strips)"
  else
    echo "    lights          : none (no $LIGHTS_TOML)"
  fi
  if [ -f "$PANEL_TOML" ]; then
    echo "    control panel   : $PANEL_TOML (panel_driver reads its Pi)"
  else
    echo "    control panel   : none (no $PANEL_TOML)"
  fi
  if [ -f "$PANEL_TOML" ] && grep -qE "$PANEL_SPEAKER_TABLE" "$PANEL_TOML"; then
    echo "    panel speakers  : [speaker] in $PANEL_TOML (panel_speaker sends this machine's sound)"
  else
    echo "    panel speakers  : none (no [speaker] in $PANEL_TOML)"
  fi
  if [ -f "$FLASHLIGHT_TOML" ]; then
    echo "    flashlight      : $FLASHLIGHT_TOML (flashlight_driver lights it)"
  else
    echo "    flashlight      : none (no $FLASHLIGHT_TOML)"
  fi
  echo "    sound           : the default output, headphones when plugged in (music and LISTEN, D-033)"
  exit 0
fi

# ---- bring it up -----------------------------------------------------------
# Teardown is kill_sim.sh, which finds the station's processes by name along
# with the stack's. Nothing here keeps PIDs: `ros2 run` starts each node as its
# CHILD, so `$!` is only the wrapper, and killing that leaves the node running
# with PPID 1 (docs/station-gui-testing.md section 4).
cleanup() {
  local rc=$?
  # Once only: every trap below lands here, and EXIT would run it again.
  trap - EXIT
  # Deaf to further signals until the reaping is done. Closing the terminal
  # window - the usual way a session ends - sends TWO SIGHUPs: GNOME Terminal
  # signals this process group, then the tty hangs up and the kernel signals
  # this shell again. When the second landed while kill_sim.sh was starting,
  # it killed this shell, whose exit as session leader SIGHUPed kill_sim.sh
  # before it had sent a thing, and the stack - in its own session, so the
  # terminal never reaches it - ran on with nothing left to stop it.
  # Reproduced 2026-09-28, after it had left a stack running on the station
  # host.
  #
  # A no-op handler, NOT `trap '' ...`: an ignored signal is inherited by every
  # child, and the ros2 daemon kill_sim.sh restarts would then shrug off
  # SIGTERM at logout.
  trap : INT TERM HUP
  # The loading screen first, if the station has not ended it: the
  # screens should not say PLEASE WAIT while the rest is reaped.
  end_splash
  # The stack first, by the PID arm_stack.sh recorded: whichever stack is up
  # NOW, which arm_power may have swapped since launch. kill_sim.sh then
  # sweeps everything by name, the station included.
  stop_stack >/dev/null 2>&1 || true
  "$SCRIPT_DIR/kill_sim.sh" >/dev/null 2>&1 || true
  # The arm's relay goes LAST. The bridge puts the arm's refresh mode back
  # THROUGH it on its way out, so it has to outlive the stack. Ending the ssh
  # session is what stops the relay on the arm (jetson_relay.py's
  # die_with_session). From its PID file, not this shell's RELAY_PID:
  # arm_power may have restarted the relay since launch.
  stop_relay
  # A start that failed: before the GUI ran, or a GUI that closed with an
  # error inside its first minute. A long session's end closes as always.
  if [ -z "${STATION_STARTED:-}" ] || [ $((SECONDS - STATION_STARTED)) -lt 60 ]; then
    hold_window "$rc"
  fi
  exit "$rc"
}
trap cleanup EXIT INT TERM HUP

# The power nodes FIRST, before the arm's relay and the stack: the icon
# switches the camera Pi and the arm on as it is clicked, not once the GUI is
# up (D-026). The arm is the slowest thing here, about two minutes from its
# plug to a usable port. Each touches only a plug that reads OFF, so a camera
# Pi that is already on is left to the rest of this script.
#
# What the RESTART CAMERAS button asks for: SSH to the camera Pi, and the
# Matter plug its power brick is on, through chip-tool. docs/remote-power.md
# sections 14 and 15. wake_on_start switches the Pi on if its plug is off,
# which is how the station's SHUT DOWN leaves it (D-025).
echo "starting camera Pi power..."
ros2 run arm_station camera_pi_power --ros-args -p wake_on_start:=true \
  > "${TMPDIR:-/tmp}/arm_station_camera_pi_power.log" 2>&1 < /dev/null &

# TURN ARM ON / TURN ARM OFF (D-024): the arm's power plug, its shutdown over
# ssh, and swapping the stack with arm_stack.sh. Only where ros.env says this
# machine has the real arm AND names its plug - ARM_CONFIGURED, not
# ARM_HARDWARE, so an arm that is off at launch can still be turned on.
# Elsewhere the button stays unpressable and says so. power_on_start switches
# an arm whose plug is off on now (D-026), and then says ON_SCREEN: the
# station flies the arm on the screen, the real one stays at rest, and
# SWITCH TO REAL ARM connects it (D-039).
if [ "$ARM_CONFIGURED" = mycobot ] && [ -n "${ARM_PLUG_NODE:-}" ]; then
  echo "starting arm power..."
  ros2 run arm_station arm_power --ros-args \
    -p plug_node:="$ARM_PLUG_NODE" -p arm_host:="$MYCOBOT_HOST" \
    -p arm_stack:="$SCRIPT_DIR/arm_stack.sh" -p power_on_start:=true \
    -p end_effector:="$ARM_END_EFFECTOR" \
    > "${TMPDIR:-/tmp}/arm_station_arm_power.log" 2>&1 < /dev/null &
# The TOOL dropdown where no real arm is configured (D-083): screen_tool
# answers it for the arm on the screen, the only arm here, by restarting
# that arm's stack with the tool picked, and saves the choice as arm_power
# does. It never says anything about power, so the GUI shows no TURN ARM ON.
# Only with the station's own stack: --no-stack leaves nothing to restart.
elif [ "$ARM_CONFIGURED" = mock ] && [ "$WITH_STACK" -eq 1 ]; then
  echo "starting the screen arm's tool switch..."
  SCREEN_TOOL_ARGS=(-p arm_stack:="$SCRIPT_DIR/arm_stack.sh")
  if [ -n "${ARM_END_EFFECTOR:-}" ]; then
    SCREEN_TOOL_ARGS+=(-p tool:="$ARM_END_EFFECTOR")
  fi
  ros2 run arm_station screen_tool --ros-args "${SCREEN_TOOL_ARGS[@]}" \
    > "${TMPDIR:-/tmp}/arm_station_screen_tool.log" 2>&1 < /dev/null &
fi

# The room's LED strips (D-030). The lights node owns their ESP32 - the GUI
# never touches hardware - and makes them show whatever the GUI publishes on
# /station/lights/scene: dim white at start and between missions. Only where
# this machine has a lights.toml; everywhere else there are no strips.
if [ -f "$LIGHTS_TOML" ]; then
  echo "starting the lights..."
  ros2 run arm_station lights --ros-args -p power_on_start:=true \
    > "${TMPDIR:-/tmp}/arm_station_lights.log" 2>&1 < /dev/null &
fi

# Sound (D-033): the music and the LISTEN buttons' voice. The sound node
# owns the sound output - the GUI never touches hardware - and plays what
# the GUI publishes on /station/sound/*, through the machine's default
# output: the headphone jack when something is in it, the speaker when not.
# Everywhere: a machine with no voice says NO_VOICE and LISTEN stays hidden.
echo "starting sound..."
ros2 run arm_station sound \
  > "${TMPDIR:-/tmp}/arm_station_sound.log" 2>&1 < /dev/null &

# The radar and the sound finder (D-064): two pictures of what the sound
# node hears of the tagged objects, published as cameras (cameras.yaml's
# radar and sound_finder, and their sim_ twins). Live only while /objects
# arrives. Started only where it is installed: an arm_station built before
# D-064 has no object_radar, and its tiles then read STANDBY.
if [ -x "$(ros2 pkg prefix arm_station 2>/dev/null)/lib/arm_station/object_radar" ]; then
  echo "starting the object radar..."
  ros2 run arm_station object_radar \
    > "${TMPDIR:-/tmp}/arm_station_object_radar.log" 2>&1 < /dev/null &
fi

# The arm's shake (D-065): a picture of the vibration sensor on the arm,
# from flashlight_driver's /station/vibration, published as the camera
# `shake`. Live only while the sensor's readings arrive, which is while the
# flashlight's board answers. Started only where it is installed.
if [ -x "$(ros2 pkg prefix arm_station 2>/dev/null)/lib/arm_station/shake_view" ]; then
  echo "starting the shake view..."
  ros2 run arm_station shake_view \
    > "${TMPDIR:-/tmp}/arm_station_shake_view.log" 2>&1 < /dev/null &
fi

# The station opens on the arm on the screen wherever arm_power runs (D-039):
# the real arm is switched on and left resting, and only SWITCH TO REAL ARM
# connects it, when someone presses it. Without a plug there is no such
# button, so the arm is connected here, as it always was: start_arm, and the
# relay it starts, are in arm_stack.sh (sourced above).
if [ "$ARM_CONFIGURED" = mycobot ] && [ -n "${ARM_PLUG_NODE:-}" ]; then
  ARM_HARDWARE=mock
  select_arm
elif [ "$WITH_STACK" -eq 1 ] && [ "$ARM_HARDWARE" = mycobot ]; then
  start_arm
fi

if [ "$WITH_STACK" -eq 1 ]; then
  echo "starting the control stack..."
  # In arm_stack.sh: rviz off, keyboard off, its PID and backend recorded
  # for arm_power and for cleanup() above.
  start_stack
  sleep 20
fi

# The gamepad (D-027). The joy package's game_controller_node owns the device
# - the GUI never touches hardware - and publishes it on /station/gamepad/joy,
# NEVER /joy: the CONTROLS panel is the one /joy publisher, and the gamepad
# drives the panel. Started with no gamepad plugged in, it waits for one.
# docs/gamepad.md.
echo "starting the gamepad reader..."
ros2 run joy game_controller_node --ros-args -r joy:=/station/gamepad/joy \
  > "${TMPDIR:-/tmp}/arm_station_gamepad.log" 2>&1 < /dev/null &

# The physical control panel (D-047), the same way round: panel_driver owns
# the link to the panel's Pi and publishes /station/panel/joy, never /joy.
# Only where this machine has a panel.toml. It waits for the Pi, and where
# panel.toml has ssh_user it starts scripts/panel_sender.py there itself
# when the panel does not answer (D-048); docs/control-panel.md s9.
# Unless panel_keeper already has it (D-072, scripts/run_panel_keeper.sh):
# the Pi takes one client, and two would take it from each other. Found by
# its process name, never by a pattern (CLAUDE.md's trap table).
if [ -f "$PANEL_TOML" ] && pgrep -x panel_keeper > /dev/null; then
  echo "the control panel is panel_keeper's (it started with the desktop)"
elif [ -f "$PANEL_TOML" ]; then
  echo "starting the control panel's driver..."
  ros2 run arm_station panel_driver --ros-args \
    -p sender_script:="$SCRIPT_DIR/panel_sender.py" \
    > "${TMPDIR:-/tmp}/arm_station_panel.log" 2>&1 < /dev/null &
fi

# The panel's speakers (D-060): panel_speaker sends a copy of what this
# machine's output plays to scripts/panel_player.py on the panel's Pi, so
# the music and the voice come out of both, and muting this machine mutes
# only this machine. Only where panel.toml has a [speaker] table; where it
# has ssh_user too, panel_speaker starts panel_player.py there itself, as
# panel_driver does the sender. docs/sound.md s8.
if [ -f "$PANEL_TOML" ] && grep -qE "$PANEL_SPEAKER_TABLE" "$PANEL_TOML"; then
  echo "starting the panel speakers' link..."
  ros2 run arm_station panel_speaker --player-script "$SCRIPT_DIR/panel_player.py" \
    > "${TMPDIR:-/tmp}/arm_station_panel_speaker.log" 2>&1 < /dev/null &
fi

# The flashlight (D-056). flashlight_driver owns its ESP32 - the GUI never
# touches hardware - and lights it to the level the CONTROLS panel's slider
# publishes on /station/flashlight/level. Only where this machine has a
# flashlight.toml, which says where the ESP32 is plugged in: board = "local"
# for this machine's USB, "jetson" for the arm's (MYCOBOT_HOST, from
# ros.env). docs/flashlight.md.
if [ -f "$FLASHLIGHT_TOML" ]; then
  echo "starting the flashlight's driver..."
  ros2 run arm_hardware flashlight_driver --ros-args \
    -p config:="$FLASHLIGHT_TOML" \
    > "${TMPDIR:-/tmp}/arm_station_flashlight.log" 2>&1 < /dev/null &
fi

# The cameras on the arm's Jetson (D-071): every cameras.yaml camera with
# host: jetson (the overhead and the wrist since 2026-11-16), which the
# camera Pi's USB has no room for. jetson_cameras runs gst-launch-1.0 there
# over ssh, writing nothing on the Jetson, and publishes each camera's
# topics as the Pi's are published. While the arm is off it retries
# quietly; it exits at once if no camera is on the Jetson.
# docs/camera-pipeline.md s7, "What fits".
if [ "$ARM_CONFIGURED" = mycobot ] && [ -n "${MYCOBOT_HOST:-}" ]; then
  echo "starting the relay for the cameras on the arm's Jetson..."
  ros2 run arm_hardware jetson_cameras --ros-args \
    -p host:="$MYCOBOT_HOST" \
    > "${TMPDIR:-/tmp}/arm_station_jetson_cameras.log" 2>&1 < /dev/null &
fi

# Block code (D-050): block_bridge listens on localhost:8000 for TurboWarp's
# arm blocks, serves the blocks file there for the starter project, and
# publishes /station/code/joy, never /joy; the GUI's BLOCK
# CODE button lets a program drive, on the screen arm only. Where the real
# arm is configured it must also hear arm_power say ON_SCREEN.
# docs/block-coding.md.
# The GUI's BLOCK CODE button is told the same, by name: ARM_HARDWARE is no
# use to it, since D-039 sets it to mock above on the machine with the arm.
REAL_ARM_POSSIBLE=false
if [ "$ARM_CONFIGURED" = mycobot ]; then
  REAL_ARM_POSSIBLE=true
fi
export ARM_STATION_REAL_ARM="$REAL_ARM_POSSIBLE"
echo "starting the block code bridge..."
ros2 run arm_station block_bridge --ros-args \
  -p real_arm_possible:=$REAL_ARM_POSSIBLE \
  > "${TMPDIR:-/tmp}/arm_station_blocks.log" 2>&1 < /dev/null &

# Printed tags on the camera tiles (D-052): one tag_detector per real camera
# in cameras.yaml (usb or net, in the cameras group), each on its own
# /cameras/<id>/tags. A camera that is unplugged costs nothing: its detector
# waits for pictures. Each logs a line every 5 s of what it saw, and how far
# away, into its own file. Skipped where arm_vision is not built.
# At most 4 pictures a second each (the node's own default is 10): at 10,
# the six together read 15-40% of one core each on the OptiPlex while all
# six cameras streamed (2026-11-16, while the operator saw the GUI lag).
# Their throttle sits before the JPEG decode, so the saving is real.
if ros2 pkg prefix arm_vision >/dev/null 2>&1; then
  TAG_CAMERAS=$(python3 -c 'from arm_station.cameras import registry as r
print(" ".join(c.id for c in r.load() if c.group == r.GROUP_CAMERAS and c.source in (r.SOURCE_USB, r.SOURCE_NET)))' 2>/dev/null || true)
  for cam in $TAG_CAMERAS; do
    echo "starting the tag detector for $cam..."
    ros2 run arm_vision tag_detector --ros-args -p camera:="$cam" \
      -p max_rate_hz:=4.0 \
      -r __node:="tag_detector_$cam" \
      > "${TMPDIR:-/tmp}/arm_station_tags_$cam.log" 2>&1 < /dev/null &
  done
  # And the tag localiser (D-053, docs/assisted-mode.md s10): the tagged
  # things those cameras place, on /objects for assisted mode, only while
  # the real arm is flown (/station/arm/power ON). Every 5 s its log says
  # what it has placed and how far off it may be.
  if [ -n "$TAG_CAMERAS" ]; then
    echo "starting the tag localiser..."
    ros2 run arm_vision tag_objects --ros-args -p cameras:="$TAG_CAMERAS" \
      > "${TMPDIR:-/tmp}/arm_station_tag_objects.log" 2>&1 < /dev/null &
  fi
fi

# The supervisor pings the arm so the log can say NO CONTACT WITH THE ARM
# (D-046). Only where the real arm is configured: a mock station has no arm
# address, and must not report one missing.
SUPERVISOR_ARGS=()
if [ "$ARM_CONFIGURED" = mycobot ] && [ -n "${MYCOBOT_HOST:-}" ]; then
  SUPERVISOR_ARGS=(--ros-args -p arm_host:="$MYCOBOT_HOST")
fi
echo "starting the supervisor..."
ros2 run arm_station station_supervisor "${SUPERVISOR_ARGS[@]}" \
  > "${TMPDIR:-/tmp}/arm_station_supervisor.log" 2>&1 < /dev/null &

echo "starting the station..."
# Foreground: when the operator closes the window, the trap above tears the
# rest down. That is the whole point of running it last.
STATION_STARTED=$SECONDS
ros2 run arm_station station
