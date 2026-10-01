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

Clearing both variables for every test makes the whole class of mistake
impossible rather than fixing the one instance. A test that wants an address
sets it explicitly with monkeypatch.setenv - which still works, and which
test_mycobot_probe.py already does, pointing at 192.0.2.1 from RFC 5737's
unroutable block precisely so that a bug cannot reach anything real.
"""

import pytest


@pytest.fixture(autouse=True)
def _no_real_arm(monkeypatch):
    """Strip the arm's address from the environment before every test."""
    monkeypatch.delenv('MYCOBOT_HOST', raising=False)
    monkeypatch.delenv('MYCOBOT_PORT', raising=False)
