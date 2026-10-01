"""
No test in this package may reach the physical arm.

MYCOBOT_HOST and MYCOBOT_PORT live in ~/.config/arm_station/ros.env, which
scripts/station_env.sh exports and ~/.bashrc sources, so on the station host
they are set in every shell - including the one that runs the tests. Both
scripts/mycobot_probe.py and scripts/mycobot_move.py fall back to them when no
--host is given. A test that builds an argument object without a host therefore
inherits the real robot's address and opens a socket to it.

That is not hypothetical. On 2026-09-30, within minutes of mycobot_move.py
being taught to read the environment, test_no_arm_here_is_a_message_not_a_
traceback stopped testing what it names and instead connected to the arm on
the bench. It failed, which is the only reason it was noticed; had the relay
been running it would have passed for the wrong reason, and a unit test would
have been quietly talking to a robot.

The same file carries ROS_DOMAIN_ID, and the same hazard applies to it one
layer down - see the comment above the two os.environ lines below.

Clearing both variables for every test makes the whole class of mistake
impossible rather than fixing the one instance. A test that wants an address
sets it explicitly with monkeypatch.setenv - which still works, and which
test_mycobot_probe.py already does, pointing at 192.0.2.1 from RFC 5737's
unroutable block precisely so that a bug cannot reach anything real.
"""

import os

# THE SAME HAZARD, ONE LAYER DOWN, AND IT HAS TO BE SET AT IMPORT TIME.
# ros.env also carries ROS_DOMAIN_ID=16 and the station runs
# ROS_AUTOMATIC_DISCOVERY_RANGE=SUBNET, so tests in this package - several of
# which construct real rclpy nodes - were joining the live graph that the
# trailer's control stack and, from 2026-09-30, a physical arm sit on. Domain
# 97 with LOCALHOST discovery is the same isolation arm_station chose in its
# test_station_signals.py ISOLATED_ROS; this package simply never got it.
#
# A fixture cannot do this. ROS_DOMAIN_ID is read when the DDS participant is
# created, which can happen at test-module import, so it is set here at
# conftest import - before any test module loads - exactly as arm_station's
# conftest sets QT_QPA_PLATFORM. Verified 2026-09-30: all 441 tests pass
# unchanged on domain 97, so nothing here depended on reaching the real graph.
#
# ONE CAVEAT, AND IT IS UNEXPLAINED. Two ROS processes on domain 97 failed to
# discover each other on this box on 2026-09-30, while the same test on domain
# 98 worked immediately; docs/mycobot-hardware.md section 8 tabulates the four
# cases measured. Separately, this machine's fastdds.xml whitelists one address
# and sets useBuiltinTransports false, so LOCALHOST asks for a transport that
# profile cannot carry - which means the isolation below may be coming from the
# transport mismatch rather than from the domain number. Either way it is
# isolation, which is the point. But a future test that spawns two processes
# and expects them to talk would fail for reasons that have nothing to do with
# the code under test, so read that section before debugging one.
os.environ['ROS_DOMAIN_ID'] = '97'
os.environ['ROS_AUTOMATIC_DISCOVERY_RANGE'] = 'LOCALHOST'

import pytest  # noqa: E402 - the environment has to be set first


@pytest.fixture(autouse=True)
def _no_real_arm(monkeypatch):
    """Strip the arm's address from the environment before every test."""
    monkeypatch.delenv('MYCOBOT_HOST', raising=False)
    monkeypatch.delenv('MYCOBOT_PORT', raising=False)
