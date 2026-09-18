#!/usr/bin/env bash
#
# Superseded by bootstrap.sh, kept so old habits and old notes still work.
#
# The previous contents of this file could not set up a fresh machine: it went
# straight to "apt install ros-jazzy-*" without adding the ROS 2 apt
# repository, which fails on a newly flashed Raspberry Pi. bootstrap.sh does
# that first, picks a dev-or-robot profile, and is safe to re-run.
set -eu
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
echo "install_deps.sh is now bootstrap.sh - running it." >&2
exec "$SCRIPT_DIR/bootstrap.sh" "$@"
