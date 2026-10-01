#!/usr/bin/env python3
"""
Move ONE joint of the myCobot 280 a small amount, slowly, and time it.

Separate from scripts/mycobot_probe.py on purpose. The probe has a test
asserting it cannot move a servo, so that it can be run with an unbolted arm
and nobody's hand near it. This one moves the arm, so it is its own file with
its own opt-in and its own caps, and it announces itself before it starts.

    # from the OptiPlex, piped to the arm's Jetson - no relay needed
    ssh er@192.168.0.184 '/usr/bin/python3 - --joint 6 --degrees 10' < scripts/mycobot_move.py

    # or through the relay, if it is up
    python3 scripts/mycobot_move.py --host 192.168.0.184 --joint 6 --degrees 10

THE ARM ANNOUNCES ITSELF, BECAUSE YOU ARE WATCHING THE ARM
----------------------------------------------------------
A countdown printed to a terminal is no use to somebody looking at the robot.
So the Atom LED on the arm carries it too: it **blinks red** through the
countdown, goes **solid green** the instant a leg of motion is commanded, and
**blue** when the script is finished and the arm is holding position. Pass
--no-led to suppress that; the terminal countdown stays either way.

--sweep is the other half of the same problem. A single small step is hard to
see. `--sweep 3` goes out, comes back, three times, which is the same travel
per leg but far easier to watch - and it ends where it started, which is its
own small safety property. It also measures the rate in both directions.

WHY JOINT 6 IS THE DEFAULT
--------------------------
It spins the bare output flange. Its servo is one of the small 7 V group, it
carries no gravity load worth the name, and with no gripper fitted there is
almost nothing on the end of it to swing. It is the smallest real motion this
arm can make.

Joint 1 is the next mildest - its axis is vertical, so it lifts nothing. Joints
2, 3 and 4 are the ones that swing the arm's mass out horizontally; they are
where reach, tipping and collisions come from. Work outwards in that order.

WHAT THIS WILL NOT DO
---------------------
- It will not move more than MAX_DEGREES in one command, or faster than
  MAX_SPEED, whatever you pass. Both are clamped, loudly.
- It will not move a joint outside the FIRMWARE's own limits, with a margin.
  Those limits were read off this arm; they are tighter than the vendor's spec
  sheet on four of six joints.
- It will not start if the arm reports an error, unpowered servos, or a pose
  it cannot read.
- It moves ONE joint. The other five keep the angles they already had.

THE STOP, AND WHAT IT COSTS
---------------------------
`release_all_servos()` and `power_off()` are NOT an emergency stop. They make
the arm limp, so a raised arm DROPS. The real stop is the power switch, and
everybody at the bench should know the arm falls when it is hit. With a bare
flange on a 1030 g arm that is survivable, which is a reason to do this bare.

Ctrl-C during the move stops this script but does NOT stop the arm - the
command is already in the servo controller. It will finish its move.
"""
import argparse
import os
import sys
import time

MAX_DEGREES = 30.0        # per command, whatever is asked for
MAX_SPEED = 50            # pymycobot speed is 0-100, units undocumented
LIMIT_MARGIN = 5.0        # degrees to stay clear of the firmware's own stops
SETTLE_TIMEOUT = 8.0      # give up waiting for the move to finish

# MEASURED 2026-09-30, and the first run got all three of these wrong.
#
# ARRIVE_TOLERANCE was 0.5 deg, which this arm never reaches: it parks
# 0.68-0.97 deg short of target, same sign, every leg, both directions. So
# every leg ran the full timeout instead of stopping when done, and the
# samples were nine parts stationary tail to one part motion - which is why
# the p95 rate came out as 0.0 deg/s on a joint that had visibly moved.
ARRIVE_TOLERANCE = 1.5    # degrees; must exceed the arm's steady-state error
STILL_FOR = 0.35          # seconds of no change that also counts as arrived
STILL_BAND = 0.15         # degrees; movement smaller than this is noise

# A single garbled frame divided by a small dt produced "845.1 deg/s =
# 14.750 rad/s" on one leg. Nothing on this arm moves at 845 deg/s, so a rate
# above this is a bad sample and is dropped - and counted, so the drop is
# visible rather than silent.
RATE_SANITY = 200.0       # deg/s
FIRST_MOVE_BAND = 0.30    # degrees of change that counts as "it started"

# A 25 deg move lasting ~1.3 s sampled at 2.6-11 Hz yields 3-15 points, and
# differentiating that produced 180.6 deg/s and a 60.0 deg/s "median" from two
# samples. Below this count the differences are not reported at all.
MIN_SAMPLES_FOR_RATE = 25

# A ramp point is only as good as the number of reads inside it. MEASURED: a
# 5 deg and a 10 deg move BOTH took ~0.60 s at speed 20, which cannot be true
# of t = t_dead + theta/omega - doubling the amplitude cost nothing. With reads
# 200-400 ms apart, a 0.6 s move is resolved to plus or minus one read, so both
# points were really "whenever the second read landed". Their residuals were
# +/-0.11 to 0.14 s against +/-0.03 for the 20 and 30 deg points. Points with
# fewer than this many samples are reported but EXCLUDED from the fit.
MIN_RAMP_SAMPLES = 4

