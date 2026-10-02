#!/usr/bin/env python3
"""
Watch every joint of the myCobot 280 live, jog one, or switch one off.

    /usr/bin/python3 /media/er/ARMTEST/mycobot_bench.py

RUNS ON THE ARM'S OWN JETSON, from its own desktop, with a monitor, keyboard
and mouse plugged into the arm and no other computer anywhere. It talks to the
servo bus directly over /dev/ttyTHS1. No station, no relay, no ROS, no
network. Written for a field test of whether a magnet held next to a joint
disturbs that joint's position sensor (docs/mycobot-hardware.md section 11).

THIS IS NOT THE TELEOP PATH AND MUST NEVER BECOME IT. /joy is the only thing
that drives the arm in the station, so that keyboard, on-screen panel and
Arduino stay peers. This is a bench tool outside the ROS graph, exempt for the
same reason scripts/mycobot_jog.py is: see docs/station-contracts.md.

RUN IT FROM THE USB STICK, NOT FROM THE ARM'S CARD. The arm's computer is
treated as appliance firmware (docs/mycobot-hardware.md section 1), so nothing
is copied onto it. The CSV log is written next to this file, i.e. onto the
stick. The stick must be FAT32: this kernel (4.9) cannot read exFAT.

tkinter, NOT pygame. pygame is not installed on the Jetson and installing it
is a change to the vendor image. tkinter 8.6 is already there.

WHAT IT SHOWS. All six joints, as the angle the board reports AND the raw
encoder count from get_encoders(). Counts run 0-4095 with 2048 at zero, about
0.088 deg each (checked against get_angles on 2026-10-01 for three joints).
The count is the sensor's own number, so it is the one to watch for a magnet.
Each joint also shows its change since a baseline and its peak-to-peak spread,
and the selected joint is plotted over the last 20 s with the M/N magnet
markers on the trace, so a phone video of the screen carries the timeline.

WHAT A MAGNET CAN DO, AND WHY THE SCREEN IS NOT ENOUGH. A servo that is
switched on holds position using that same sensor. If the magnet fools it,
the servo "corrects" an error that is not there and the joint MOVES - inside
the servo, where no script can stop it - and it may then report a normal
count while sitting somewhere else. So watch the arm, not only this window.
With the joint switched OFF the servo cannot move it, and a changed count is
then the sensor alone. That is what the OFF key is for.

NEVER READS WHILE COMMANDING. Reads stall ~530 ms while the arm moves
(docs/mycobot-teleop-investigation.md), so while a jog key is held the
readout freezes and resumes on release. Every jog starts from a fresh read of
the pose rather than a remembered one, so a joint that a magnet or a hand
moved is not snapped back by the next command.

THE ARM I/O RUNS ON ITS OWN THREAD, and the window only posts intentions. A
stalled read therefore cannot freeze the window or delay a key release, and
if the window stops sending its heartbeat the worker stops jogging by itself.

SWITCHING A JOINT OFF uses release_servo(j) in its default "damping" mode.
joint1 and joint6 cannot slump (docs/mycobot-hardware.md section 5); joint2 to
joint5 carry the arm's weight and the operator decided on 2026-10-02 that all
six may be switched off, with a hand ready to catch it. Whether damping makes
them sink or drop is UNMEASURED. Switching back on is focus_servo(j), and
whether a joint moved by hand while OFF then HOLDS where it is or SWINGS BACK
to its old target is also UNMEASURED - try it first on joint1 with hands clear.
While any joint is OFF, jogging is refused: send_angles carries all six
joints, and what it does to a limp one has never been observed.

SAFETY, all of it deliberate:
  - holding a jog key is the deadman; release stops the commanding
  - losing window focus clears every held key (the KEYUP would go elsewhere)
  - X11 autorepeat is filtered, so holding R or H cannot confirm itself
  - OFF and ON each need the key pressed twice within 3 s
  - every jog target is clamped against the FIRMWARE's limits with a margin
  - quitting with a joint still OFF needs Q twice
  - Ctrl-C, Q, Escape and window close all stop commanding and restore
    fresh mode; the power switch is the only real stop
"""
import argparse
import collections
import csv
import os
import signal
import sys
import threading
import time

DEVICE = '/dev/ttyTHS1'
BAUD = 1000000

# The speed every jog is sent at, and its ceiling. Same values and the same
# reasoning as arm_hardware/mycobot_bridge.py: speed 20 measured ~30 deg/s on
# joint1 (2026-10-01), and the operator chose to keep teleop at the bridge's
# 21 deg/s slew ceiling. Raising either is a decision, not a tuning.
MEASURED_SPEED = 20
MEASURED_DEGPS = 21.0
JOG_DEGPS = 12.0          # gentler than the ceiling; this is a bench
LIMIT_MARGIN = 5.0        # degrees clear of the firmware's own stops

