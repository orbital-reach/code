"""
One push per side of the gripper's self-centring axis (D-037, D-059).

The gripper reads its axis as a rate: held, the jaws keep moving. The magnet
and the lidar's cloud want a switch instead, so magnet_teleop and
lidar_teleop read the same axis as pushes: one to close, one to open.

A push acts when the axis passes ACT and re-arms back inside REARM, so a
trigger resting near a threshold cannot chatter, and holding it does not
repeat. Past ACT on the OTHER side it acts at once, without coming back to
the middle first. The user, 2026-11-05: held and swung from one side to the
other, the second side did nothing until it was let go, because no reading
had landed near zero on the way across.
"""

AXIS_ACT = 0.5
AXIS_REARM = 0.2

# What a push was: close is the axis's negative side, as the gripper's own
# close is.
CLOSE = -1
OPEN = 1


class AxisPushes:
    """Feed it each reading; it says when a push to close or open begins."""

    def __init__(self, act=AXIS_ACT, rearm=AXIS_REARM):
        self.act = act
        self.rearm = rearm
        self.side = 0               # CLOSE or OPEN: acted this push

    def feed(self, axis: float) -> int:
        """Return CLOSE or OPEN as a push begins, else 0."""
        if abs(axis) <= self.rearm:
            self.side = 0
            return 0
        if abs(axis) < self.act:
            return 0
        side = CLOSE if axis < 0.0 else OPEN
        if side == self.side:
            return 0
        self.side = side
        return side