# MEASURED: the stillness test fired while the joint was still moving, because
# reads 100-400 ms apart can return the same value twice running. That let legs
# terminate early - one 30 deg leg stopped 1.40 deg short in 1.28 s where the
# same motion elsewhere took 1.68-1.74 s - and produced a speed table whose
# rate went 17.5 -> 57.3 -> 47.2 -> 32.9 deg/s as speed rose. So stillness only
# counts as ARRIVAL if the joint is actually near its target; otherwise keep
# waiting. And a leg that still ends short is excluded rather than fitted.
ARRIVE_NEAR = 2.5        # degrees; stillness further out than this is not arrival

# ABSOLUTE, not fractional, because the undershoot is a FIXED offset. MEASURED
# across every leg today: legs that arrived fell 0.77-1.06 deg short regardless
# of amplitude; legs that stopped early fell 1.40-1.49 deg short. 1.2 deg
# separates them. A fractional threshold cannot: 9.23/10 = 0.923 is a good
# 10 deg leg while 28.60/30 = 0.953 is a bad 30 deg one, so any fraction that
# rejects the second also rejects the first.
MAX_SHORTFALL = 1.2      # degrees short of commanded before a leg is unusable


def import_pymycobot(name):
    """
    Import one pymycobot class, or say how to get it. Not a traceback.

    Ubuntu 24.04 is PEP 668 marked, so `pip install pymycobot` refuses on this
    box and the package lives in a venv instead. Running these scripts with a
    bare `python3` therefore dies on ModuleNotFoundError from three frames
    down, which tells the operator nothing. See docs/mycobot-hardware.md
    section 3.
    """
    try:
        import pymycobot
    except ImportError:
        sys.exit(
            'pymycobot is not installed for this interpreter, so nothing was '
            'commanded.\n'
            'On the station host it lives in a venv, because Ubuntu 24.04 is '
            'PEP 668 marked and refuses a plain pip install:\n'
            '    ~/.venvs/mycobot/bin/python %s\n'
            "On the arm's own Jetson it is already installed system-wide, so "
            'plain python3 is correct there.' % ' '.join(sys.argv))
    return getattr(pymycobot, name)


def connect(args):
    """Open the arm over serial on the Jetson, or over the relay.

    The relay address falls back to MYCOBOT_HOST/MYCOBOT_PORT, exactly as
    mycobot_probe.py resolves it. The two scripts disagreed about this until
    2026-09-30: the probe read the environment and this one did not, so the
    address in ~/.config/arm_station/ros.env worked for reads and silently did
    not for moves. A transport that resolves differently per script is a trap,
    and it is worse here than in the probe, because this is the script that
    makes the arm move.
    """
    host = args.host or os.environ.get('MYCOBOT_HOST')
    port = args.port or int(os.environ.get('MYCOBOT_PORT', 9000))
    if not host and not os.path.exists(args.device):
        sys.exit(
            'No %s on this machine, and no relay address, so there is no arm '
            'here to move.\n'
            "Either run this on the arm's Jetson:\n"
            "    ssh er@<arm> '/usr/bin/python3 -' < scripts/mycobot_move.py\n"
            'or point it at the relay with --host, or set MYCOBOT_HOST in '
            '~/.config/arm_station/ros.env.' % args.device)
    if host:
        MyCobot280Socket = import_pymycobot('MyCobot280Socket')
        try:
            mc = MyCobot280Socket(host, port)
        except ConnectionRefusedError:
            sys.exit(
                'Nothing is listening on %s:%d, so nothing was commanded.\n'
                'The relay is almost certainly not running. Start it, in '
                'another terminal:\n'
                "    ssh er@%s '/usr/bin/python3 -' < scripts/jetson_relay.py\n"
                'It writes nothing to the arm and Ctrl-C stops it. See '
                'docs/mycobot-hardware.md section 4.' % (host, port, host))
        except OSError as exc:
            sys.exit(
                'Cannot reach %s:%d - %s. Nothing was commanded.\n'
                'Check the cable and `ping %s` first. The address comes from '
                'MYCOBOT_HOST in ~/.config/arm_station/ros.env, and it depends '
                'on a DHCP reservation that can only be verified in the '
                'router.' % (host, port, exc, host))
    else:
        MyCobot280 = import_pymycobot('MyCobot280')
        mc = MyCobot280(args.device, args.baud)
    time.sleep(0.5)
    return mc


