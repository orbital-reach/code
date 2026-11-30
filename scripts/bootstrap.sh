#!/usr/bin/env bash
#
# Set up this workspace from a fresh git clone, on a machine that may have
# nothing but Ubuntu on it.
#
# This replaces the old install_deps.sh, which assumed the ROS 2 apt repository
# was already configured. It is not, on a newly flashed Raspberry Pi, so every
# "apt install ros-jazzy-*" in that script failed on the first line. Adding the
# repository is step 2 below and is the whole reason this file exists.
#
# Safe to re-run: every step checks before it acts.
#
# Usage:
#   scripts/bootstrap.sh                 # auto-detect the profile
#   scripts/bootstrap.sh --profile pi    # force the lean robot profile
#   scripts/bootstrap.sh --profile dev   # force the full workstation profile
#   scripts/bootstrap.sh --with-sim      # pi profile, but install Gazebo too
#   scripts/bootstrap.sh --no-build      # dependencies only, skip colcon
#
# PROFILES
#   dev  a workstation that runs the Gazebo simulation. Installs everything.
#   pi   the robot's own compute (Raspberry Pi 4B). Installs the control,
#        teleop and RViz stack, and SKIPS the runtime for Gazebo and MoveIt.
#
#        Every package still BUILDS under either profile - arm_gazebo needs
#        only ament_cmake and xacro to build, so nothing is excluded from the
#        workspace and no launch file goes missing. What the pi profile skips
#        is the ~2.6 GB of runtime those two stacks drag in (measured:
#        ~1.9 GB for ros-gz + gz_ros2_control, ~1.1 GB for MoveIt, beyond the
#        core control/RViz stack). Launch the sim without --with-sim and it
#        will fail for want of gz; nothing else will notice.
#
#        Use --with-sim if you want to try Gazebo on the Pi anyway. It is
#        expected to be slow - see docs/raspberry-pi.md.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WS_ROOT="$(dirname "$SCRIPT_DIR")"

ROS_DISTRO_NAME="jazzy"
REQUIRED_CODENAME="noble"          # Ubuntu 24.04, which Jazzy targets
PROFILE="auto"
WITH_SIM=0
DO_BUILD=1

while [ $# -gt 0 ]; do
  case "$1" in
    --profile) PROFILE="${2:-}"; shift 2 ;;
    --profile=*) PROFILE="${1#*=}"; shift ;;
    --with-sim) WITH_SIM=1; shift ;;
    --no-build) DO_BUILD=0; shift ;;
    -h|--help) sed -n '2,33p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "unknown option: $1 (try --help)" >&2; exit 2 ;;
  esac
done

say() { printf '\n\033[1m==> %s\033[0m\n' "$*"; }
warn() { printf '\033[33mwarning: %s\033[0m\n' "$*" >&2; }
die() { printf '\033[31merror: %s\033[0m\n' "$*" >&2; exit 1; }

# ---- 1. is this even the right OS? ----------------------------------------
say "Checking the platform"
command -v lsb_release >/dev/null 2>&1 || sudo apt-get install -y lsb-release
CODENAME="$(lsb_release -cs)"
ARCH="$(uname -m)"
echo "    Ubuntu codename : $CODENAME"
echo "    architecture    : $ARCH"

if [ "$CODENAME" != "$REQUIRED_CODENAME" ]; then
  die "this workspace targets Ubuntu 24.04 ($REQUIRED_CODENAME), found '$CODENAME'.
       ROS 2 $ROS_DISTRO_NAME has no packages for it. Reflash or change distros
       deliberately - do not work around this."
fi

if [ "$PROFILE" = "auto" ]; then
  case "$ARCH" in
    aarch64|armv7l) PROFILE="pi" ;;
    *)              PROFILE="dev" ;;
  esac
  echo "    profile         : $PROFILE (auto-detected from $ARCH)"
else
  echo "    profile         : $PROFILE (forced)"
fi
case "$PROFILE" in
  pi|dev) ;;
  *) die "unknown profile '$PROFILE' - expected 'pi' or 'dev'." ;;
esac
[ "$PROFILE" = "dev" ] && WITH_SIM=1

# ---- 2. the ROS 2 apt repository, then ROS itself --------------------------
# THIS is the step the old script was missing. Without it a fresh Pi cannot
# install a single ros-jazzy-* package.
if [ -f "/opt/ros/$ROS_DISTRO_NAME/setup.bash" ]; then
  say "ROS 2 $ROS_DISTRO_NAME is already installed - skipping steps 2 and 3"
