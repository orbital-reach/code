#!/usr/bin/env python3
"""
Jog one joint of the myCobot 280 from the keyboard, to find out how it FEELS.

    python3 scripts/mycobot_jog.py            # reads $MYCOBOT_HOST

THIS IS NOT THE TELEOP PATH AND MUST NEVER BECOME IT. The station's rule is
that /joy is the only thing that drives the arm, so that keyboard, on-screen
panel and Arduino stay peers with no private channels. This script deliberately
breaks that rule, outside the ROS graph entirely, for one reason: the question
"can I control this arm with little to no latency" deserves an answer BEFORE
the bridge that would answer it properly gets built. Measuring the thing before
building the thing. See docs/station-contracts.md for the rule it is exempt
from, and docs/station-decisions.md D-020 for the real path.

WHY OPEN LOOP. Reads collapse from ~100 Hz idle to 2.6-11 Hz while the arm is
moving (docs/mycobot-hardware.md section 6), so a loop that read the arm each
tick would stall at exactly the moment the operator is moving it. This script
therefore keeps its own target pose, seeded once from get_angles() at startup,
integrates the held key into it, and never reads while jogging. Health is
checked between jogs instead, when reads are fast again.

WHY REFRESH MODE IS MANDATORY. The factory default get_fresh_mode() == 0 is a
sequential queue: commands execute in the order received, so a stream of them
builds a backlog and the arm falls further behind the operator's hands forever.
Command overlap was observed directly in section 6's data. Mode 1 always
executes the latest command. This script sets it, says so, and puts it back on
exit - its persistence across a power cycle is UNVERIFIED, so nothing should
depend on the value surviving.

WHY THE RATE CEILING IS WHAT IT IS. send_angles' speed argument is 0-100 with
no documented units, and only ONE speed has ever been measured on this arm:
speed 20 moves joint 1 at 0.37-0.40 rad/s, i.e. ~21 deg/s. The repo's rule is
that teleop sends only a speed that has been measured. So the jog rate is
capped at that measured rate and the script refuses to integrate faster than
the servos have been shown to move - otherwise the commanded pose runs away
from the real one and every key release leaves the arm still travelling.

SAFETY, all of it deliberate:
  - holding a key is the deadman; release stops the commanding
  - losing window focus clears every held key, because a KEYUP delivered to
    another window would otherwise leave a key held forever and jog the arm on
    its own. That trap is already written up in keyboard_teleop.py, where the
    consequence was a simulated arm; here it is a real one
  - every target is clamped against the FIRMWARE's own per-joint limits with a
    margin, not against the URDF's
  - ESCAPE, window close and Ctrl-C all stop commanding and restore fresh mode
  - the arm is NOT held by this script after exit: the servos keep whatever
    position they were last commanded to, so it does not slump
"""
import argparse
import os
import sys
import time

# Pygame prints a banner to stdout on import, which corrupts a piped run.
os.environ.setdefault('PYGAME_HIDE_SUPPORT_PROMPT', '1')

import pygame  # noqa: E402 - the environment has to be set first


# The one measured speed on this arm. docs/mycobot-hardware.md section 6:
# joint 1 at speed 20 ran 0.37-0.40 rad/s over seven clean repetitions.
MEASURED_SPEED = 20
MEASURED_DEGPS = 21.0

# Default jog rate, below the measured rate so the commanded pose cannot
# outrun the servos. A commanded pose that runs ahead is the specific failure
# that makes a jog feel like steering a boat: the key is released and the arm
# keeps going, because it is still working through the gap.
JOG_DEGPS = 12.0

LIMIT_MARGIN = 5.0        # degrees clear of the firmware's own stops
# COMMANDS PER SECOND while a key is held.
#
# 25 Hz felt jittery to the operator on 2026-09-30. The first explanation was
# that 12 deg/s at 25 Hz is 0.48 deg per command, under the arm's measured
# 0.77-1.05 deg steady-state error, so each command asked for less than the
# arm was already off by. That explanation is FALSIFIED: --tick-hz 10 gives
# 1.2 deg per command, clear of the error band, and it was still jittery.
#
# The surviving hypothesis is the opposite shape, and it is still a
# HYPOTHESIS. send_angles carries a speed, and speed 20 was measured at
# ~21 deg/s. Asking for 12 deg/s means the arm covers each step FASTER than
# the next command arrives and then waits: at 10 Hz it travels 1.2 deg in
# ~57 ms and sits idle for 43 ms. Move, stop, move, stop. Lowering the tick
# rate makes each hop bigger rather than smoothing anything, which is what
# the operator saw.
#
# If that is right, smoothness needs the commanded step to match what the
# servo really travels in one period - step = measured_degps / tick_hz with
# the jog rate at the commanded speed's measured rate - and getting there for
# any speed other than 20 needs the speed table measured. That is the first
# time the speed table has blocked something concrete rather than being
# merely unmeasured. Testing it means jogging at ~21 deg/s, which is the
# ceiling, so it is deliberately not done casually.
TICK_HZ = 25.0
COUNTDOWN = 5             # seconds of warning before the first command