WRITE_HZ = 25.0           # commands per second while a key is held
READ_HZ = 20.0            # samples per second while idle; two reads each
SETTLE_S = 1.5            # after motion or a torque change, before re-baselining
HEALTH_EVERY = 2.0        # seconds between error checks while idle
HEARTBEAT_S = 0.3         # the worker stops jogging if the window goes quiet
STATUS_S = 5.0            # how long a status message stays up
CONFIRM_S = 3.0           # window for the second press of R, H or Q
KEY_GAP_S = 0.05          # a release this close to a press is autorepeat
PLOT_S = 20.0

COUNTS_PER_REV = 4096
# Colour thresholds, in counts, still ESTIMATED. The rest noise they sit on
# was MEASURED, 2026-10-02: all six joints held one count exactly (spread 0)
# for 243 samples over 12.9 s, energised, bench, no magnet. One bench, one
# afternoon, so measure the spread at rest again before trusting a small change.
WARN_COUNTS = 3           # ~0.26 deg
ALARM_COUNTS = 12         # ~1.05 deg

SAFE_TO_RELEASE = (1, 6)  # gravity cannot move these (hardware doc section 5)
JOINT_KEYS = {str(j): j for j in range(1, 7)}
NEG_KEYS = ('Left', 'a')
POS_KEYS = ('Right', 'd')

BG, FG, DIM = '#16161a', '#e1e1e1', '#8a8a96'
BLUE, AMBER, RED, GREEN = '#8cc8ff', '#ffb450', '#ff6464', '#78dc78'


def six(value):
    """Return six floats, or None for anything a failed read returns."""
    if not isinstance(value, (list, tuple)) or len(value) != 6:
        return None
    if not all(isinstance(v, (int, float)) for v in value):
        return None
    return [float(v) for v in value]


def clamp_step(current, delta, lo, hi):
    """
    One jog step, clamped, never jumping. Return (new, hit_limit).

    The bounds stretch to include the current angle, so a joint already
    outside the jog range can move back in but not further out. Clamping to
    [lo, hi] alone would snap such a joint up to 5 deg in one command.
    """
    lo, hi = min(lo, current), max(hi, current)
    want = current + delta
    new = max(lo, min(hi, want))
    return new, new != want


class KeyFilter:
    """
    Turn X11 autorepeat into one press and one release.

    Holding a key on X11 sends release+press pairs, back to back. Taken at
    face value that makes a held jog key stutter, and a held R confirm its
    own prompt. A release only counts once no press has followed it for
    KEY_GAP_S, and a press of a key already down is dropped.
    """

    def __init__(self, gap=KEY_GAP_S):
        self.gap = gap
        self.down = set()
        self.pending = {}

    def press(self, key, now):
        """Return True only for a real, new press."""
        if key in self.pending:
            del self.pending[key]
            return False
        if key in self.down:
            return False
        self.down.add(key)
        return True

    def release(self, key, now):
        """Note a release; it becomes real in poll() if nothing follows."""
        if key in self.down:
            self.pending[key] = now

    def poll(self, now):
        """Return the keys whose release is now real."""
        real = [k for k, t in self.pending.items() if now - t >= self.gap]
        for k in real:
            del self.pending[k]
            self.down.discard(k)
        return real

    def clear(self):
        """Forget everything, e.g. on losing focus."""
        self.down.clear()
        self.pending.clear()