def preflight(mc, args):
    """Refuse to move unless the arm says it is healthy, and say why."""
    checks = [
        ('is_power_on', 1, 'the arm reports no power'),
        ('is_all_servo_enable', 1, 'not all six servos are enabled'),
        ('is_controller_connected', 1, 'the basic board is not answering'),
    ]
    for name, want, complaint in checks:
        got = getattr(mc, name)()
        print('  %-26s %r' % (name + '()', got))
        if got != want:
            sys.exit('REFUSING TO MOVE: %s.' % complaint)

    err = mc.get_error_information()
    print('  %-26s %r' % ('get_error_information()', err))
    if err not in (0, None):
        sys.exit(
            'REFUSING TO MOVE: error code %r. 1-6 is a joint limit exceeded, '
            '16-19 a collision. Clear it before commanding anything.' % err)

    angles = mc.get_angles()
    print('  %-26s %s' % ('get_angles()', angles))
    if not angles or len(angles) != 6:
        sys.exit('REFUSING TO MOVE: cannot read a full six-joint pose.')

    lo = mc.get_joint_min_angle(args.joint)
    hi = mc.get_joint_max_angle(args.joint)
    print('  joint%d firmware limits    %.1f .. %.1f deg' % (args.joint, lo, hi))
    return angles, lo, hi


def plan(angles, lo, hi, args):
    """Work out the target, clamping the step and the limits. Print it all."""
    delta = args.degrees
    if abs(delta) > MAX_DEGREES:
        delta = MAX_DEGREES if delta > 0 else -MAX_DEGREES
        print('  CLAMPED step %.1f -> %.1f deg (MAX_DEGREES)' % (args.degrees, delta))

    start = angles[args.joint - 1]
    target = start + delta
    safe_lo, safe_hi = lo + LIMIT_MARGIN, hi - LIMIT_MARGIN
    if target < safe_lo or target > safe_hi:
        target = max(safe_lo, min(safe_hi, target))
        print('  CLAMPED target to %.1f deg (firmware limit %.1f..%.1f, '
              '%.0f deg margin)' % (target, lo, hi, LIMIT_MARGIN))

    if abs(target - start) < 0.5:
        sys.exit('REFUSING TO MOVE: the clamped target is where the joint '
                 'already is. Nothing to do.')
    return start, target


SPEED_USED = [None]       # set by main, printed by report for context


def led(mc, args, colour):
    """
    Signal on the arm itself. Never fails the run.

    The Atom is the only output the person at the bench is actually looking at.
    set_color has no mechanical consequence, so a failure here is cosmetic and
    must not abort a move that is otherwise fine.
    """
    if args.no_led:
        return
    try:
        mc.set_color(*colour)
    except Exception:                              # noqa: BLE001 - cosmetic
        pass


def watch(mc, joint, target, args):
    """
    Sample the joint until it arrives, counting what went wrong on the way.

    Returns (samples, stats). The stats matter as much as the samples: on the
    second run this loop silently swallowed every failed read with a bare
    `continue`, so 12 samples spread over 1.39 s looked like a slow arm when it
    might equally have been a retrying one. MEASURED: reads run at ~100 Hz
    with the arm stationary and 2.6-11 Hz while it is MOVING, which is the
    single most consequential number found so far - see
    docs/mycobot-hardware.md section 6.

    "Arrived" is within ARRIVE_TOLERANCE of target, or not having moved by more
    than STILL_BAND for STILL_FOR seconds. The second condition is the load
    bearing one: this arm undershoots by up to 1.06 deg and never satisfies the
    first.
    """
    samples = []
    stats = {'attempts': 0, 'raised': 0, 'malformed': 0}
    t0 = time.perf_counter()
    while time.perf_counter() - t0 < SETTLE_TIMEOUT:
        stats['attempts'] += 1
        try:
            a = mc.get_angles()
        except Exception:                          # noqa: BLE001 - keep sampling
            stats['raised'] += 1
            continue
        if not a or len(a) != 6:
            stats['malformed'] += 1
            continue
        now = time.perf_counter() - t0
        samples.append((now, a[joint - 1]))

        if abs(a[joint - 1] - target) <= ARRIVE_TOLERANCE and now > 0.2:
            break

        recent = [v for s, v in samples if s >= now - STILL_FOR]
        still = (len(recent) > 3 and max(recent) - min(recent) < STILL_BAND)
        near = abs(a[joint - 1] - target) <= ARRIVE_NEAR
        if now > 0.5 and still and near:
            break
    return samples, stats