# The relay sustains ~55 Hz of round trips and accepts ONE client
# (section 6). At 25 Hz of commands this uses under half of that, leaving
# room for the between-jog health reads without ever queueing behind them.
RELAY_CEILING_HZ = 55.0

WINDOW_SIZE = (560, 330)
LINE_HEIGHT = 22

JOINT_KEYS = {
    pygame.K_1: 1, pygame.K_2: 2, pygame.K_3: 3,
    pygame.K_4: 4, pygame.K_5: 5, pygame.K_6: 6,
}
NEG_KEYS = (pygame.K_LEFT, pygame.K_a)
POS_KEYS = (pygame.K_RIGHT, pygame.K_d)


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
    """Open the arm over the relay, or over serial on the Jetson."""
    host = args.host or os.environ.get('MYCOBOT_HOST')
    port = args.port or int(os.environ.get('MYCOBOT_PORT', 9000))
    if not host and not os.path.exists(args.device):
        sys.exit(
            'No %s on this machine, and no relay address, so there is no arm '
            'to jog.\nSet MYCOBOT_HOST in ~/.config/arm_station/ros.env, or '
            'pass --host.' % args.device)
    if host:
        MyCobot280Socket = import_pymycobot('MyCobot280Socket')
        try:
            mc = MyCobot280Socket(host, port)
        except ConnectionRefusedError:
            sys.exit(
                'Nothing is listening on %s:%d, so nothing was commanded.\n'
                'Start the relay in another terminal:\n'
                "    ssh er@%s '/usr/bin/python3 -' < scripts/jetson_relay.py\n"
                'It writes nothing to the arm and Ctrl-C stops it.'
                % (host, port, host))
        except OSError as exc:
            sys.exit('Cannot reach %s:%d - %s. Nothing was commanded.'
                     % (host, port, exc))
    else:
        MyCobot280 = import_pymycobot('MyCobot280')
        mc = MyCobot280(args.device, args.baud)
    time.sleep(0.5)
    return mc


def preflight(mc):
    """
    Refuse to jog unless the arm says it is healthy, and say why.

    Same checks and same wording as mycobot_move.py, because an operator who
    has seen one of these refusals should recognise the other.
    """
    checks = [
        ('is_power_on', 1, 'the arm reports no power'),
        ('is_all_servo_enable', 1, 'not all six servos are enabled'),
        ('is_controller_connected', 1, 'the basic board is not answering'),
    ]
    for name, want, complaint in checks:
        got = getattr(mc, name)()
        print('  %-26s %r' % (name + '()', got))
        if got != want:
            sys.exit('REFUSING TO JOG: %s.' % complaint)

    err = mc.get_error_information()
    print('  %-26s %r' % ('get_error_information()', err))
    if err not in (0, None):
        sys.exit(
            'REFUSING TO JOG: error code %r. 1-6 is a joint limit exceeded, '
            '16-19 a collision. Clear it before commanding anything.' % err)

    angles = mc.get_angles()
    print('  %-26s %s' % ('get_angles()', angles))
    if not angles or len(angles) != 6:
        sys.exit('REFUSING TO JOG: cannot read a full six-joint pose.')
    return [float(a) for a in angles]


def read_limits(mc):
    """Read all six firmware limits once, while reads are still fast."""
    limits = []
    for j in range(1, 7):
        lo = float(mc.get_joint_min_angle(j))
        hi = float(mc.get_joint_max_angle(j))
        limits.append((lo + LIMIT_MARGIN, hi - LIMIT_MARGIN))
        print('  joint%d  jog range %.1f .. %.1f deg  (firmware %.1f .. %.1f)'
              % (j, lo + LIMIT_MARGIN, hi - LIMIT_MARGIN, lo, hi))
    return limits