class Panel:
    """
    What the keys mean. Lives on the window's thread and never touches the arm.

    Produces commands for the worker and a prompt for the operator. Kept free
    of tkinter so the confirmation rules can be tested headless.
    """

    def __init__(self):
        self.joint = 1
        self.held = set()
        self.pending = None           # (kind, joint, deadline)
        self.quit_deadline = None     # set by a first Q while a joint is OFF
        self.quit = False
        self.commands = []
        self.prompt = ''
        self.prompt_colour = FG

    def say(self, text, colour=FG):
        self.prompt, self.prompt_colour = text, colour

    def press(self, key, now, released=()):
        """Handle one real key press. `released` is the set of OFF joints."""
        if key in JOINT_KEYS:
            self.joint = JOINT_KEYS[key]
            if self.pending:
                self.pending = None
                self.say('Joint changed - nothing was switched.', DIM)
        elif key in NEG_KEYS or key in POS_KEYS:
            self.held.add(key)
        elif key == 'r':
            self._confirm('release', now)
        elif key == 'h':
            self._confirm('focus', now)
        elif key == 'b':
            self.commands.append(('baseline',))
            self.say('New baseline taken from the next reading.', DIM)
        elif key == 'm':
            self.commands.append(('mark', 'magnet_on'))
            self.say('MARK: magnet ON at joint %d' % self.joint, RED)
        elif key == 'n':
            self.commands.append(('mark', 'magnet_off'))
            self.say('MARK: magnet OFF at joint %d' % self.joint, GREEN)
        elif key in ('q', 'Escape'):
            self.request_quit(now, released)

    def release(self, key):
        self.held.discard(key)

    def lose_focus(self):
        self.held.clear()

    def direction(self):
        d = 0
        if any(k in self.held for k in NEG_KEYS):
            d -= 1
        if any(k in self.held for k in POS_KEYS):
            d += 1
        return d

    def _confirm(self, kind, now):
        j = self.joint
        p = self.pending
        if p and p[0] == kind and p[1] == j and now <= p[2]:
            self.pending = None
            self.commands.append((kind, j))
            if kind == 'release':
                self.say('Joint %d switched OFF.' % j, AMBER)
            else:
                self.say('Joint %d switched back ON.' % j, GREEN)
            return
        self.pending = (kind, j, now + CONFIRM_S)
        if kind == 'release' and j in SAFE_TO_RELEASE:
            self.say('Switch joint %d OFF? Press R again within %.0f s. '
                     'Gravity cannot move this one.' % (j, CONFIRM_S), AMBER)
        elif kind == 'release':
            self.say('Switch joint %d OFF? IT CARRIES THE ARM\'S WEIGHT AND '
                     'MAY SLUMP - hand ready to catch it. Press R again '
                     'within %.0f s.' % (j, CONFIRM_S), RED)
        else:
            self.say('Switch joint %d back ON? Press H again within %.0f s. '
                     'UNTESTED: it may hold here or swing back to where it '
                     'was - hands clear.' % (j, CONFIRM_S), AMBER)

    def request_quit(self, now, released):
        if not released or (self.quit_deadline is not None
                            and now <= self.quit_deadline):
            self.quit = True
            return
        self.quit_deadline = now + CONFIRM_S
        self.say('Joint(s) %s still OFF. Press H twice to switch on, or Q '
                 'again to quit and leave them limp.'
                 % ', '.join(str(j) for j in sorted(released)), RED)

    def expire(self, now):
        if self.pending and now > self.pending[2]:
            self.pending = None
            self.say('Not confirmed - nothing was switched.', DIM)
        if self.quit_deadline is not None and now > self.quit_deadline:
            self.quit_deadline = None


class Log:
    """The CSV record of a session. Synced to the stick every two seconds."""

    HEADER = (['t_s', 'clock', 'event', 'joint']
              + ['angle%d' % j for j in range(1, 7)]
              + ['count%d' % j for j in range(1, 7)]
              + ['read_ms'])

    def __init__(self, path, t0):
        self.path = path
        self.t0 = t0
        self.file = open(path, 'w', newline='')
        self.writer = csv.writer(self.file)
        self.writer.writerow(self.HEADER)
        self.synced = t0

    def row(self, now, event, joint, angles=None, counts=None, ms=None):
        """One row. A sample has no event; an event has no reading."""
        self.writer.writerow(
            ['%.3f' % (now - self.t0), time.strftime('%H:%M:%S'), event, joint]
            + (['%.2f' % a for a in angles] if angles else [''] * 6)
            + (['%d' % c for c in counts] if counts else [''] * 6)
            + (['%.1f' % ms] if ms is not None else ['']))
        if now - self.synced >= 2.0:
            self.sync(now)

    def sync(self, now):
        self.file.flush()
        os.fsync(self.file.fileno())
        self.synced = now

    def close(self):
        if not self.file.closed:
            self.file.flush()
            os.fsync(self.file.fileno())
            self.file.close()


