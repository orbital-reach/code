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
# Safe to source from an interactive shell: no output, no exit, no set -e/-u.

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