def led(mc, colour, enabled=True):
    """Signal on the Atom. Cosmetic, so never fails the run."""
    if not enabled:
        return
    try:
        mc.set_color(*colour)
    except Exception:                              # noqa: BLE001 - cosmetic
        pass


def clamp_target(pose, joint, delta, limits):
    """
    Integrate one tick of jog into the target pose, clamped. Return hit-limit.

    Clamping against the firmware's limits rather than the URDF's is
    deliberate: the URDF was looser than the firmware on four of six joints
    until 2026-09-30, and the firmware is the thing that actually stops.
    """
    lo, hi = limits[joint - 1]
    want = pose[joint - 1] + delta
    clamped = max(lo, min(hi, want))
    pose[joint - 1] = clamped
    return clamped != want


def percentile(values, frac):
    """Nearest-rank percentile, so it needs no numpy on the Jetson."""
    if not values:
        return float('nan')
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round(frac * (len(ordered) - 1)))))
    return ordered[idx]


def report(sends, ticks, elapsed, tick_hz=TICK_HZ, degps=JOG_DEGPS):
    """
    Print what the operator just felt, as numbers.

    The point of this script is a subjective judgement, and a subjective
    judgement is worth much more next to the objective one. These are the
    numbers to compare against section 6's 17.2 ms relay round trip.
    """
    print()
    print('== what that felt like, in numbers ==')
    if not sends:
        print('  no commands were sent at all')
        return
    print('  commands sent             %d over %.1f s' % (len(sends), elapsed))
    print('  send_angles() blocking    p50 %.1f ms   p95 %.1f ms   max %.1f ms'
          % (percentile(sends, 0.50) * 1e3,
             percentile(sends, 0.95) * 1e3,
             max(sends) * 1e3))
    if ticks:
        rate = 1.0 / (sum(ticks) / len(ticks))
        print('  achieved command rate     %.1f Hz  (asked for %.0f Hz)'
              % (rate, tick_hz))
        hop = degps / tick_hz
        idle = max(0.0, 1.0 / tick_hz - hop / MEASURED_DEGPS)
        print('  degrees per command       %.2f deg' % hop)
        print('  idle between commands     %.0f ms, if speed %d really runs '
              '%.0f deg/s' % (idle * 1e3, MEASURED_SPEED, MEASURED_DEGPS))
        if idle > 0.02:
            print('  THE ARM FINISHES EACH STEP AND WAITS, which is the')
            print('  leading hypothesis for the jitter. Smooth motion wants')
            print('  the step to match what the servo travels in one period,')
            print('  so a jog rate near %.0f deg/s. UNTESTED above the '
                  'ceiling.' % MEASURED_DEGPS)
        if rate < tick_hz * 0.8:
            print('  THE LOOP DID NOT KEEP UP. The commanded rate is the one')
            print('  that matters for feel, and it fell more than 20% short.')
    print()
    print('  For comparison, from docs/mycobot-hardware.md section 6:')
    print('    relay round trip          17.2 ms p50, 21.5 p95')
    print('    command -> first motion   19-78 ms, median 44')
    print('  So expect roughly 60 ms from key to movement. If it felt worse')
    print('  than that, the extra is in this loop and these numbers say so.')


def draw(screen, font, state):
    """Draw the help and the live state. The operator reads this, not stdout."""
    screen.fill((22, 22, 26))
    lines = [
        'myCobot JOG - this is a bench measurement, not teleop',
        '',
        '1-6     select joint (now: joint %d)' % state['joint'],
        'LEFT/A  jog negative     RIGHT/D  jog positive',
        'ESC     stop and quit',
        '',
        'target  %s' % ' '.join('%6.1f' % a for a in state['pose']),
        'rate    %.0f deg/s at speed %d, %.0f Hz = %.2f deg/command'
        % (state['degps'], state['speed'], state['tick_hz'],
           state['degps'] / state['tick_hz']),
        'sent    %d commands' % state['sent'],
    ]
    if not state['focused']:
        lines += ['', 'WINDOW NOT FOCUSED - keys go elsewhere, jog disabled']
    if state['at_limit']:
        lines += ['', 'AT THE JOG LIMIT for this joint']
    y = 10
    for i, line in enumerate(lines):
        colour = (225, 225, 225)
        if 'NOT FOCUSED' in line:
            colour = (255, 180, 80)
        elif 'AT THE JOG LIMIT' in line:
            colour = (255, 220, 120)
        elif i == 0:
            colour = (140, 200, 255)
        screen.blit(font.render(line, True, colour), (10, y))
        y += LINE_HEIGHT
    pygame.display.flip()