class Bench:
    """
    Everything that talks to the arm. Exactly one thread calls into this.

    tick() is the whole loop body: run queued commands, then either jog (a
    key is held and jogging is allowed) or read (otherwise). Never both.
    """

    def __init__(self, mc, limits, speed=MEASURED_SPEED, degps=JOG_DEGPS,
                 write_hz=WRITE_HZ, read_hz=READ_HZ, log=None,
                 jog_block=None, clock=time.monotonic):
        self.mc = mc
        self.limits = limits
        self.speed = speed
        self.degps = degps
        self.write_period = 1.0 / write_hz
        self.read_period = 1.0 / read_hz
        self.log = log
        self.jog_block = jog_block
        self.clock = clock
        self.released = set()
        self.target = None
        self.jogging = False
        self.latched = False          # a jog failed; wait for the key to lift
        self.last_write = None
        self.sent = 0
        self.at_limit = False
        self.next_read = 0.0
        self.next_health = 0.0
        self.rebase_at = None
        self.baseline = None
        self.lo = self.hi = None
        self.last = None
        self.samples = 0
        self.misses = 0
        self.error = 0
        self.status = ('', False, 0.0)      # (text, is_bad, when)
        self.selected = 1
        self.history = collections.deque(maxlen=int(PLOT_S * read_hz * 1.5))
        self.markers = collections.deque(maxlen=64)

    # -- the loop body -----------------------------------------------------

    def tick(self, now, joint, direction, commands=()):
        self.selected = joint
        for cmd in commands:
            self._command(now, cmd)
        if not direction:
            self.latched = False
        refusal = self.jog_refusal()
        if direction and refusal is None and not self.latched:
            self._jog(now, joint, direction)
            return
        if self.jogging:
            self._end_jog(now)
        if direction and refusal:
            self._say(now, 'JOG REFUSED: %s' % refusal)
        self._sample(now)
        self._health(now)

    def jog_refusal(self):
        """Why jogging is not allowed right now, or None."""
        if self.jog_block:
            return self.jog_block
        if self.released:
            return ('joint %s is OFF - press H twice to switch it on first'
                    % ', '.join(str(j) for j in sorted(self.released)))
        if self.error not in (0, None):
            return 'the arm reports error %r' % (self.error,)
        return None

    def fault(self, exc):
        """An exception escaped tick(). Stop jogging until the key lifts."""
        now = self.clock()
        self.jogging = False
        self.latched = True
        self._say(now, 'ERROR from the arm: %s' % exc)
        self._event(now, 'fault %s' % exc, self.selected)

    def _say(self, now, text, bad=True):
        """A message for the status line, shown for STATUS_S."""
        self.status = (text, bad, now)

    # -- commands ----------------------------------------------------------

    def _command(self, now, cmd):
        kind = cmd[0]
        if kind in ('release', 'focus'):
            if self.jogging:
                self._end_jog(now)
            j = cmd[1]
            try:
                if kind == 'release':
                    self.mc.release_servo(j)
                else:
                    self.mc.focus_servo(j)
            except Exception as exc:                  # noqa: BLE001
                # The servo's state is unknown, so count it as OFF: that
                # blocks jogging, which is the conservative mistake.
                self.released.add(j)
                self._say(now, '%s joint %d FAILED: %s' % (kind, j, exc))
                self._event(now, '%s_failed' % kind, j)
                return
            if kind == 'release':
                self.released.add(j)
            else:
                self.released.discard(j)
            self.rebase_at = now + SETTLE_S
            self._say(now, 'joint %d switched %s'
                      % (j, 'OFF' if kind == 'release' else 'ON'), bad=False)
            self._event(now, kind, j)
        elif kind == 'baseline':
            self.rebase_at = now
        elif kind == 'mark':
            self.markers.append((now, cmd[1]))
            self._event(now, cmd[1], self.selected)

    # -- jogging -----------------------------------------------------------

    def _jog(self, now, joint, direction):
        if not self.jogging:
            # A fresh pose, never a remembered one: something may have moved
            # a joint since the last jog, and the command carries all six.
            angles = six(self.mc.get_angles())
            if angles is None:
                self.latched = True
                self._say(now, 'could not read the pose, so did not jog - '
                               'lift the key and try again')
                return
            self.target = angles
            self.jogging = True
            self.last_write = None
            self.status = ('', False, 0.0)
            self._event(now, 'jog_start', joint)
        if self.last_write is not None and \
                now - self.last_write < self.write_period:
            return
        dt = (self.write_period if self.last_write is None
              else min(now - self.last_write, 4 * self.write_period))
        lo, hi = self.limits[joint - 1]
        self.target[joint - 1], self.at_limit = clamp_step(
            self.target[joint - 1], direction * self.degps * dt, lo, hi)
        try:
            self.mc.send_angles(list(self.target), self.speed)
        except Exception as exc:                      # noqa: BLE001
            self._end_jog(now)
            self.latched = True
            self._say(now, 'send_angles refused: %s' % exc)
            return
        self.last_write = now
        self.sent += 1

    def _end_jog(self, now):
        self.jogging = False
        self.last_write = None
        self.rebase_at = now + SETTLE_S
        self._event(now, 'jog_end', self.selected)

    # -- reading -----------------------------------------------------------

    def settling(self, now):
        return self.rebase_at is not None and now < self.rebase_at

    def _sample(self, now):
        if now < self.next_read:
            return
        self.next_read = now + self.read_period
        t0 = self.clock()
        try:
            angles = six(self.mc.get_angles())
            counts = six(self.mc.get_encoders())
        except Exception as exc:                      # noqa: BLE001
            angles = counts = None
            self._say(now, 'read failed: %s' % exc)
        ms = (self.clock() - t0) * 1e3
        if angles is None or counts is None:
            self.misses += 1
            return
        counts = [int(c) for c in counts]
        self.samples += 1
        self.last = (now, angles, counts, ms)
        if self.baseline is None or (self.rebase_at is not None
                                     and now >= self.rebase_at):
            self.baseline = list(counts)
            self.lo, self.hi = list(counts), list(counts)
            self.rebase_at = None
            # Older samples were relative to a pose the joint has left, and
            # would set the plot's scale for the next 20 s.
            self.history.clear()
            self._event(now, 'baseline', self.selected)
        elif not self.settling(now):
            self.lo = [min(a, b) for a, b in zip(self.lo, counts)]
            self.hi = [max(a, b) for a, b in zip(self.hi, counts)]
        self.history.append((now, counts))
        if self.log:
            self.log.row(now, '', self.selected, angles, counts, ms)

    def _health(self, now):
        if now < self.next_health:
            return
        self.next_health = now + HEALTH_EVERY
        err = self.mc.get_error_information()
        if not isinstance(err, int) or err < 0:
            return            # a failed read (pymycobot gives -1), not an error
        if err != self.error:
            self._event(now, 'error %r' % (err,), self.selected)
        self.error = err

    def _event(self, now, event, joint):
        if self.log:
            self.log.row(now, event, joint)

    # -- for the window ----------------------------------------------------

    def snapshot(self, now):
        """Everything the window draws, copied, so it never shares state."""
        recent = [t for t, _ in self.history if t >= now - 2.0]
        return {
            'last': self.last, 'baseline': self.baseline,
            'lo': self.lo, 'hi': self.hi,
            'released': set(self.released), 'jogging': self.jogging,
            'settling': self.settling(now), 'error': self.error,
            'samples': self.samples, 'misses': self.misses,
            'rate': len(recent) / 2.0, 'sent': self.sent,
            'at_limit': self.at_limit,
            'status': self.status if now - self.status[2] < STATUS_S
            else ('', False, 0.0),
            'refusal': self.jog_refusal(),
            'history': list(self.history), 'markers': list(self.markers),
        }


