#!/usr/bin/env bash
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
WS_ROOT="$(dirname "$SCRIPT_DIR")"

sudo apt update
sudo apt install -y \
  python3-colcon-common-extensions \
  python3-rosdep \
  vcstool \
  ros-jazzy-ros2-control \
  ros-jazzy-ros2-controllers \
  ros-jazzy-xacro \
  ros-jazzy-joint-state-publisher \
  ros-jazzy-joint-state-publisher-gui \
  ros-jazzy-moveit \
  ros-jazzy-moveit-servo \
  ros-jazzy-ros-gz \
  ros-jazzy-gz-ros2-control \
  ros-jazzy-v4l2-camera \
  ros-jazzy-camera-info-manager \
  ros-jazzy-rqt-image-view \
  python3-pynput \
  python3-pygame

sudo rosdep init 2>/dev/null || true
rosdep update

rosdep install --from-paths "$WS_ROOT/src" --ignore-src -y
