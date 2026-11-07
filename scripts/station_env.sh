# shellcheck shell=bash
#
# Sourced, never run: this machine's ROS network settings, from one file.
#
# run_station.sh and ~/.bashrc both source this, and that is the point of it.
# A desktop icon reads no ~/.bashrc, so while the domain id lived only there
# the icon's station came up on domain 0 and every terminal on the machine was
# looking at a different graph: `ros2 topic list` and RViz saw none of it. And
# domain 0 is everyone's default, so any other ROS machine on the LAN left on
# the default would have joined the station's graph - and could drive its arm
# (docs/raspberry-pi.md section 5). Seen on the station host 2026-09-28.
#
# The settings are per machine, so they live beside station.toml rather than
# in the repo, in ~/.config/arm_station/ros.env:
#
#     # Which ROS graph this machine is on. 0-101, different per machine
#     # unless you want them joined.
#     ROS_DOMAIN_ID=16
#
# KEY=value, one per line, no quotes, # for comments. A value already in the
# environment wins, so `ROS_DOMAIN_ID=42 scripts/run_station.sh` means what it
# says; the file only fills in what is missing. A missing file changes nothing.
#
# That includes whatever ROS's own setup scripts exported first, and they fill
# in ROS_AUTOMATIC_DISCOVERY_RANGE=SUBNET whenever it is unset, so this file
# cannot change that one - set it before sourcing ROS if you need to. They
# leave ROS_DOMAIN_ID alone.
#
# One more key is read here rather than passed through as-is:
#
#     # Keep ROS on the wired link while it is up (docs/camera-pipeline.md).
#     ARM_DDS_PROFILE=~/.config/arm_station/fastdds.xml
#
# A Fast DDS profile whose interfaceWhiteList names this machine's wired
# address. It becomes FASTRTPS_DEFAULT_PROFILES_FILE only if every <address>
# in it is on this machine right now. A machine on both Wi-Fi and the station
# switch otherwise sends DDS traffic over both (measured 2026-09-28: a third
# of the Pi's bytes came in over Wi-Fi). But a whitelist naming an address
# that is not there - cable out, switch off, or started before DHCP answered -
# does not fall back: Fast DDS logs "All whitelist interfaces were filtered
# out" and even two nodes on the same machine stop seeing each other. So no
# address, no profile, and ROS uses every interface as it did before. Checked
# once, when this is sourced: a node that is already running keeps what it
# started with.
#
# Safe to source from an interactive shell: no output, no exit, no set -e/-u.

# The tool on the arm's flange as last chosen in the station (D-031), saved
# by arm_power when the operator picks one. Read BEFORE ros.env and, like
# ros.env, never over a value already in the environment: so it wins over
# ros.env's ARM_END_EFFECTOR when the icon starts, and a caller that sets
# ARM_END_EFFECTOR itself (arm_power, mid-switch) still means what it says.
# Only a tool the station knows is believed; anything else is ignored and
# ros.env decides.
ARM_STATION_TOOL_FILE="${XDG_CONFIG_HOME:-$HOME/.config}/arm_station/tool"
if [ -z "${ARM_END_EFFECTOR+set}" ] && [ -f "$ARM_STATION_TOOL_FILE" ]; then
  _arm_tool="$(head -n 1 "$ARM_STATION_TOOL_FILE" 2>/dev/null | tr -d '[:space:]' || true)"
  case "$_arm_tool" in
    none|flexible_gripper|adaptive_gripper|lidar|magnet) export ARM_END_EFFECTOR="$_arm_tool" ;;
  esac
  unset _arm_tool
fi

ARM_STATION_ROS_ENV="${XDG_CONFIG_HOME:-$HOME/.config}/arm_station/ros.env"

if [ -f "$ARM_STATION_ROS_ENV" ]; then
  while IFS= read -r _arm_line || [ -n "$_arm_line" ]; do
    case "$_arm_line" in
      '' | '#'*) continue ;;
    esac
    _arm_key="${_arm_line%%=*}"
    # Only well-formed names, so a stray line cannot become a command.
    case "$_arm_key" in
      '' | [0-9]* | *[!A-Za-z0-9_]*) continue ;;
    esac
    if [ -z "${!_arm_key+set}" ]; then
      export "$_arm_key=${_arm_line#*=}"
    fi
  done < "$ARM_STATION_ROS_ENV"
  unset _arm_line _arm_key
fi

if [ -z "${FASTRTPS_DEFAULT_PROFILES_FILE+set}" ] && [ -n "${ARM_DDS_PROFILE:-}" ]; then
  _arm_profile="${ARM_DDS_PROFILE/#\~\//$HOME/}"
  if [ -f "$_arm_profile" ]; then
    _arm_have=" $(hostname -I 2>/dev/null || true) "
    _arm_ok=
    for _arm_addr in $(sed -n 's:.*<address>\([^<]*\)</address>.*:\1:p' "$_arm_profile"); do
      case "$_arm_have" in
        *" $_arm_addr "*) _arm_ok=${_arm_ok:-yes} ;;
        *) _arm_ok=no ;;
      esac
    done
    if [ "$_arm_ok" = yes ]; then
      export FASTRTPS_DEFAULT_PROFILES_FILE="$_arm_profile"
    fi
    unset _arm_have _arm_ok _arm_addr
  fi
  unset _arm_profile
fi