class Link:
    """The only state the window thread and the arm thread share."""

    def __init__(self):
        self.lock = threading.Lock()
        self.joint = 1
        self.direction = 0
        self.stamp = 0.0
        self.commands = []
        self.snapshot = None
        self.running = True


def worker(bench, link, clock=time.monotonic):
    """The arm thread. Owns every pymycobot call while the window is up."""
    last_snap = 0.0
    while True:
        with link.lock:
            if not link.running:
                return
            joint, direction, stamp = link.joint, link.direction, link.stamp
            commands, link.commands = link.commands, []
        now = clock()
        if now - stamp > HEARTBEAT_S:
            direction = 0     # the window has stopped talking: stop jogging
        try:
            bench.tick(now, joint, direction, commands)
        except Exception as exc:                      # noqa: BLE001
            bench.fault(exc)
        if now - last_snap >= 0.05:
            last_snap = now
            snap = bench.snapshot(now)
            with link.lock:
                link.snapshot = snap
        time.sleep(0.004)


# -- the window ---------------------------------------------------------------

def run_window(link, panel, info, warn, alarm, clock=time.monotonic):
    """The Tk window. Posts intentions to the link; draws its snapshots."""
    import tkinter as tk

    root = tk.Tk()
    root.title('myCobot bench')
    root.configure(bg=BG)
    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    root.geometry('%dx%d+0+0' % (min(1280, sw), min(820, sh - 40)))
    try:
        root.attributes('-zoomed', True)   # fill the screen, for the video
    except tk.TclError:
        pass

    mono = 'DejaVu Sans Mono'
    big, mid, small = (mono, 20), (mono, 14), (mono, 12)

    def label(parent, font, fg=FG, **kw):
        return tk.Label(parent, font=font, fg=fg, bg=BG, anchor='w',
                        justify='left', **kw)

    label(root, mid, BLUE,
          text='myCobot BENCH - reads the arm itself over its internal '
               'serial. Not the station.').pack(fill='x', padx=12, pady=(8, 0))
    status = label(root, mid)
    status.pack(fill='x', padx=12)
    label(root, small, DIM, text=info).pack(fill='x', padx=12)

    table = tk.Frame(root, bg=BG)
    table.pack(fill='x', padx=12, pady=6)
    heads = ('', 'joint', 'angle deg', 'count', 'change', '~deg',
             'spread', 'torque')
    for c, h in enumerate(heads):
        label(table, small, DIM, text=h).grid(row=0, column=c, sticky='w',
                                              padx=(0, 22))
    cells = [[label(table, big) for _ in heads] for _ in range(6)]
    for r, row in enumerate(cells):
        for c, cell in enumerate(row):
            cell.grid(row=r + 1, column=c, sticky='w', padx=(0, 22))

    plot_title = label(root, small, DIM)
    plot_title.pack(fill='x', padx=12)
    canvas = tk.Canvas(root, bg='#0e0e12', highlightthickness=0, height=220)
    canvas.pack(fill='both', expand=True, padx=12, pady=4)

    prompt = label(root, big, wraplength=sw - 40)
    prompt.pack(fill='x', padx=12, pady=4)
    label(root, small, DIM,
          text='1-6 pick joint    hold LEFT/RIGHT (or A/D) jog it    '
               'R R joint OFF    H H joint ON    B new baseline\n'
               'M magnet ON mark    N magnet OFF mark    Q quit    '
               'The power switch is the only real stop.'
          ).pack(fill='x', padx=12, pady=(0, 8))

    keys = KeyFilter()

    def keyname(event):
        k = event.keysym
        return k.lower() if len(k) == 1 else k

    def released_now():
        with link.lock:
            snap = link.snapshot
        return snap['released'] if snap else set()

    def on_press(event):
        k = keyname(event)
        if keys.press(k, clock()):
            panel.press(k, clock(), released_now())

    def on_release(event):
        keys.release(keyname(event), clock())

    def on_close():
        panel.request_quit(clock(), released_now())

    root.bind('<KeyPress>', on_press)
    root.bind('<KeyRelease>', on_release)
    root.protocol('WM_DELETE_WINDOW', on_close)

    def focused():
        try:
            return root.focus_get() is not None
        except (KeyError, tk.TclError):
            return False

    def poll():
        now = clock()
        for k in keys.poll(now):
            panel.release(k)
        if not focused():
            keys.clear()
            panel.lose_focus()
        panel.expire(now)
        with link.lock:
            link.joint = panel.joint
            link.direction = panel.direction()
            link.stamp = now
            link.commands.extend(panel.commands)
        panel.commands = []
        if panel.quit:
            root.quit()
            return
        root.after(20, poll)

    def colour_for(n):
        if n >= alarm:
            return RED
        if n >= warn:
            return AMBER
        return FG

    def draw():
        with link.lock:
            snap = link.snapshot
        now = clock()
        if snap:
            draw_table(snap)
            draw_plot(snap, now)
            draw_status(snap)
        prompt.configure(text=panel.prompt, fg=panel.prompt_colour)
        root.after(100, draw)

    def draw_status(snap):
        if snap['jogging']:
            text, fg = ('JOGGING joint %d - readout frozen until you let go'
                        % panel.joint), BLUE
            if snap['at_limit']:
                text, fg = 'AT THE JOG LIMIT for joint %d' % panel.joint, AMBER
        elif snap['status'][0]:
            text, bad, _ = snap['status']
            fg = RED if bad else AMBER
        elif snap['refusal']:
            text, fg = 'JOG OFF: %s' % snap['refusal'], AMBER
        elif snap['settling']:
            text, fg = 'settling - new baseline in a moment', DIM
        else:
            text, fg = 'ready', GREEN
        if not focused():
            text, fg = 'WINDOW NOT FOCUSED - click it; keys go elsewhere', AMBER
        text += '    %.0f samples/s   %d missed   error %r' % (
            snap['rate'], snap['misses'], snap['error'])
        status.configure(text=text, fg=fg)

    def draw_table(snap):
        last, base = snap['last'], snap['baseline']
        for i in range(6):
            j = i + 1
            row = cells[i]
            row[0].configure(text='>' if j == panel.joint else ' ', fg=BLUE)
            row[1].configure(text='J%d' % j)
            off = j in snap['released']
            row[7].configure(text='OFF' if off else 'on',
                             fg=RED if off else DIM)
            if not last or not base:
                for c in range(2, 7):
                    row[c].configure(text='--', fg=DIM)
                continue
            _, angles, counts, _ = last
            stale = DIM if snap['jogging'] else FG
            row[2].configure(text='%8.2f' % angles[i], fg=stale)
            row[3].configure(text='%5d' % counts[i], fg=stale)
            if snap['settling'] or snap['jogging']:
                for c in (4, 5, 6):
                    row[c].configure(text='...', fg=DIM)
                continue
            d = counts[i] - base[i]
            spread = snap['hi'][i] - snap['lo'][i]
            row[4].configure(text='%+5d' % d, fg=colour_for(abs(d)))
            row[5].configure(text='%+6.2f' % (d * 360.0 / COUNTS_PER_REV),
                             fg=colour_for(abs(d)))
            row[6].configure(text='%4d' % spread, fg=colour_for(spread))

    def draw_plot(snap, now):
        j = panel.joint
        plot_title.configure(
            text='J%d: encoder count minus baseline, last %.0f s.   '
                 'red line = M (magnet on)   green line = N (magnet off)'
                 % (j, PLOT_S))
        canvas.delete('all')
        w, h = canvas.winfo_width(), canvas.winfo_height()
        base = snap['baseline']
        if not base or w < 10:
            return
        t0 = now - PLOT_S
        pts = [(t, c[j - 1] - base[j - 1]) for t, c in snap['history']
               if t >= t0]
        span = max([warn * 2] + [abs(v) * 1.2 for _, v in pts])
        mid_y = h / 2.0

        def y(v):
            return mid_y - v / span * (mid_y - 12)

        for v, fg, dash in ((0, DIM, None), (warn, AMBER, (3, 4)),
                            (-warn, AMBER, (3, 4))):
            canvas.create_line(0, y(v), w, y(v), fill=fg, dash=dash)
        canvas.create_text(6, 4, anchor='nw', fill=DIM, font=small,
                           text='+%.0f' % span)
        canvas.create_text(6, h - 4, anchor='sw', fill=DIM, font=small,
                           text='-%.0f' % span)
        for t, what in snap['markers']:
            if t >= t0:
                x = (t - t0) / PLOT_S * w
                fg = RED if what == 'magnet_on' else GREEN
                canvas.create_line(x, 0, x, h, fill=fg, width=2)
                canvas.create_text(x + 3, 4, anchor='nw', fill=fg,
                                   font=small,
                                   text='M' if what == 'magnet_on' else 'N')
        if len(pts) >= 2:
            line = []
            for t, v in pts:
                line += [(t - t0) / PLOT_S * w, y(v)]
            canvas.create_line(*line, fill=BLUE, width=2)

    def on_signal(*_):
        panel.quit = True

    signal.signal(signal.SIGINT, on_signal)
    root.after(200, root.focus_force)
    root.after(20, poll)
    root.after(100, draw)
    try:
        root.mainloop()
    finally:
        root.destroy()