def jog(mc, pose, limits, args):
    """Run the key loop. Returns (send durations, tick gaps, elapsed)."""
    pygame.init()
    screen = pygame.display.set_mode(WINDOW_SIZE)
    pygame.display.set_caption('myCobot JOG')
    font = pygame.font.SysFont('monospace', 15)

    state = {'joint': args.joint, 'pose': pose, 'degps': args.degps,
             'speed': args.speed, 'sent': 0, 'focused': True,
             'at_limit': False, 'tick_hz': args.tick_hz}
    held = set()
    sends, ticks = [], []
    period = 1.0 / args.tick_hz
    last_tick = None
    started = time.monotonic()
    idle_since = started

    while True:
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                return sends, ticks, time.monotonic() - started
            if event.type == pygame.KEYDOWN:
                if event.key == pygame.K_ESCAPE:
                    return sends, ticks, time.monotonic() - started
                if event.key in JOINT_KEYS:
                    state['joint'] = JOINT_KEYS[event.key]
                    state['at_limit'] = False
                elif event.key in NEG_KEYS or event.key in POS_KEYS:
                    held.add(event.key)
            elif event.type == pygame.KEYUP:
                held.discard(event.key)

        # Keys only reach this window while it has focus. A key released while
        # another window had focus delivers its KEYUP there, so without this
        # the key reads as held forever and the arm jogs on its own. The same
        # guard is in keyboard_teleop.py; there it moved a simulated arm.
        state['focused'] = pygame.key.get_focused()
        if not state['focused']:
            held.clear()

        direction = 0
        if any(k in held for k in NEG_KEYS):
            direction -= 1
        if any(k in held for k in POS_KEYS):
            direction += 1

        now = time.monotonic()
        if direction and now - (last_tick or 0) >= period:
            dt = period if last_tick is None else min(now - last_tick, 4 * period)
            delta = direction * args.degps * dt
            state['at_limit'] = clamp_target(pose, state['joint'], delta, limits)
            t0 = time.monotonic()
            mc.send_angles(list(pose), args.speed)
            sends.append(time.monotonic() - t0)
            if last_tick is not None:
                ticks.append(now - last_tick)
            last_tick = now
            state['sent'] += 1
            idle_since = None
        elif not direction:
            last_tick = None
            if idle_since is None:
                idle_since = now
            # Health only while idle: a read mid-jog would stall the loop,
            # because reads collapse to 2.6-11 Hz once the arm is moving.
            elif now - idle_since > args.health_every:
                idle_since = now
                err = mc.get_error_information()
                if err not in (0, None):
                    print('\nARM REPORTS ERROR %r - stopping.' % err)
                    return sends, ticks, time.monotonic() - started

        draw(screen, font, state)
        pygame.time.wait(2)


