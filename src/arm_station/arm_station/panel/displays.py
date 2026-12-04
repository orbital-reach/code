"""What panel_driver sends the panel's Pi for its three 7-segment displays.

No rclpy and no sockets, like `outputs.py` beside it: `panel/node.py` feeds
this what the GUI publishes and where TF puts the gripper, and sends what
`DisplaysOut.take()` gives down the connection the panel's readings come up.
`MissionTimer` is the GUI's half: the mission display's clock, worked out
from the mission panel's signals and published on /station/mission_clock.

**Three 4-digit displays, one MAX7219 each, chained** from the panel Pi's
GPIO 10 (docs/control-panel.md s10, s12). Which chip drives which display
is panel.yaml's `wiring: outputs: displays:`, found by
scripts/panel_display_check.sh on 2026-12-04 (s24). What each shows is the
user's choice of 2026-10-15 (s3), and the panel's own labels say the same:

- `time`: the time of day, by this computer's clock, 12-hour, with the
  hours' last digit's dot for the colon (the displays have none): ` 5.31`.
- `mission`: the open mission's running time, minutes and seconds the same
  way (` 5.12`): from START MISSION until MISSION ACCOMPLISHED or the
  mission list, then held until the next START MISSION. Blank while no GUI
  publishes it.
- `speed`: how fast the gripper's tip (TF's `tcp`, in `base_link`) moves,
  in mm/s, over the last SPEED_WINDOW_S. On the real arm TF is the
  commanded pose (mycobot_bridge), so this is the commanded speed. Blank
  while no arm publishes TF: both arms' /joint_states come from ros2_control
  at its 100 Hz whether the arm moves or not (ros2_controllers.yaml), so TF
  that stops is an arm that has gone.

**The panel stays dumb**: the station draws each digit, and the Pi gets
the segments, one byte a digit in the MAX7219's own no-decode bit order
(DP A B C D E F G, the datasheet's Table 6), MAX 1's leftmost digit first,
in hex:

    DISPLAYS seg=00303000006d7e30...

A line goes on every change and at least every RESEND_S, as the LIGHTS line
does: the Pi shows dashes once the station has been quiet past its own limit
(scripts/panel_sender.py).
"""

from collections import deque
import math
import threading
import time

DIGITS = 4

# MAX7219 no-decode mode: one bit a segment (datasheet, Table 6).
DP, A, B, C, D, E, F, G = 0x80, 0x40, 0x20, 0x10, 0x08, 0x04, 0x02, 0x01
FONT = {
    ' ': 0, '-': G,
    '0': A | B | C | D | E | F, '1': B | C, '2': A | B | D | E | G,
    '3': A | B | C | D | G, '4': B | C | F | G, '5': A | C | D | F | G,
    '6': A | C | D | E | F | G, '7': A | B | C, '8': A | B | C | D | E | F | G,
    '9': A | B | C | D | F | G,
}
BLANK = ' ' * DIGITS

# The displays' names in panel.yaml.
TIME, MISSION, SPEED = 'time', 'mission', 'speed'
NAMES = (TIME, MISSION, SPEED)

# Where the speed is read: the gripper's tip in the arm's base, as the
# sound node reads it for the radar (sound/node.py).
ARM_FRAME, TOOL_FRAME = 'base_link', 'tcp'

# The GUI's mission clock (arm_interfaces/MissionClock, latched).
MISSION_CLOCK_TOPIC = '/station/mission_clock'

# At least twice a second, as the lights (outputs.RESEND_S).
RESEND_S = 0.5
# The gripper's speed: where it is, read from TF this often; the speed over
# the last SPEED_WINDOW_S of those; a new number shown at most this often,
# so the digits can be read. ESTIMATED, first choices (2026-12-04).
SPEED_SAMPLE_S = 0.1
SPEED_WINDOW_S = 0.5
SPEED_SHOW_S = 0.25
# No new transform for this long, by this computer's clock: no arm. TF comes
# at 100 Hz while an arm runs (above).
SPEED_STALE_S = 1.0


def encode(text: str) -> list:
    """One segment byte a digit, leftmost first, for text such as ' 5.31':
    a dot lights the decimal point of the character before it."""
    out = []
    for ch in text:
        if ch == '.' and out:
            out[-1] |= DP
        elif ch in FONT:
            out.append(FONT[ch])
        else:
            raise ValueError(f'{ch!r} in {text!r} is not a 7-segment character')
    if len(out) != DIGITS:
        raise ValueError(f'{text!r} is {len(out)} digits, not {DIGITS}')
    return out


def clock_text(when) -> str:
    """The time of day, 12-hour: ' 5.31' at 5:31 and at 17:31 alike.
    `when` is a time.struct_time."""
    hour = when.tm_hour % 12 or 12
    return f'{hour:>2}.{when.tm_min:02d}'


def mission_text(seconds) -> str:
    """Minutes and seconds, ' 5.12'; 99.59 at most; blank for None."""
    if seconds is None:
        return BLANK
    minutes, secs = divmod(max(0, int(seconds)), 60)
    if minutes > 99:
        minutes, secs = 99, 59
    return f'{minutes:>2}.{secs:02d}'


def speed_text(mm_per_s) -> str:
    """Whole mm/s, right-aligned, 9999 at most; blank for None."""
    if mm_per_s is None:
        return BLANK
    return f'{min(round(mm_per_s), 9999):>4}'


def displays_line(wiring, texts: dict) -> str:
    """The DISPLAYS line for the Pi: every chip's four digits, MAX 1 first.

    A display the map does not place is left out; a chip no display is on
    is blank.
    """
    chips = [[0] * DIGITS for _ in range(wiring.display_chips)]
    for name, text in texts.items():
        chip = wiring.displays.get(name)
        if chip is not None:
            chips[chip] = encode(text)
    return 'DISPLAYS seg=' + ''.join(f'{b:02x}' for chip in chips for b in chip) + '\n'