# -- startup ------------------------------------------------------------------

def port_holders(device):
    """Return the command lines of other processes holding `device` open."""
    real = os.path.realpath(device)
    found = []
    for pid in os.listdir('/proc'):
        if not pid.isdigit() or int(pid) == os.getpid():
            continue
        try:
            fds = os.listdir('/proc/%s/fd' % pid)
        except OSError:
            continue
        for fd in fds:
            try:
                if os.readlink('/proc/%s/fd/%s' % (pid, fd)) == real:
                    with open('/proc/%s/cmdline' % pid, 'rb') as f:
                        cmd = f.read().replace(b'\0', b' ').decode(
                            'utf-8', 'replace').strip()
                    found.append('pid %s: %s' % (pid, cmd))
                    break
            except OSError:
                continue
    return found


def preflight(mc):
    """Return a reason jogging must stay off, or None. Never exits: reading
    is still worth doing on an arm that should not be commanded."""
    checks = (
        ('is_power_on', 1, 'the arm reports no power'),
        ('is_all_servo_enable', 1, 'not all six servos report enabled'),
        ('is_controller_connected', 1, 'the board is not answering'),
    )
    for name, want, complaint in checks:
        got = getattr(mc, name)()
        print('  %-26s %r' % (name + '()', got))
        if got != want:
            return complaint
    err = mc.get_error_information()
    print('  %-26s %r' % ('get_error_information()', err))
    if err not in (0, None):
        return 'error code %r (1-6 joint limit, 16-19 collision)' % (err,)
    return None