def main(argv=None):
    """Parse arguments, check the arm, then hand over to the key loop."""
    p = argparse.ArgumentParser(
        description='Jog one joint from the keyboard to feel the latency.')
    p.add_argument('--joint', type=int, choices=range(1, 7), default=1,
                   help='joint selected at startup (default 1, the safest)')
    p.add_argument('--degps', type=float, default=JOG_DEGPS,
                   help='jog rate; refused above the measured %.0f deg/s'
                        % MEASURED_DEGPS)
    p.add_argument('--speed', type=int, default=MEASURED_SPEED,
                   help='send_angles speed; only %d has been measured'
                        % MEASURED_SPEED)
    p.add_argument('--countdown', type=int, default=COUNTDOWN,
                   help='seconds of warning before jogging is live')
    p.add_argument('--tick-hz', type=float, default=TICK_HZ,
                   help='commands per second while a key is held. Below '
                        '%.2f deg per command the arm jitters, because that '
                        'is its own error band (default %.0f)'
                        % (0.77, TICK_HZ))
    p.add_argument('--health-every', type=float, default=2.0,
                   help='seconds of idle before an error check')
    p.add_argument('--no-led', action='store_true')
    p.add_argument('--device', default='/dev/ttyTHS1')
    p.add_argument('--baud', type=int, default=1000000)
    p.add_argument('--host', help='relay address; default $MYCOBOT_HOST')
    p.add_argument('--port', type=int, help='relay port; default $MYCOBOT_PORT')
    args = p.parse_args(argv)

    if args.degps > MEASURED_DEGPS:
        sys.exit(
            'REFUSING: %.1f deg/s is faster than this arm has been measured '
            'moving.\nOnly speed %d is known, at %.0f deg/s on joint 1 '
            '(docs/mycobot-hardware.md section 6). Commanding faster than the '
            'servos can follow makes the target pose run ahead of the real '
            'one, and then releasing the key does not stop the arm.\n'
            'Measure the speed table first, then raise this.'
            % (args.degps, MEASURED_SPEED, MEASURED_DEGPS))
    if args.speed != MEASURED_SPEED:
        print('WARNING: speed %d has never been measured on this arm. The '
              'jog rate ceiling is derived from speed %d and does not apply.'
              % (args.speed, MEASURED_SPEED))
    if args.tick_hz > RELAY_CEILING_HZ / 2:
        print("WARNING: %.0f Hz of commands is over half the relay's measured "
              '%.0f Hz ceiling, leaving little room for anything else.'
              % (args.tick_hz, RELAY_CEILING_HZ))
    per_command = args.degps / args.tick_hz
    print('  %.1f deg/s at %.0f Hz = %.2f deg per command.'
          % (args.degps, args.tick_hz, per_command))
    idle_ms = max(0.0, 1.0 / args.tick_hz
                  - per_command / MEASURED_DEGPS) * 1e3
    if idle_ms > 20.0:
        print('  At speed %d (~%.0f deg/s) the arm covers that in %.0f ms and '
              'then waits %.0f ms.' % (MEASURED_SPEED, MEASURED_DEGPS,
                                       per_command / MEASURED_DEGPS * 1e3,
                                       idle_ms))
        print('  Expect visible hopping. This is a HYPOTHESIS, not a measured')
        print('  cause - see the TICK_HZ comment.')

    print('== connecting ==')
    mc = connect(args)
    print('== preflight ==')
    pose = preflight(mc)
    print('== firmware limits ==')
    limits = read_limits(mc)

    old_fresh = mc.get_fresh_mode()
    print()
    print('== CHANGING A SETTING ON THE ARM ==')
    print('  get_fresh_mode() is %r; setting it to 1 (refresh mode).' % old_fresh)
    print('  Mode 0 is a sequential queue and a jog loop would fall behind')
    print('  your hands forever. It is set back to %r on exit. Whether it'
          % old_fresh)
    print('  survives a power cycle is UNVERIFIED either way.')
    mc.set_fresh_mode(1)

    print()
    print('== the arm is about to become live ==')
    print('  joint %d selected. LEFT/A and RIGHT/D jog it, ESC quits.'
          % args.joint)
    print('  Only the selected joint can move, %.0f deg/s, clamped %.0f deg '
          'clear of the firmware stops.' % (args.degps, LIMIT_MARGIN))
    for n in range(args.countdown, 0, -1):
        print('  %d...' % n)
        led(mc, (255, 0, 0), not args.no_led)
        time.sleep(0.5)
        led(mc, (0, 0, 0), not args.no_led)
        time.sleep(0.5)
    led(mc, (0, 255, 0), not args.no_led)
    print('  LIVE. The window must have focus for keys to reach it.')

    try:
        sends, ticks, elapsed = jog(mc, pose, limits, args)
    except KeyboardInterrupt:
        print('\nCtrl-C - stopping.')
        sends, ticks, elapsed = [], [], 0.0
    finally:
        pygame.quit()
        try:
            mc.set_fresh_mode(old_fresh)
            print('fresh mode put back to %r.' % old_fresh)
        except Exception as exc:                   # noqa: BLE001
            print('COULD NOT restore fresh mode (%s). It is still 1 - set it '
                  'back with mycobot_move.py if that matters.' % exc)
        led(mc, (0, 0, 255), not args.no_led)

    report(sends, ticks, elapsed, args.tick_hz, args.degps)
    print()
    print('The arm holds wherever it was last commanded; it does not slump.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