class SpeedMeter:
    """The gripper's speed from where TF says it is, over SPEED_WINDOW_S.

    Each sample's `stamp` is the transform's own time, in seconds, so the
    speed is by TF's clock, whatever that is (the twin's simulated time, or
    the wall's), and a stamp not moved on is the same transform read again.
    `now` is this computer's monotonic clock, for staleness only. A stamp
    that goes back (another arm, a restarted simulation) starts it over.
    """

    def __init__(self, window_s=SPEED_WINDOW_S, stale_s=SPEED_STALE_S):
        self.window_s, self.stale_s = window_s, stale_s
        self._samples = deque()          # (stamp, (x, y, z)), oldest first
        self._new_at = None

    def add(self, now: float, stamp: float, position) -> None:
        if self._samples:
            last = self._samples[-1][0]
            if stamp == last:
                return
            if stamp < last:
                self._samples.clear()
        self._samples.append((stamp, tuple(position)))
        self._new_at = now
        # Keep one sample at least the window old, and none older than it.
        while len(self._samples) > 2 and stamp - self._samples[1][0] >= self.window_s:
            self._samples.popleft()

    def mm_per_s(self, now: float):
        """The speed, or None: no arm, or not yet two samples."""
        if self._new_at is None or now - self._new_at > self.stale_s:
            return None
        if len(self._samples) < 2:
            return None
        (t0, p0), (t1, p1) = self._samples[0], self._samples[-1]
        return 1000.0 * math.dist(p0, p1) / (t1 - t0)


class DisplaysOut:
    """The displays the Pi should show, as DISPLAYS lines, when they are due.

    `tool()` gives (stamp in seconds, (x, y, z) in metres) for the gripper's
    tip in the arm's base frame, or None when TF has none; called from the
    link's thread. The GUI's clock arrives on ROS's, so it takes the lock.
    """

    def __init__(self, wiring, tool=None, wall=time.time, local=time.localtime):
        self.wiring = wiring
        self._tool = tool
        self._wall, self._local = wall, local
        self._lock = threading.Lock()
        self._clock = None
        self._meter = SpeedMeter()
        self._sampled_at = None
        self._speed, self._speed_at = BLANK, None
        self._sent = None
        self._sent_at = None

    def mission_clock(self, clock) -> None:
        """The GUI's MissionClock, as (running, seconds, stamp by the wall
        clock); None once no GUI publishes it."""
        with self._lock:
            self._clock = clock

    @property
    def gui_running(self) -> bool:
        with self._lock:
            return self._clock is not None

    def restart(self) -> None:
        """A new connection: send at once."""
        with self._lock:
            self._sent = None

    def mission_seconds(self):
        with self._lock:
            clock = self._clock
        if clock is None:
            return None
        running, seconds, stamp = clock
        return seconds + max(0.0, self._wall() - stamp) if running else seconds

    def _speed_text(self, now: float) -> str:
        if self._tool is None:
            return BLANK
        if self._sampled_at is None or now - self._sampled_at >= SPEED_SAMPLE_S:
            self._sampled_at = now
            found = self._tool()
            if found is not None:
                self._meter.add(now, *found)
        if self._speed_at is None or now - self._speed_at >= SPEED_SHOW_S:
            self._speed_at = now
            self._speed = speed_text(self._meter.mm_per_s(now))
        return self._speed

    def texts(self, now: float) -> dict:
        return {TIME: clock_text(self._local(self._wall())),
                MISSION: mission_text(self.mission_seconds()),
                SPEED: self._speed_text(now)}

    def take(self, now: float) -> bytes:
        """The line to send now, or b'' when the last one still stands."""
        line = displays_line(self.wiring, self.texts(now))
        with self._lock:
            due = (line != self._sent or self._sent_at is None
                   or now - self._sent_at >= RESEND_S)
            if not due:
                return b''
            self._sent, self._sent_at = line, now
        return line.encode('ascii')


class MissionTimer:
    """The mission display's clock, from the mission panel's signals (s3).

    START MISSION (`step_changed(0)` out of the briefing) starts it at 0,
    once for each mission opened: back to the briefing and START MISSION
    again does not start it over. MISSION ACCOMPLISHED (`mission_completed`)
    or the mission list by any route (`mission_closed`) stops it, and it
    keeps that time through the next mission's briefing, until that
    mission's START MISSION. `publish(running, seconds, stamp)` is called on
    every change, and once at the start, stopped at 0: `seconds` is the
    time at `stamp`, by the wall clock.
    """

    def __init__(self, publish, wall=time.time):
        self._publish, self._wall = publish, wall
        self._armed = False
        self._started = None
        self._seconds = 0.0
        self._send()

    @property
    def running(self) -> bool:
        return self._started is not None

    def mission_opened(self, mission=None) -> None:
        self._stop()
        self._armed = True

    def step_changed(self, index: int) -> None:
        if index != 0 or not self._armed:
            return
        self._armed = False
        self._started = self._wall()
        self._seconds = 0.0
        self._send()

    def mission_completed(self, mission=None) -> None:
        self._armed = False
        self._stop()

    def mission_closed(self) -> None:
        self._armed = False
        self._stop()

    def _stop(self) -> None:
        if self._started is None:
            return
        self._seconds = max(0.0, self._wall() - self._started)
        self._started = None
        self._send()

    def _send(self) -> None:
        if self._started is not None:
            self._publish(True, 0.0, self._started)
        else:
            self._publish(False, self._seconds, self._wall())