def read_limits(mc):
    """The firmware's own limits, with a margin. None if unreadable."""
    limits = []
    for j in range(1, 7):
        lo, hi = mc.get_joint_min_angle(j), mc.get_joint_max_angle(j)
        if not isinstance(lo, (int, float)) or not isinstance(hi, (int, float)) \
                or lo >= hi:
            print('  joint%d limits unreadable (%r, %r)' % (j, lo, hi))
            return None
        limits.append((lo + LIMIT_MARGIN, hi - LIMIT_MARGIN))
        print('  joint%d  jog range %.1f .. %.1f deg  (firmware %.1f .. %.1f)'
              % (j, lo + LIMIT_MARGIN, hi - LIMIT_MARGIN, lo, hi))
    return limits


def open_log(args):
    """Open the CSV next to this script, i.e. on the USB stick."""
    if args.no_log:
        return None
    where = args.log_dir
    if not where:
        script = os.path.abspath(globals().get('__file__', '') or '')
        if not os.path.isfile(script):
            print('  not logging: run piped, so there is no stick to log to. '
                  'Pass --log-dir.')
            return None
        where = os.path.dirname(script)
    # The Jetson has no network and so no NTP; its clock read 2024-06-17 on
    # 2026-09-30. The name orders runs, it does not date them.
    stem = os.path.join(where, time.strftime('bench_%Y%m%d_%H%M%S'))
    path, n = stem + '.csv', 1
    while os.path.exists(path):
        path, n = '%s_%d.csv' % (stem, n), n + 1
    try:
        return Log(path, time.monotonic())
    except OSError as exc:
        print('  NOT LOGGING: cannot write %s (%s)' % (path, exc))
        return None


