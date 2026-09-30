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
SETTLE_TIMEOUT = 15.0     # give up waiting for the move to finish


def connect(args):
    """Open the arm over serial on the Jetson, or over the relay."""
    if not args.host and not os.path.exists(args.device):
        sys.exit(
            'No %s on this machine, so there is no arm here to move.\n'
            "Either run this on the arm's Jetson:\n"
            "    ssh er@<arm> '/usr/bin/python3 -' < scripts/mycobot_move.py\n"
            'or point it at the relay with --host.' % args.device)
    if args.host:
        from pymycobot import MyCobot280Socket
        mc = MyCobot280Socket(args.host, args.port)
    else:
        from pymycobot import MyCobot280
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


def watch(mc, joint, start, target, args):
    """Sample the joint as fast as the link allows, and report what it did."""
    samples = []
    t0 = time.perf_counter()
    tol = 0.5
    while time.perf_counter() - t0 < SETTLE_TIMEOUT:
        try:
            a = mc.get_angles()
        except Exception:                          # noqa: BLE001 - keep sampling
            continue
        if not a or len(a) != 6:
            continue
        now = time.perf_counter() - t0
        samples.append((now, a[joint - 1]))
        if abs(a[joint - 1] - target) <= tol and now > 0.3:
            break
    return samples


def report(samples, start, target):
    """Turn the samples into the numbers the URDF is still guessing at."""
    if len(samples) < 3:
        print('  too few samples (%d) to say anything' % len(samples))
        return
    moved = [(t, v) for t, v in samples if abs(v - start) > 0.5]
    print('  samples            %d over %.2f s' % (len(samples), samples[-1][0]))
    print('  start -> final     %.2f -> %.2f deg (target %.2f)'
          % (samples[0][1], samples[-1][1], target))
    print('  residual error     %.2f deg' % (samples[-1][1] - target))
    if not moved:
        print('  THE JOINT DID NOT MOVE. The command path is the suspect; the '
              'read path demonstrably works.')
        return
    print('  first motion seen  %.3f s after the command' % moved[0][0])

    rates = []
    for i in range(1, len(samples)):
        dt = samples[i][0] - samples[i - 1][0]
        if dt > 0:
            rates.append(abs(samples[i][1] - samples[i - 1][1]) / dt)
    rates.sort()
    if rates:
        p95 = rates[min(len(rates) - 1, int(len(rates) * 0.95))]
        print('  peak rate          %.1f deg/s  = %.3f rad/s' % (rates[-1], rates[-1] * 0.017453))
        print('  p95 rate           %.1f deg/s  = %.3f rad/s' % (p95, p95 * 0.017453))
        print('  (the URDF guesses joint_velocity = 1.0 rad/s = 57.3 deg/s, '
              'marked ESTIMATED)')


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
    p.add_argument('--device', default='/dev/ttyTHS1')
    p.add_argument('--baud', type=int, default=1000000)
    p.add_argument('--host', help='talk to the relay instead of serial')
    p.add_argument('--port', type=int, default=9000)
    args = p.parse_args(argv)

    speed = min(args.speed, MAX_SPEED)
    if speed != args.speed:
        print('CLAMPED speed %d -> %d (MAX_SPEED)' % (args.speed, speed))

    print('== preflight ==')
    mc = connect(args)
    angles, lo, hi = preflight(mc, args)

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

            other = start if where == 'out' else target
            legs.append((where, watch(mc, args.joint, other, leg_target, args)))
            err = mc.get_error_information()
            if err not in (0, None):
                led(mc, args, (255, 0, 0))
                sys.exit('\nSTOPPING: error code %r after the %s leg. 1-6 is a '
                         'joint limit, 16-19 a collision.' % (err, where))
            if args.sweep > 1 or where == 'out':
                time.sleep(args.pause)

    led(mc, args, (0, 0, 255))
    for where, samples in legs:
        print('\n== what it did: %s ==' % where)
        report(samples, samples[0][1] if samples else start,
               target if where == 'out' else start)

    err = mc.get_error_information()
    print('\n  error after all    %r%s'
          % (err, '' if err in (0, None) else '   <-- STOP'))
    print('  Atom is BLUE - finished, holding position, servos never released.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