def report(samples, start, target, stats=None):
    """
    Turn the samples into the numbers the URDF is still guessing at.

    `start` must be the joint angle BEFORE the command, not the first sample -
    the first sample lands well into the motion, and passing it here is what
    made the first run print "start -> final -8.26 -> 8.61" for a leg that
    began at -15.64.
    """
    if len(samples) < 3:
        print('  too few samples (%d) to say anything' % len(samples))
        return
    print('  samples            %d over %.2f s' % (len(samples), samples[-1][0]))
    print('  start -> final     %.2f -> %.2f deg (target %.2f)'
          % (start, samples[-1][1], target))
    print('  residual error     %+.2f deg' % (samples[-1][1] - target))

    moved = [(s, v) for s, v in samples if abs(v - start) > STILL_BAND]
    if not moved:
        print('  THE JOINT DID NOT MOVE. The command path is the suspect; the '
              'read path demonstrably works.')
        return
    print('  first motion seen  %.3f s after the command  (resolved only to '
          'one read - see the read rate below)' % moved[0][0])

    # The AVERAGE rate over the whole command, from two timestamps. This is
    # the only velocity number here that does not depend on sample density,
    # and it is a LOWER BOUND on the peak because it includes dead time and
    # the acceleration ramp.
    travel = abs(samples[-1][1] - start)
    span = samples[-1][0]
    print('  travel / total     %.2f deg in %.2f s  = %.1f deg/s  = %.3f rad/s'
          % (travel, span, travel / span, travel / span * 0.017453))
    print('                     ^ LOWER BOUND: includes dead time and ramp')

    print('  read rate here     %.1f Hz over %d samples (%.0f ms apart)'
          % (len(samples) / span, len(samples), 1000.0 * span / len(samples)))
    if stats:
        bad = stats['raised'] + stats['malformed']
        print('  read attempts      %d, of which %d raised and %d malformed%s'
              % (stats['attempts'], stats['raised'], stats['malformed'],
                 '' if not bad else '   <-- the slow sampling is RETRIES'))

    if len(samples) < MIN_SAMPLES_FOR_RATE:
        print('  NOT differentiating %d samples - too sparse to be meaningful.'
              % len(samples))
        print('  Use --ramp to get velocity from timing instead of from '
              'differences.')
        return

    rates, dropped = [], 0
    for i in range(1, len(samples)):
        dt = samples[i][0] - samples[i - 1][0]
        if dt <= 0:
            continue
        r = abs(samples[i][1] - samples[i - 1][1]) / dt
        if r > RATE_SANITY:
            dropped += 1                   # one garbled frame, not a servo
            continue
        rates.append(r)
    moving = sorted(r for r in rates if r > 1.0)
    if moving:
        med = moving[len(moving) // 2]
        print('  median rate        %.1f deg/s  = %.3f rad/s   (%d differences)'
              % (med, med * 0.017453, len(moving)))
    if dropped:
        print('  dropped            %d sample(s) above %.0f deg/s as garbled'
              % (dropped, RATE_SANITY))
    print('  (URDF guesses joint_velocity = 1.0 rad/s. This was speed %s of '
          '100 - do NOT extrapolate.)' % SPEED_USED[0])


def fit_line(xs, ys):
    """
    Least squares y = a + b*x, by hand. Returns (a, b).

    No numpy: this runs on the arm's Jetson under whatever Python the vendor
    image has, and the fit is two sums.
    """
    n = float(len(xs))
    mx = sum(xs) / n
    my = sum(ys) / n
    denom = sum((x - mx) ** 2 for x in xs)
    if denom == 0:
        return my, 0.0
    b = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / denom
    return my - b * mx, b


def latency(mc, angles, lo, hi, args):
    """
    Measure command-to-first-motion precisely, which is the teleop number.

    An earlier version of this docstring claimed the arm is idle until motion
    starts, so reads would run at ~100 Hz and dead time would resolve to ~10 ms.
    **That was FALSIFIED by the first run**: the idle read rate came out at
    1.7-8.6 Hz, median 3.6, and by the time the first read returned the joint
    had already travelled 7-13 deg of a 20 deg command. The figure it produced -
    556 ms "dead time" - was really "time until my first successful read", and
    it overstated the problem badly.

    So this now measures three separate things instead of conflating them:

    - how long `send_angles` itself blocks, which was never separated out and
      sits inside every previous "dead time" number;
    - time to `is_moving()` going true, polled instead of `get_angles()`
      because it costs 2 ms against 9 ms stationary, so it resolves finer;
    - the travel already completed at first detection, which back-corrects the
      raw figure using a known rate.
    """
    joint = args.joint
    home = angles[joint - 1]
    amp = args.degrees if abs(args.degrees) <= MAX_DEGREES else MAX_DEGREES
    deads, rates, corrections, sends, cleans, misses = [], [], [], [], [], 0
    overlaps = []
    print('== latency: %d reps, joint %d, +/-%.1f deg at speed %d =='
          % (args.reps, joint, abs(amp), SPEED_USED[0]))
    print('  back-correction assumes %.1f deg/s (--rate-degps)' % args.rate_degps)
    print('  rep   send    to moving   poll rate   already   corrected')
    for i in range(args.reps):
        target = home + (amp if i % 2 == 0 else 0.0)
        if not (lo + LIMIT_MARGIN <= target <= hi - LIMIT_MARGIN):
            print('  target outside the limit margin; stopping')
            break
        try:
            here = mc.get_angles()
            base = here[joint - 1]
        except Exception:                          # noqa: BLE001
            misses += 1
            continue

        command = list(angles)
        command[joint - 1] = target
        led(mc, args, (0, 255, 0))
        sends.append(0.0)         # replaced below; keeps indices aligned

        # Time the SEND on its own. Every previous "dead time" included it
        # without saying so.
        t0 = time.perf_counter()
        mc.send_angles(command, SPEED_USED[0])
        t_send = time.perf_counter() - t0
        sends[-1] = t_send

        # Poll is_moving(), not get_angles(): 2 ms against 9 ms stationary, so
        # it resolves the start of motion several times finer.
        t_flag, n_polls = None, 0
        while time.perf_counter() - t0 < SETTLE_TIMEOUT:
            n_polls += 1
            try:
                if mc.is_moving():
                    t_flag = time.perf_counter() - t0
                    break
            except Exception:                      # noqa: BLE001
                pass
        # and read the position once, to see how much was missed
        try:
            a = mc.get_angles()
            moved = abs(a[joint - 1] - base) if a and len(a) == 6 else float('nan')
        except Exception:                          # noqa: BLE001
            moved = float('nan')
        led(mc, args, (0, 0, 0))

        if t_flag is None:
            misses += 1
            print('  %3d   is_moving() never went true within %.0f s'
                  % (i, SETTLE_TIMEOUT))
            _s, _st = watch(mc, joint, target, args)
            time.sleep(args.pause)
            continue

        poll_hz = n_polls / t_flag if t_flag > 0 else float('nan')
        corrected = t_flag - (moved / args.rate_degps if moved == moved else 0.0)
        deads.append(t_flag)
        rates.append(poll_hz)
        corrections.append(corrected)
        # A rep where the joint had NOT moved at detection needs no
        # correction, so it measures the dead time directly. Those are the
        # only reps that carry real information - see the note in the report.
        if moved == moved and moved < FIRST_MOVE_BAND:
            cleans.append(t_flag)
        elif corrected < 0.0:
            # IMPOSSIBLE, and it means something specific. MEASURED in fresh
            # mode 0: two reps showed 18.19 deg travelled within 0.51 s, which
            # needs >= 36 deg/s where the ramp says 21 at this speed. The
            # travel was not all caused by THIS command - the sequential queue
            # let the previous move still be running when the next was sent,
            # so `base` was read mid-motion. That is the unbounded-backlog
            # hazard, observed. It does not occur in fresh mode 1.
            overlaps.append((i, moved, t_flag, corrected))
        print('  %3d   %7.3f s   %7.3f s   %7.1f Hz   %6.2f deg   %7.3f s'
              % (i, t_send, t_flag, poll_hz, moved, corrected))
        _s, _st = watch(mc, joint, target, args)   # let it finish before the next
        time.sleep(args.pause)

    print('\n== the three numbers, kept apart ==')
    if not deads:
        print('  nothing measured (%d misses)' % misses)
        return

    def stats_of(xs, label, note=''):
        """Print p50/p90/min/max for one series."""
        xs = sorted(x for x in xs if x == x)
        if not xs:
            print('  %-22s no data' % label)
            return None
        q = xs[min(len(xs) - 1, len(xs) // 2)]
        p90 = xs[min(len(xs) - 1, int(len(xs) * 0.9))]
        print('  %-22s p50 %.3f  p90 %.3f  min %.3f  max %.3f s%s'
              % (label, q, p90, xs[0], xs[-1], note))
        return q

    print('  reps               %d measured, %d missed' % (len(deads), misses))
    t_send = stats_of(sends, 'send_angles() blocks')
    stats_of(deads, 'to is_moving(), ALL')
    good = sorted(r for r in rates if r == r)
    if good:
        print('  poll rate          %.1f Hz median while waiting'
              % good[len(good) // 2])

    # Split by whether the joint had already moved. MEASURED: this comes out
    # BIMODAL - some reps poll at 25-64 Hz and catch onset with 0.00 deg
    # travelled, others poll at 1.8-3.3 Hz and only see the joint after
    # 11.4-11.7 deg. Reporting one median over both hides that completely.
    n_conf = len(deads) - len(cleans)
    print('\n  %d of %d reps caught motion onset directly (nothing travelled '
          'yet).' % (len(cleans), len(deads)))
    if not cleans:
        print('  NONE did, so every figure here rests on the back-correction '
              'and on')
        print('  --rate-degps being right. Treat it as an upper bound only.')
        stats_of(corrections, 'back-corrected')
        return
    t_clean = stats_of(cleans, 'DEAD TIME (clean reps)', '   <-- the measurement')

    if n_conf:
        print('\n  The other %d needed the back-correction, and for those the'
              % n_conf)
        print('  correction is about as large as the result - a 5% error in')
        print('  --rate-degps moves them by tens of ms. They are CONSISTENT')
        print('  with a small dead time, not independent evidence for one.')
        usable = [c for c in corrections if c >= 0.0]
        stats_of(usable, 'back-corrected, usable')
        if len(usable) < len(corrections):
            print('  %d of %d corrections came out NEGATIVE and are excluded '
                  '- see below.' % (len(corrections) - len(usable),
                                    len(corrections)))

    print('\n  An operator notices tens of milliseconds, so %.0f ms is %s.'
          % (1000 * t_clean,
             'fine' if t_clean < 0.06 else
             'noticeable' if t_clean < 0.15 else 'a real problem'))
    if t_send is not None:
        print('  Of that, %.0f ms is send_angles() blocking - OURS to fix, '
              'since a' % (1000 * t_send))
        print('  bridge can send without waiting. %.0f ms is the arm.'
              % (1000 * max(0.0, t_clean - t_send)))
    if overlaps:
        print('\n  COMMAND OVERLAP DETECTED on %d rep(s):' % len(overlaps))
        for i, moved, tf, corr in overlaps:
            print('    rep %2d  %.2f deg travelled in <=%.3f s -> >=%.1f '
                  'deg/s implied' % (i, moved, tf, moved / tf))
        print('  That is faster than this joint goes at this speed, so the')
        print('  travel was not all caused by THIS command: the previous move')
        print('  was still running when the next was sent. In a SEQUENTIAL')
        print('  queue (fresh mode 0) that is the unbounded-backlog hazard,')
        print('  observed directly. Refresh mode replaces the queued command')
        print('  instead, and no overlap was seen there.')

    if n_conf:
        print('\n  UNEXPLAINED: poll responsiveness is ~20x bimodal. '
              'is_moving()')
        print('  sometimes answers in 15-40 ms and sometimes takes 300-550 ms,')
        print('  intermittently, on the same arm in the same run.')


def speed_table(mc, angles, lo, hi, args):
    """
    Run the ramp at several speeds, and print the table the URDF needs.

    The point is to stop extrapolating. `joint_velocity` in the URDF is what
    cartesian_teleop derives its per-tick step ceiling from, so it has to match
    the rate the arm ACHIEVES at the speed teleop actually sends. Measuring one
    speed and scaling to another is the mistake this project keeps making; a
    table means never having to.
    """
    rows = []
    for s in args.speeds:
        s = min(int(s), MAX_SPEED)
        print('\n######## speed %d of 100 ########' % s)
        SPEED_USED[0] = s
        result = ramp(mc, angles, lo, hi, s, args)
        if result:
            rows.append((s,) + result)

    print('\n======== speed table, joint %d ========' % args.joint)
    if not rows:
        print('  no usable fits')
        return
    print('  speed   dead time   rate deg/s   rate rad/s')
    for s, dead, omega in rows:
        print('  %5d   %8.3f s   %10.1f   %10.3f' % (s, dead, omega,
                                                     omega * 0.017453))
    print('\n  The URDF guesses joint_velocity = 1.0 rad/s and marks it')
    print('  ESTIMATED. Set it from the row matching the speed teleop will')
    print('  send, and send only a speed that appears in this table. Guessing')
    print('  HIGH lets teleop command steps the servos cannot follow, which')
    print('  is what the xacro comment warns about.')


def ramp(mc, angles, lo, hi, speed, args):
    """
    Measure velocity by timing several amplitudes, and split out dead time.

    Differentiating positions does not work here: reads run at 2.6-11 Hz while
    the arm moves, so a one second move yields a handful of points and the
    differences are dominated by sampling jitter. Total settle time needs only
    two timestamps.

    Commanding several amplitudes separates the two unknowns. If each move
    takes t = t_dead + theta / omega, then two or more (theta, t) pairs give
    both the fixed overhead - which MEASURED at 0.5-0.6 s is large enough to
    matter to an operator - and the steady rate, without ever differentiating
    a position.
    """
    joint = args.joint
    home = angles[joint - 1]
    pairs = []
    print('== ramp: timing %s amplitudes at speed %d =='
          % (args.ramp, speed))
    for amp in args.ramp:
        target = home + amp
        if not (lo + LIMIT_MARGIN <= target <= hi - LIMIT_MARGIN):
            print('  %5.1f deg  SKIPPED - outside the firmware limit margin' % amp)
            continue
        for leg_target, where in ((target, 'out'), (home, 'back')):
            led(mc, args, (0, 255, 0))
            t0 = time.perf_counter()
            command = list(angles)
            command[joint - 1] = leg_target
            mc.send_angles(command, speed)
            samples, stats = watch(mc, joint, leg_target, args)
            elapsed = time.perf_counter() - t0
            led(mc, args, (0, 0, 0))
            if not samples:
                print('  %5.1f deg %-5s  no samples' % (amp, where))
                continue
            leg_from = home if where == 'out' else target
            travel = abs(samples[-1][1] - leg_from)

            # Take the motion's END from the DATA - the last sample that was
            # still away from the final value - rather than from when we
            # happened to notice it had stopped. That removes the detection
            # latency, which is up to one read, from every timing.
            final = samples[-1][1]
            t_end = next((s for s, v in reversed(samples)
                          if abs(v - final) > STILL_BAND), samples[-1][0])

            why = ''
            if len(samples) < MIN_RAMP_SAMPLES:
                why = 'EXCLUDED: < %d reads, settle time quantised' \
                    % MIN_RAMP_SAMPLES
            elif abs(amp) - travel > MAX_SHORTFALL:
                why = 'EXCLUDED: stopped %.2f deg short (> %.1f), so it did ' \
                    'not arrive' % (abs(amp) - travel, MAX_SHORTFALL)
            if not why:
                pairs.append((travel, t_end))
            print('  %5.1f deg %-5s  %5.2f s (motion ended %5.2f s)   '
                  'travel %5.2f deg   %3d samples (%4.1f Hz)%s'
                  % (amp, where, elapsed, t_end, travel, len(samples),
                     len(samples) / elapsed, '   ' + why if why else ''))
            err = mc.get_error_information()
            if err not in (0, None):
                led(mc, args, (255, 0, 0))
                sys.exit('\nSTOPPING: error code %r during the ramp.' % err)
            time.sleep(args.pause)

    print('\n== the fit ==')
    if len(pairs) < 2:
        print('  need at least two usable amplitudes to separate dead time '
              'from rate; try larger --ramp values, since small ones are '
              'quantised by the read interval')
        return None
    thetas = [p[0] for p in pairs]
    times = [p[1] for p in pairs]
    t_dead, inv_omega = fit_line(thetas, times)
    print('  points             %d usable' % len(pairs))
    print('  dead time          %.3f s   (fixed overhead per command)' % t_dead)
    if inv_omega <= 0:
        print('  slope is not positive - the amplitudes did not separate. '
              'Try a wider --ramp.')
        return None
    omega = 1.0 / inv_omega
    resid = [tt - (t_dead + inv_omega * x) for x, tt in zip(thetas, times)]
    print('  max residual       %.3f s   (one read is %.0f-%.0f ms here)'
          % (max(abs(r) for r in resid), 1000.0 * min(times) / 8,
             1000.0 * max(times) / 3))
    print('  steady rate        %.1f deg/s  = %.3f rad/s   at speed %d of 100'
          % (omega, omega * 0.017453, speed))
    print('  model              t = %.3f + theta / %.1f   seconds, degrees'
          % (t_dead, omega))
    print('\n  The URDF guesses joint_velocity = 1.0 rad/s = 57.3 deg/s and '
          'marks it')
    print('  ESTIMATED. This is ONE joint at ONE speed - use --speeds to '
          'build a')
    print('  table before replacing that number, and remember '
          'cartesian_teleop')
    print('  derives its per-tick step ceiling from it.')
    return t_dead, omega


def main(argv=None):
    """Announce, count down, move one joint, and time it."""
    p = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    p.add_argument('--joint', type=int, default=6, choices=(1, 2, 3, 4, 5, 6),
                   help='1-6; 6 spins the bare flange and is the mildest '
                        '(default %(default)s)')
    p.add_argument('--degrees', type=float, default=10.0,
                   help='relative step, clamped to +/-%d (default %%(default)s)'
                        % MAX_DEGREES)
    p.add_argument('--speed', type=int, default=20,
                   help='0-100, clamped to %d (default %%(default)s)' % MAX_SPEED)
    p.add_argument('--countdown', type=int, default=5,
                   help='seconds of warning before it moves (default %(default)s)')
    p.add_argument('--sweep', type=int, default=1,
                   help='out-and-back cycles; more is easier to WATCH and '
                        'measures both directions (default %(default)s)')
    p.add_argument('--pause', type=float, default=1.0,
                   help='seconds to hold between legs (default %(default)s)')
    p.add_argument('--no-led', action='store_true',
                   help="do not signal on the arm's Atom LED")
    p.add_argument('--ramp', type=float, nargs='+', metavar='DEG',
                   help='measure velocity by TIMING these amplitudes instead '
                        'of sweeping one, e.g. --ramp 10 20 30. Amplitudes '
                        'below ~20 deg are quantised by the read interval and '
                        'get excluded from the fit')
    p.add_argument('--latency', action='store_true',
                   help='measure command-to-first-motion, the number that '
                        'decides how teleop feels. Resolves to ~10 ms because '
                        'reads are fast while the arm is still idle')
    p.add_argument('--rate-degps', type=float, default=21.0,
                   help='deg/s used to back-correct the travel already done '
                        'at first detection. Default is the one trustworthy '
                        'ramp fit, J1 at speed 20 (default %(default)s)')
    p.add_argument('--fresh-mode', type=int, choices=(0, 1), default=None,
                   help='CHANGES A SETTING ON THE ARM. 1 = refresh mode, '
                        'always execute the latest command; 0 = sequential '
                        'queue, the factory default. Omit to leave it alone')
    p.add_argument('--reps', type=int, default=12,
                   help='latency: how many commands to time (default '
                        '%(default)s)')
    p.add_argument('--speeds', type=int, nargs='+', metavar='S',
                   help='repeat --ramp at each of these speeds and print the '
                        'table the URDF needs, e.g. --speeds 10 20 30 50. '
                        'Each is capped at %d' % MAX_SPEED)
    p.add_argument('--device', default='/dev/ttyTHS1')
    p.add_argument('--baud', type=int, default=1000000)
    p.add_argument('--host',
                   help='talk to the relay instead of serial; default $MYCOBOT_HOST')
    p.add_argument('--port', type=int,
                   help='relay port; default $MYCOBOT_PORT or 9000')
    args = p.parse_args(argv)

    speed = min(args.speed, MAX_SPEED)
    SPEED_USED[0] = speed
    if speed != args.speed:
        print('CLAMPED speed %d -> %d (MAX_SPEED)' % (args.speed, speed))

    print('== preflight ==')
    mc = connect(args)
    angles, lo, hi = preflight(mc, args)

    if args.fresh_mode is not None:
        was = None
        try:
            was = mc.get_fresh_mode()
        except Exception:                          # noqa: BLE001
            pass
        print('\n  CHANGING A SETTING ON THE ARM: fresh mode %r -> %d'
              % (was, args.fresh_mode))
        print('  1 = refresh, always run the latest command. 0 = sequential '
              'queue (factory).')
        mc.set_fresh_mode(args.fresh_mode)
        time.sleep(0.2)
        try:
            print('  get_fresh_mode() now %r' % mc.get_fresh_mode())
        except Exception:                          # noqa: BLE001
            pass
        print('  Undo with --fresh-mode %d. NOT known to survive a power '
              'cycle - check before relying on either.' % (was if was in (0, 1) else 0))

    print('\n== the move ==')
    start, target = plan(angles, lo, hi, args)
    print('  joint              %d' % args.joint)
    print('  from -> to         %.2f -> %.2f deg  (%+.2f)'
          % (start, target, target - start))
    print('  speed              %d of 100' % speed)
    print('  sweeps             %d out-and-back (%d legs of motion)'
          % (args.sweep, args.sweep * 2))
    print('  other five joints  unchanged')
    print('  ends at            %.2f deg - where it started' % start)
    print('\n  The power switch is the stop. release_all_servos and power_off')
    print('  make the arm LIMP - a raised arm DROPS. Hand near the switch.')

    for i in range(args.countdown, 0, -1):
        print('  moving in %d...  (the Atom is blinking RED)' % i)
        sys.stdout.flush()
        led(mc, args, (255, 0, 0))
        time.sleep(0.5)
        led(mc, args, (0, 0, 0))
        time.sleep(0.5)

    if args.latency:
        latency(mc, angles, lo, hi, args)
        led(mc, args, (0, 0, 255))
        print('\n  Atom is BLUE - finished, holding position.')
        return 0

    if args.speeds:
        if not args.ramp:
            args.ramp = [10.0, 20.0, 30.0]
        speed_table(mc, angles, lo, hi, args)
        led(mc, args, (0, 0, 255))
        print('\n  Atom is BLUE - finished, holding position, servos never '
              'released.')
        return 0

    if args.ramp:
        ramp(mc, angles, lo, hi, speed, args)
        led(mc, args, (0, 0, 255))
        print('\n  Atom is BLUE - finished, holding position, servos never '
              'released.')
        return 0

    legs = []
    for n in range(args.sweep):
        for leg_target, where in ((target, 'out'), (start, 'back')):
            print('\n  *** MOVING NOW *** sweep %d/%d, %s: %.2f deg  '
                  '(Atom GREEN)' % (n + 1, args.sweep, where, leg_target))
            sys.stdout.flush()
            led(mc, args, (0, 255, 0))

            command = list(angles)
            command[args.joint - 1] = leg_target
            mc.send_angles(command, speed)

            # Read where the joint ACTUALLY is, rather than assuming it is at
            # the angle last commanded. It undershoots by up to 1.06 deg, and
            # assuming otherwise made "first motion seen" read 0.017 s on the
            # return legs - the undershoot being mistaken for movement.
            try:
                here = mc.get_angles()
                leg_start = here[args.joint - 1] if here and len(here) == 6 \
                    else (start if where == 'out' else target)
            except Exception:                      # noqa: BLE001
                leg_start = start if where == 'out' else target
            samples, stats = watch(mc, args.joint, leg_target, args)
            legs.append((where, leg_start, samples, stats))
            err = mc.get_error_information()
            if err not in (0, None):
                led(mc, args, (255, 0, 0))
                sys.exit('\nSTOPPING: error code %r after the %s leg. 1-6 is a '
                         'joint limit, 16-19 a collision.' % (err, where))
            if args.sweep > 1 or where == 'out':
                time.sleep(args.pause)

    led(mc, args, (0, 0, 255))
    for where, leg_start, samples, stats in legs:
        print('\n== what it did: %s ==' % where)
        report(samples, leg_start, target if where == 'out' else start, stats)

    err = mc.get_error_information()
    print('\n  error after all    %r%s'
          % (err, '' if err in (0, None) else '   <-- STOP'))
    print('  Atom is BLUE - finished, holding position, servos never released.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