else
  say "Adding the ROS 2 apt repository"
  sudo apt-get update
  sudo apt-get install -y software-properties-common curl ca-certificates
  sudo add-apt-repository -y universe

  # The ros2-apt-source .deb carries the repository definition AND the signing
  # key, and keeps both up to date through apt afterwards. It replaced the
  # hand-rolled "curl the key into /usr/share/keyrings + echo a sources.list
  # line" recipe, which breaks whenever the key is rotated.
  #
  # The .deb is arch-independent (_all.deb), so the same file serves the Pi's
  # arm64 and a workstation's amd64.
  ROS_APT_VERSION="$(curl -fsSL https://api.github.com/repos/ros-infrastructure/ros-apt-source/releases/latest \
                     | grep -F '"tag_name"' | awk -F'"' '{print $4}')"
  [ -n "$ROS_APT_VERSION" ] || die "could not determine the latest ros-apt-source release (no network?)."
  echo "    ros-apt-source  : $ROS_APT_VERSION"

  DEB="$(mktemp -d)/ros2-apt-source.deb"
  curl -fsSL -o "$DEB" \
    "https://github.com/ros-infrastructure/ros-apt-source/releases/download/${ROS_APT_VERSION}/ros2-apt-source_${ROS_APT_VERSION}.${CODENAME}_all.deb"
  sudo apt-get install -y "$DEB"
  sudo apt-get update

  say "Installing ROS 2 $ROS_DISTRO_NAME"
  # RViz is the only viewport this project has, on both hosts, so it is not
  # optional either way. The robot gets ros-base plus RViz rather than the full
  # desktop metapackage: same viewport, none of the tutorial/demo payload.
  if [ "$PROFILE" = "pi" ]; then
    sudo apt-get install -y "ros-$ROS_DISTRO_NAME-ros-base" "ros-$ROS_DISTRO_NAME-rviz2"
  else
    sudo apt-get install -y "ros-$ROS_DISTRO_NAME-desktop"
  fi
fi

# ---- 3. build tooling ------------------------------------------------------
say "Installing build tooling"
sudo apt-get install -y \
  python3-colcon-common-extensions \
  python3-rosdep \
  python3-vcstool \
  build-essential \
  git
# NOTE: python3-pynput is deliberately NOT installed. The old script did, but
# nothing imports it - keyboard_teleop moved to a pygame window years ago and
# says so in its own module docstring. python3-pygame IS needed and comes in
# through arm_teleop's package.xml below, like every other runtime dependency.
#
# The same goes for the operator station's GUI: python3-pyqt5 is an
# <exec_depend> in arm_station/package.xml, so step 4's rosdep line installs
# it, and `rosdep keys --from-paths src --ignore-src` lists it. Do NOT add it
# to the apt line above - a dependency written in two places is one that will
# eventually disagree with itself, and package.xml is the half that also
# makes the dependency graph honest. Verified 2026-09-20.

# ---- 3a. the kernel's room for the camera Pi's pictures (dev profile) ------
# The camera Pi's pictures reach the station as IP fragments, ~50 to a
# frame, which the kernel puts back together in a pool of 4 MB by default.
# On 2026-11-30 the OptiPlex's filled and stayed full: the four corner
# cameras arrived at 0.7-0.9 fps while the Pi sent 18, and at 16.7-18.0
# with these values (docs/camera-pipeline.md s9). The user made the same
# setting by hand on the OptiPlex that evening. The pool is a limit, not
# memory set aside, so a machine with no camera Pi loses nothing by it. Not
# on the pi profile: the camera Pi sends these pictures, it does not
# reassemble them. run_station.sh --check prints what a machine has.
CAMERA_SYSCTL_FILE="/etc/sysctl.d/60-arm-cameras.conf"
CAMERA_SYSCTL="net.ipv4.ipfrag_high_thresh = 33554432
net.ipv4.ipfrag_low_thresh = 25165824
net.ipv4.ipfrag_time = 3"
if [ "$PROFILE" = "dev" ]; then
  if [ "$(cat "$CAMERA_SYSCTL_FILE" 2>/dev/null)" = "$CAMERA_SYSCTL" ]; then
    echo "    $CAMERA_SYSCTL_FILE is already there"
  else
    say "Giving the kernel room for the camera Pi's pictures ($CAMERA_SYSCTL_FILE)"
    printf '%s\n' "$CAMERA_SYSCTL" | sudo tee "$CAMERA_SYSCTL_FILE" > /dev/null
    sudo sysctl -q -p "$CAMERA_SYSCTL_FILE"
  fi
