"""
Notice the arm pushing on something, from what its own servos report.

The arm's board polls every servo before each command (servo_bus), so while
the arm is driven there is one reading of each readable servo per command:
its position, its current, and the goal the board just wrote. None of that
needs a get_angles, which would stall the link while the arm moves
(mycobot_bridge's SETTLE_S).

Two levels, as the operator chose on 2026-10-13:

  CONTACT  the arm is pushing on something. Said loudly, and the arm keeps
           going: picking things up is meant to touch them.
  HARD     it is pushing hard. The stack stops until STOP is pressed.

A servo is over a level when its current or its gap - the board's goal
minus where the servo is, in degrees - passes that level's limit for POLLS
of its readings in a row. One reading never counts: the servos send
single-reading glitches, temperatures up to +70 C and servo 2 currents of
128-131. A level is let go, straight back to NONE, once every servo has
been under CONTACT's limits for CLEAR_POLLS of its readings.

Where the limits came from, and what they caught: docs/mycobot-hardware.md
section 14. No ROS in here, so the recordings can be replayed through it
(scripts/contact_replay.py) and the tests need no graph.
"""
import collections

from arm_hardware.servo_bus import (counts_to_degrees, decode_status,
                                    is_status, PacketReader, STEP_DEG,
                                    write_goals)

NONE = 'NONE'
CONTACT = 'CONTACT'
HARD = 'HARD'
RANK = {NONE: 0, CONTACT: 1, HARD: 2}

# Per servo: (current limit, gap limit in degrees); None leaves that test
# out. A reading counts as over when it is strictly greater.
#
# CONTACT is just over the highest reading of the 2026-10-13 normal drive
# (8 min, 6000+ readings a servo), which it never reaches three in a row,
# nor do the free and soft-object probe runs. The desk hit passes servo 1's
# current, 0.55 s after contact. Servo 1: drive peak 4; servo 2: 43, almost
# all of it gravity, which a fixed limit cannot tell from a push; servo 3:
# 12; servo 6 reports no current. Gaps: 1.67, 3.96, 2.72 and 1.85 deg.
CONTACT_LIMITS = {
    1: (5, 2.0),
    2: (45, 4.3),
    3: (14, 3.0),
    6: (None, 2.2),
}
# The operator's choice of 2026-10-13, "for now": three times CONTACT's
# current, twice its gap. Of the three offered, it stops the arm 0.52 s
# after the desk hit's warning; 2x would have stopped it at 0.12 s, and 4x
# not at all (docs/mycobot-hardware.md section 14). Revisit after the live
# test.
HARD_LIMITS = {
    1: (15, 4.0),
    2: (135, 8.6),
    3: (42, 6.0),
    6: (None, 4.4),
}
POLLS = 3
CLEAR_POLLS = 5
# Readings of one servo further apart than this do not run on from each
# other: a streak is about the arm pushing now, not seconds ago.
MAX_POLL_GAP_MS = 500.0

Change = collections.namedtuple(
    'Change', 'ms level servo why current gap_deg')


class ContactDetector:
    """Feed it the servo bus as it arrives; it says when the level changes."""

    def __init__(self, contact=None, hard=None, polls=POLLS,
                 clear_polls=CLEAR_POLLS):
        """Limits per servo for each level; servos not named are ignored."""
        self.limits = {CONTACT: dict(CONTACT_LIMITS if contact is None
                                     else contact),
                       HARD: dict(HARD_LIMITS if hard is None else hard)}
        self.polls = polls
        self.clear_polls = clear_polls
        self.reader = PacketReader()
        self.goal = {}
        self.last_ms = {}
        self.streak = {CONTACT: collections.Counter(),
                       HARD: collections.Counter()}
        self.quiet = {}
        self.level = NONE
        # Readings taken, per servo: what a replay checks it actually saw.
        self.readings = collections.Counter()
        # Each servo's latest position, counts: where to hold after HARD.
        self.position = {}

    def servos(self):
        """Every servo either level watches."""
        return set(self.limits[CONTACT]) | set(self.limits[HARD])

    def feed(self, ms, data):
        """Take one chunk of bus bytes received at ms; return [Change]."""
        changes = []
        for packet in self.reader.feed(data):
            for servo, (goal, _speed, _acc) in write_goals(packet).items():
                self.goal[servo] = goal
            if is_status(packet) and packet[2] in self.servos():
                change = self._reading(ms, packet[2], decode_status(packet))
                if change is not None:
                    changes.append(change)
        return changes

    def measured_degrees(self):
        """{servo: the board's angle} for every servo read so far."""
        return {s: counts_to_degrees(s, c) for s, c in self.position.items()}

    def _over(self, level, servo, current, gap):
        """Which of this level's limits the reading passes: 'current+gap'."""
        cur_lim, gap_lim = self.limits[level].get(servo, (None, None))
        why = []
        if cur_lim is not None and current > cur_lim:
            why.append('current')
        if gap_lim is not None and gap is not None and gap > gap_lim:
            why.append('gap')
        return '+'.join(why)

    def _reading(self, ms, servo, status):
        """One servo's reading; a Change if it moves the level."""
        if ms - self.last_ms.get(servo, ms) > MAX_POLL_GAP_MS:
            for level in self.streak:
                self.streak[level][servo] = 0
        self.last_ms[servo] = ms
        self.readings[servo] += 1
        self.position[servo] = status.position
        goal = self.goal.get(servo)
        gap = None if goal is None \
            else abs(goal - status.position) * STEP_DEG
        current = abs(status.current)
        why = {}
        for level in (CONTACT, HARD):
            why[level] = self._over(level, servo, current, gap)
            self.streak[level][servo] = \
                self.streak[level][servo] + 1 if why[level] else 0
        self.quiet[servo] = 0 if why[CONTACT] \
            else self.quiet.get(servo, 0) + 1

        reached = NONE
        for level in (CONTACT, HARD):
            if self.streak[level][servo] >= self.polls:
                reached = level
        if RANK[reached] > RANK[self.level]:
            self.level = reached
            return Change(ms, reached, servo, why[reached], current,
                          gap)
        if self.level != NONE and all(
                q >= self.clear_polls for q in self.quiet.values()):
            self.level = NONE
            return Change(ms, NONE, servo, '', current, gap)
        return None