def led(mc, colour, enabled):
    """Signal on the Atom. Cosmetic, so it never fails the run."""
    if enabled:
        try:
            mc.set_color(*colour)
        except Exception:                             # noqa: BLE001
            pass


def main(argv=None):
    p = argparse.ArgumentParser(
        description='Live joint readout, jog and joint-off, on the arm itself.')
    p.add_argument('--degps', type=float, default=JOG_DEGPS,
                   help='jog rate (default %.0f, ceiling %.0f deg/s)'
                        % (JOG_DEGPS, MEASURED_DEGPS))
    p.add_argument('--read-hz', type=float, default=READ_HZ)
    p.add_argument('--warn', type=int, default=WARN_COUNTS,
                   help='counts of change shown amber (ESTIMATED default)')
    p.add_argument('--alarm', type=int, default=ALARM_COUNTS,
                   help='counts of change shown red (ESTIMATED default)')
    p.add_argument('--log-dir', help='default: the folder this script is in')
    p.add_argument('--no-log', action='store_true')
    p.add_argument('--no-led', action='store_true')
    p.add_argument('--device', default=DEVICE)
    p.add_argument('--baud', type=int, default=BAUD)
    args = p.parse_args(argv)

    if args.degps > MEASURED_DEGPS:
        sys.exit('REFUSING: %.1f deg/s is above the %.0f deg/s ceiling the '
                 'operator chose (see arm_hardware/mycobot_bridge.py).'
                 % (args.degps, MEASURED_DEGPS))
    if not os.environ.get('DISPLAY'):
        sys.exit('No DISPLAY. Run this from a terminal on the arm\'s own '
                 'desktop (monitor plugged into the arm).')
    if not os.path.exists(args.device):
        sys.exit('No %s here. This runs on the arm\'s own computer, not on '
                 'the station.' % args.device)
    holders = port_holders(args.device)
    if holders:
        sys.exit('REFUSING: %s is already open, and two programs on one '
                 'serial port garble each other:\n  %s\nIf that is the '
                 'relay, end its ssh session on the station.'
                 % (args.device, '\n  '.join(holders)))
    try:
        from pymycobot import MyCobot280
    except ImportError:
        sys.exit('pymycobot is not installed for this interpreter. On the '
                 'arm, use /usr/bin/python3 - pymycobot is installed for it.')

    print('== connecting to %s ==' % args.device)
    mc = MyCobot280(args.device, args.baud)
    time.sleep(0.5)
    print('== preflight ==')
    jog_block = preflight(mc)
    angles = six(mc.get_angles())
    print('  %-26s %s' % ('get_angles()', angles))
    if angles is None:
        sys.exit('Cannot read the pose at all, so there is nothing to show.')
    print('== firmware limits ==')
    limits = read_limits(mc)
    if limits is None and jog_block is None:
        jog_block = 'the firmware joint limits could not be read'
    if jog_block:
        print('\n  JOGGING IS OFF: %s. The readout still works.' % jog_block)

    old_fresh = None
    if jog_block is None:
        old_fresh = mc.get_fresh_mode()
        print('\n== CHANGING A SETTING ON THE ARM ==')
        print('  get_fresh_mode() is %r; setting 1 (latest command wins) '
              'for jogging,' % (old_fresh,))
        print('  as the bridge does on every launch. Put back on exit.')
        mc.set_fresh_mode(1)

    log = open_log(args)
    info = ('logging to %s' % log.path) if log else 'NOT LOGGING'
    print('  ' + info)
    led(mc, (0, 255, 0), not args.no_led)

    bench = Bench(mc, limits, degps=args.degps, read_hz=args.read_hz,
                  log=log, jog_block=jog_block)
    link = Link()
    link.stamp = time.monotonic()
    thread = threading.Thread(target=worker, args=(bench, link), daemon=True)
    thread.start()
    try:
        run_window(link, Panel(), info, args.warn, args.alarm)
    finally:
        with link.lock:
            link.running = False
        thread.join(3.0)
        if thread.is_alive():
            print('The arm thread is stuck in a call; not touching the arm '
                  'further. Fresh mode may still be 1.')
        else:
            if old_fresh is not None:
                try:
                    mc.set_fresh_mode(old_fresh)
                    print('fresh mode put back to %r.' % (old_fresh,))
                except Exception as exc:              # noqa: BLE001
                    print('COULD NOT restore fresh mode (%s).' % exc)
            led(mc, (0, 0, 255), not args.no_led)
        if log:
            log.close()
            print('log: %s  (%d samples, %d missed reads)'
                  % (log.path, bench.samples, bench.misses))
        if bench.released:
            print('WARNING: joint(s) %s were left OFF and are limp.'
                  % ', '.join(str(j) for j in sorted(bench.released)))
    print('Jogged joints hold where they were last commanded.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