fi

# ---- 4. resolve this workspace's own dependencies --------------------------
# rosdep resolves ROS package names (ament_cmake, xacro, ...) through ROS_DISTRO,
# which only setup.bash sets. A dev box sources it from ~/.bashrc, which hid this;
# on a fresh Pi every ROS key failed to resolve. It must be sourced before rosdep.
set +u
# shellcheck disable=SC1090
source "/opt/ros/$ROS_DISTRO_NAME/setup.bash"
set -u

say "Resolving workspace dependencies with rosdep"
if [ ! -f /etc/ros/rosdep/sources.list.d/20-default.list ]; then
  sudo rosdep init
fi
rosdep update

# rosdep reads EVERY package.xml under src/ regardless of who depends on whom,
# so arm_moveit_config simply sitting in the tree is what pulls MoveIt in.
# Skipping keys is therefore the lever that saves the disk, not the dependency
# edits in the package.xml files (those make the graph honest, which is a
# different and also worthwhile thing).
# warehouse_ros_mongo is skipped under EVERY profile: it is not released for
# Jazzy at all, and only arm_moveit_config's unused Setup Assistant output asks for it.
SKIP_KEYS="warehouse_ros_mongo"
if [ "$WITH_SIM" -eq 0 ]; then
  SKIP_KEYS="$SKIP_KEYS ros_gz_sim ros_gz_bridge ros_gz_interfaces gz_ros2_control \
moveit moveit_ros_move_group moveit_kinematics moveit_planners \
moveit_simple_controller_manager moveit_configs_utils moveit_ros_visualization \
moveit_ros_warehouse moveit_setup_assistant"
  echo "    skipping the Gazebo and MoveIt runtime (~2.6 GB). Use --with-sim to include it."
fi

rosdep install --from-paths "$WS_ROOT/src" --ignore-src -y --skip-keys "$SKIP_KEYS"

# ---- 5. build --------------------------------------------------------------
if [ "$DO_BUILD" -eq 1 ]; then
  say "Building the workspace"
  # --symlink-install so edits to launch files, configs, URDFs and Python
  # sources take effect without a rebuild. This workspace compiles no C++ at
  # all, so a build is xacro expansion and file installs; it is quick even on
  # a Pi.
  ( cd "$WS_ROOT" && colcon build --symlink-install )
else
  say "Skipping the build (--no-build)"
fi

# ---- 6. what to do next ----------------------------------------------------
say "Done"
cat <<EOF

Give this machine its ROS domain, once:

    # Keep this machine's ROS graph to itself. Every host on the LAN running
    # ROS 2 with the same domain id joins the SAME graph by default, so the
    # Pi and the dev box would otherwise discover each other's nodes and end
    # up with two robot_state_publishers on /tf. Pick a number 0-101 and use
    # a DIFFERENT one on each machine unless you deliberately want them joined.
    mkdir -p ~/.config/arm_station
    echo 'ROS_DOMAIN_ID=42' > ~/.config/arm_station/ros.env

Then add these to ~/.bashrc if they are not there already:

    source /opt/ros/$ROS_DISTRO_NAME/setup.bash
    source $WS_ROOT/install/setup.bash
    source $WS_ROOT/scripts/station_env.sh   # the domain, from ros.env

(Not an export in ~/.bashrc: the station's desktop icon never reads that file,
and run_station.sh takes the domain from ros.env instead.)

Then:

EOF
if [ "$PROFILE" = "pi" ]; then
  cat <<EOF
    $SCRIPT_DIR/run_robot.sh                 # the arm stack, mock hardware
    $SCRIPT_DIR/run_robot.sh rviz:=false     # ... without RViz
    $SCRIPT_DIR/kill_sim.sh                  # reap it (either stack)

See docs/raspberry-pi.md for what runs where and what is deliberately absent.
EOF
else
  cat <<EOF
    $SCRIPT_DIR/run_sim.sh                   # the Gazebo stack
    $SCRIPT_DIR/run_robot.sh                 # the mock/real-hardware stack
    $SCRIPT_DIR/kill_sim.sh                  # reap either of them
EOF
fi
