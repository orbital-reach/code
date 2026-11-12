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
128-131. A level is let go, straight back to NONE, once every servo still
being read has been under CONTACT's limits for CLEAR_POLLS of its readings.
A servo said to be unreadable is left out of that: its count cannot move,
and on 2026-11-11 joint 2's, frozen at whatever it was when the joint went
silent, held a HARD from 23:22:10 for the rest of that session, and the
rest check's CONTACT at 23:37:32 never went out.

Where the limits came from, and what they caught: docs/mycobot-hardware.md
section 14. No ROS in here, so the recordings can be replayed through it
(scripts/contact_replay.py) and the tests need no graph.

RestCheck (D-066, 2026-11-10) is the other half: the same levels, from the
arm's own angles once it has stopped. The servo bus sees only joints 1, 2,
3 and 6, and loses joint 2 once the arm is warm; the board answers a
get_angles for all six, joint 2 too, as soon as the arm is still
(mycobot_bridge's SETTLE_S). A joint still far from where it was sent, read
after read, is being held there by something.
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
#
# Servo 1 watches its current only, since 2026-11-11. Its gap limits were
# set while it ran at P 40 and D 64; from 2026-10-28 it is back on the
# factory 15 and 20 (docs/mycobot-hardware.md, undo rows 13 and 14). The
# 2026-11-11 morning session's log held 39 CONTACTs, every one from servo
# 1's gap (2.02-3.08 deg, current 0-3), and the operator reported CONTACT
# with the arm only moving. Its current caught the desk hit at both levels
# with its gap test or without it (scripts/contact_replay.py, the same
# times to the hundredth).
CONTACT_LIMITS = {
    1: (5, None),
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
    1: (15, None),
    2: (135, 8.6),
    3: (42, 6.0),
    6: (None, 4.4),
}
POLLS = 3
CLEAR_POLLS = 5
# A reading no servo gives: a reply that passed the 8-bit checksum by
# chance. Joint 2's 1737 replies in the 2026-10-13 live test held 27, with
# currents like 31877 and gaps like 202 deg. Left out, as if it had not
# come (D-066). A position is 12 bits; the servos' currents in the
# 2026-10-13 recordings were 0-43, with single glitches of 128-131
# (docs/mycobot-hardware.md section 14); HARD's gaps are 4.0-8.6 deg.
MAX_POSITION = 4095
MAX_CURRENT = 1000
MAX_GAP_DEG = 90.0
# A watched servo has gone unreadable once another has given this many
# readings since its last: said once, and again when it is back, so that
# the detector is never blind without saying so (D-066). Counted in
# readings, not time, because the board polls only when a command goes
# out: by time, every pause in driving looked like every servo lost. 25 is
# a second at the bridge's 25 Hz.
BLIND_POLLS = 25
# And it is back after this many readings with fewer than BACK_GAP_POLLS of
# another's between each, so a lone reply that passes the checksum by chance
# does not bring it back. The 2026-10-13 live test's joint 2 gave 11
# plausible readings in 1737 replies.
BACK_READINGS = 10
BACK_GAP_POLLS = 3
# Readings of one servo further apart than this do not run on from each
# other: a streak is about the arm pushing now, not seconds ago.
MAX_POLL_GAP_MS = 500.0

Change = collections.namedtuple(
    'Change', 'ms level servo why current gap_deg')

# Where each joint usually comes to rest against where it was sent, degrees,
# read minus sent, joints 1-6: the median over 97 rests with nothing
# touched, in four recordings on the real arm, 2026-11-11
# (docs/mycobot-hardware.md s14, "Measured from where it usually rests").
# Joints 2, 3 and 4 hang below their goals under the arm's weight (joint 2:
# -1.02 to -2.43 deg in every one of the 97). A push from below lifts them
# past it, so a gap measured from zero had to cancel the sag before it
# counted: the nine rests pressed on a book read +0.91 to +4.53 deg on
# joint 2, every one under the old limit of 3. Every rest measured had
# joint 2 sent between -18 and -89 deg; a pose leaning the other way, where
# gravity turns joint 2 the other way, is not measured.
REST_SAG_DEG = {1: 0.29, 2: -1.85, 3: -1.04, 4: -1.80, 5: 0.61, 6: -0.15}
# The rest check's limits, degrees from where the joint usually rests, per
# joint 1-6: (CONTACT, HARD). CONTACT from the same rests: none of the 97 was
# more than 1.49 deg off on any joint, and each of the nine presses at least
# 2.76 on joint 2. HARD stays where D-066 put it, ESTIMATED.
REST_LIMITS = {joint: (2.0, 6.0) for joint in range(1, 7)}
# Rest reads in a row before a level counts, and to let it go: the bridge
# reads at 15 Hz at rest, so two is 0.07 s. ESTIMATED: whether get_angles
# sends single-reading glitches, as the bus does, is not known.
REST_READS = 2
# The `why` of a rest check's Change, as /arm/contact carries it.
REST = 'rest'


class RestCheck:
    """
    Feed it each read the bridge makes at rest; it says when the level changes.

    `feed` takes the six angles read and the six sent, in degrees, joint
    order. `moved` is for each new command: the arm is moving, and the
    servo bus watches it now, so a CONTACT is let go. A HARD is not, since
    the first command after it is teleop's hold: it goes once the arm reads
    close to where it was sent again.
    """

    def __init__(self, limits=None, reads=REST_READS, sag=None):
        """Limits per joint, 1-6, as REST_LIMITS; usual rest offsets as REST_SAG_DEG."""
        self.limits = dict(REST_LIMITS if limits is None else limits)
        self.sag = dict(REST_SAG_DEG if sag is None else sag)
        self.reads = reads
        self.level = NONE
        self.streak = {CONTACT: 0, HARD: 0}
        self.quiet = 0
        # The furthest any joint has been, degrees, and which, since the
        # last take_largest(): what a live test reads back from the log.
        self.largest = (0.0, None)

    def take_largest(self):
        """Return (degrees, joint) furthest from its goal since last asked."""
        largest, self.largest = self.largest, (0.0, None)
        return largest

    def moved(self, ms):
        """Take a command going out; a Change to NONE if it lets a CONTACT go."""
        self.streak = {CONTACT: 0, HARD: 0}
        self.quiet = 0
        if self.level != CONTACT:
            return None
        self.level = NONE
        return Change(ms, NONE, None, REST, 0, None)

    def feed(self, ms, measured, sent):
        """One read at rest; a Change if it moves the level, else None."""
        over = {CONTACT: None, HARD: None}
        worst = (0.0, None)
        for joint, (read, goal) in enumerate(zip(measured, sent), start=1):
            if joint not in self.limits:
                continue
            gap = abs(read - goal - self.sag.get(joint, 0.0))
            if gap > worst[0]:
                worst = (gap, joint)
            for i, level in enumerate((CONTACT, HARD)):
                if gap > self.limits[joint][i] and (
                        over[level] is None or gap > over[level][0]):
                    over[level] = (gap, joint)
        if worst[0] > self.largest[0]:
            self.largest = worst
        for level in (CONTACT, HARD):
            self.streak[level] = self.streak[level] + 1 if over[level] else 0
        self.quiet = 0 if over[CONTACT] else self.quiet + 1

        reached = NONE
        for level in (CONTACT, HARD):
            if self.streak[level] >= self.reads:
                reached = level
        if RANK[reached] > RANK[self.level]:
            self.level = reached
            gap, joint = over[reached]
            return Change(ms, reached, joint, REST, 0, gap)
        if self.level != NONE and self.quiet >= self.reads:
            self.level = NONE
            return Change(ms, NONE, worst[1], REST, 0, worst[0])
        return None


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
        # Readings left out as impossible, per servo.
        self.garbled = collections.Counter()
        # Per servo, every servo's readings as they stood at its last
        # reading; the servos said to be unreadable, and each one's run of
        # readings towards being back; and what to say, for take_notes().
        self.mark = {}
        self.unreadable = set()
        self.back = collections.Counter()
        self.notes = []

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
                servo = packet[2]
                status = decode_status(packet)
                goal = self.goal.get(servo)
                if (status.position > MAX_POSITION
                        or abs(status.current) > MAX_CURRENT
                        or (goal is not None and abs(goal - status.position)
                            * STEP_DEG > MAX_GAP_DEG)):
                    self.garbled[servo] += 1
                    continue
                change = self._reading(ms, servo, status)
                self._seen(servo)
                if change is not None:
                    changes.append(change)
        return changes

    def take_notes(self):
        """Every note on a servo gone unreadable, or back, since the last call."""
        notes, self.notes = self.notes, []
        return notes

    def _missed(self, servo):
        """Count the most readings any other servo gave since `servo`'s last."""
        mark = self.mark.get(servo, {})
        return max([n - mark.get(s, 0) for s, n in self.readings.items()
                    if s != servo] or [0])

    def _seen(self, servo):
        """Take a reading of `servo`: note it back, or another gone."""
        if servo in self.unreadable:
            if self._missed(servo) < BACK_GAP_POLLS:
                self.back[servo] += 1
            else:
                self.back[servo] = 1
            if self.back[servo] >= BACK_READINGS:
                self.unreadable.discard(servo)
                self.notes.append('joint %d can be read again: contact '
                                  'detection sees it moving' % servo)
        self.mark[servo] = dict(self.readings)
        for other in sorted(self.servos() - self.unreadable - {servo}):
            missed = self._missed(other)
            if missed >= BLIND_POLLS:
                self.unreadable.add(other)
                self.back[other] = 0
                self.notes.append(
                    "joint %d: no reading in %d of the others' - contact "
                    'detection cannot see it moving; the rest check still '
                    'sees it once the arm stops' % (other, missed))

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
                q >= self.clear_polls for s, q in self.quiet.items()
                if s not in self.unreadable):
            self.level = NONE
            return Change(ms, NONE, servo, '', current, gap)
        return None
