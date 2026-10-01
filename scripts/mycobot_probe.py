#!/usr/bin/env python3
"""
Read the myCobot 280 and time it, without ever commanding motion.

Every measurement in docs/mycobot-hardware.md section 6 came from this
script. It exists rather than living in a doc because two of the numbers it
prints had already been guessed wrong in this repo's prose - section 8 of
docs/raspberry-pi.md claimed "roughly 25 Hz with a ~40 ms round trip" and the
link turned out to be four times faster on both axes. Numbers in prose go
stale silently; a script can be re-run.

    python3 scripts/mycobot_probe.py check      # proof of life, no timing
    python3 scripts/mycobot_probe.py latency    # per-call round trip
    python3 scripts/mycobot_probe.py rate       # sustained and paced read rate
    python3 scripts/mycobot_probe.py watch      # stream angles, for RViz comparison

TWO TRANSPORTS, one script. On the arm's own Jetson the servo bus is an
internal UART with no external USB path, so there it talks serial directly:

    ssh er@$MYCOBOT_HOST '/usr/bin/python3 -' < scripts/mycobot_probe.py -- latency

From the station host it talks to the vendor's TCP relay instead, reading
MYCOBOT_HOST and MYCOBOT_PORT from the environment. Those live in
~/.config/arm_station/ros.env beside ROS_DOMAIN_ID, which scripts/station_env.sh
already exports - see docs/mycobot-hardware.md section 2.

NOTHING HERE COMMANDS MOTION, and that is enforced rather than intended:
test_mycobot_probe_never_moves_the_arm in src/arm_teleop/test/ greps this file
for every pymycobot call that could move a servo and fails if one appears. The
arm's joint limits and its conventions were both wrong in this repo before the
hardware arrived (see the lim_table comment in mycobot_280_macro.xacro), so the
tool that checks such things has to be the one you can run with the arm on a
bench, unbolted, with nobody's hand near it.

set_color IS sent by `check`, deliberately. It proves a command traverses the
whole path - host, network, Jetson, internal serial, Atom - with no mechanical
risk whatsoever. Pass --no-led to suppress even that.
"""
import argparse
import math
import os
import statistics
import sys
import time

# Every call this script is allowed to make. The test asserts that nothing
# outside this set appears, so adding a getter means adding it here too.
READ_ONLY_CALLS = (
    'get_angles', 'get_coords', 'get_radians', 'is_moving', 'is_power_on',
    'is_controller_connected', 'is_all_servo_enable', 'get_error_information',
    'get_basic_version', 'get_system_version', 'get_fresh_mode',
    'get_joint_min_angle', 'get_joint_max_angle', 'get_servo_voltages',
)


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
    """
    Open the arm, over serial or over the relay.

    pymycobot is imported lazily so this module can be imported for testing on
    a host where it is not installed - which is every host but the Jetson right
    now, because rosdep has no key for it.
    """
    if args.serial:
        if not os.path.exists(args.serial):
            sys.exit(
                'No %s on this machine.\n'
                "Run this on the arm's Jetson, or drop --serial to use the "
                'relay at $MYCOBOT_HOST.' % args.serial)
        MyCobot280 = import_pymycobot('MyCobot280')
        mc = MyCobot280(args.serial, args.baud)
    else:
        host = args.host or os.environ.get('MYCOBOT_HOST')
        port = args.port or int(os.environ.get('MYCOBOT_PORT', 9000))
        if not host:
            sys.exit(
                'No arm address. Either pass --serial /dev/ttyTHS1 (on the '
                "arm's Jetson) or set MYCOBOT_HOST, which belongs in "
                '~/.config/arm_station/ros.env - see docs/mycobot-hardware.md '
                'section 2.'
            )
        MyCobot280Socket = import_pymycobot('MyCobot280Socket')
        try:
            mc = MyCobot280Socket(host, port)
        except ConnectionRefusedError:
            sys.exit(
                'Nothing is listening on %s:%d.\n'
                'The relay is almost certainly not running. Start it, in '
                'another terminal:\n'
                "    ssh er@%s '/usr/bin/python3 -' < scripts/jetson_relay.py\n"
                'It writes nothing to the arm and Ctrl-C stops it. See '
                'docs/mycobot-hardware.md section 4.' % (host, port, host))
        except OSError as exc:
            sys.exit(
                'Cannot reach %s:%d - %s.\n'
                'Check the cable and `ping %s` first. The address comes from '
                'MYCOBOT_HOST in ~/.config/arm_station/ros.env, and it depends '
                'on a DHCP reservation that can only be verified in the '
                'router.' % (host, port, exc, host))
    time.sleep(args.settle)
    return mc


def _call(mc, name, *a):
    """Call a getter, returning (value, milliseconds, ok)."""
    fn = getattr(mc, name, None)
    if fn is None:
        return None, 0.0, False
    t0 = time.perf_counter()
    try:
        v = fn(*a)
    except Exception as exc:                       # noqa: BLE001 - report, never raise
        return '%s: %s' % (type(exc).__name__, exc), (time.perf_counter() - t0) * 1e3, False
    dt = (time.perf_counter() - t0) * 1e3
    # pymycobot signals a reply it could not parse as -1 or None rather than
    # raising, so a "successful" call still has to be inspected.
    return v, dt, not (v is None or v == -1 or v == [])


def cmd_check(mc, args):
    """Proof of life. The first thing to run, and the only one that writes."""
    print('== state ==')
    for name in ('is_power_on', 'is_controller_connected', 'is_all_servo_enable',
                 'get_error_information', 'get_fresh_mode'):
        v, _, ok = _call(mc, name)
        print('  %-26s %r%s' % (name + '()', v, '' if ok else '   <-- no usable reply'))

    print('== versions ==')
    for name in ('get_basic_version', 'get_system_version'):
        v, _, _ = _call(mc, name)
        print('  %-26s %r' % (name + '()', v))

    print('== angles (deg) ==')
    for i in range(args.samples):
        v, _, _ = _call(mc, 'get_angles')
        print('  read %-3d %s' % (i, v))
        time.sleep(0.2)

    print("== firmware joint limits vs the URDF's lim_table ==")
    for j in range(1, 7):
        lo, _, _ = _call(mc, 'get_joint_min_angle', j)
        hi, _, _ = _call(mc, 'get_joint_max_angle', j)
        print('  joint%d  %8s .. %-8s deg' % (j, lo, hi))
        time.sleep(0.05)

    v, _, ok = _call(mc, 'get_servo_voltages')
    if ok:
        print('== servo voltages ==\n  %s V' % v)
        print('  (the 280 has two servo sizes; J1-J3 near 12 V and J4-J6 near 7 V '
              'is healthy, not a fault)')

    if args.no_led:
        print('== LED skipped (--no-led) ==')
    else:
        # The one write. An LED, chosen because it proves the whole path with
        # no mechanical consequence.
        try:
            mc.set_color(0, 255, 0)
            print('== LED ==')
            print('  set_color(0,255,0) sent - the Atom should now be GREEN.')
            print('  If it did not change, the reply path works and the command '
                  'path does not, which is a real finding.')
        except Exception as exc:                   # noqa: BLE001
            print('== LED ==\n  set_color failed: %s: %s' % (type(exc).__name__, exc))

    print('\nNothing was commanded to move.')


def _summarise(label, lat, bad, n):
    lat = sorted(lat)
    q = lambda p: lat[min(len(lat) - 1, int(len(lat) * p))]        # noqa: E731
    print('  %-24s n=%-4d p50 %6.2f  p95 %6.2f  p99 %6.2f  max %7.2f ms  '
          'mean %6.2f  bad %d'
          % (label, n, q(.50), q(.95), q(.99), lat[-1], statistics.mean(lat), bad))


def cmd_latency(mc, args):
    """Per-call round trip. The number that shapes the driver architecture."""
    print('== per-call round trip ==')
    for name, n in (('get_angles', args.samples),
                    ('get_coords', max(20, args.samples // 2)),
                    ('is_moving', max(20, args.samples // 2)),
                    ('get_error_information', max(20, args.samples // 2)),
                    ('is_all_servo_enable', max(10, args.samples // 4))):
        lat, bad = [], 0
        for _ in range(n):
            _, dt, ok = _call(mc, name)
            lat.append(dt)
            bad += (not ok)
        _summarise(name + '()', lat, bad, n)
    print("\n  A blocking call longer than the controllers' period (10 ms at\n"
          '  update_rate: 100) cannot sit inside the controller_manager cycle.\n'
          '  That is the architecture question, not the network.')


def cmd_rate(mc, args):
    """Sustained and paced read rate."""
    print('== sustained get_angles(), %.0f s, as fast as the link allows ==' % args.seconds)
    n = bad = 0
    t0 = time.time()
    while time.time() - t0 < args.seconds:
        _, _, ok = _call(mc, 'get_angles')
        bad += (not ok)
        n += 1
    el = time.time() - t0
    print('  %d reads in %.2f s -> %.1f Hz   (%d bad = %.1f%%)'
          % (n, el, n / el, bad, 100.0 * bad / max(n, 1)))

    print('\n== paced ==')
    for hz in (25, 30, 50):
        period, late, bad2 = 1.0 / hz, 0, 0
        ticks = max(10, int(hz * args.seconds / 2))
        start = time.perf_counter()
        for i in range(ticks):
            target = start + i * period
            now = time.perf_counter()
            if now < target:
                time.sleep(target - now)
            elif now - target > period:
                late += 1
            _, _, ok = _call(mc, 'get_angles')
            bad2 += (not ok)
        print('  target %2d Hz -> achieved %5.1f Hz   late %d/%d   bad %d'
              % (hz, ticks / (time.perf_counter() - start), late, ticks, bad2))

    print('\n== all-zero frames ==')
    zeros = 0
    for _ in range(args.samples):
        v, _, _ = _call(mc, 'get_angles')
        if isinstance(v, list) and len(v) >= 3 and v[0] == v[1] == v[2] == 0.0:
            zeros += 1
    print("  %d of %d. The vendor's own listen_real.py skips these; copy the guard\n"
          '  even when the count is zero.' % (zeros, args.samples))


def cmd_watch(mc, args):
    """
    Stream angles in both units, for comparing a hand-posed arm against RViz.

    This is the convention check of plan section 4: release the servos, pose
    the arm by hand, and see whether deg2rad(get_angles()) puts the model where
    the metal is. It does NOT release the servos for you - that makes the arm
    limp and it DROPS, which is a decision for whoever is standing there.
    """
    print('# hypothesis: q_urdf[i] == deg2rad(get_angles()[i]), no sign flip, no offset')
    print('# %-44s %s' % ('degrees', 'radians'))
    try:
        while True:
            v, _, ok = _call(mc, 'get_angles')
            if ok and isinstance(v, list):
                deg = '[' + ', '.join('%7.2f' % x for x in v) + ']'
                rad = '[' + ', '.join('%6.3f' % (x * math.pi / 180.0) for x in v) + ']'
                print('  %-44s %s' % (deg, rad))
            else:
                print('  %-44s (no usable reply)' % (v,))
            time.sleep(args.interval)
    except KeyboardInterrupt:
        print('\nstopped')


def main(argv=None):
    """Parse arguments, open the arm and run the requested mode."""
    p = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    p.add_argument('--serial', metavar='DEV',
                   help='talk serial directly, e.g. /dev/ttyTHS1 (only on the Jetson)')
    p.add_argument('--baud', type=int, default=1000000)
    p.add_argument('--host', help='relay host; default $MYCOBOT_HOST')
    p.add_argument('--port', type=int, help='relay port; default $MYCOBOT_PORT or 9000')
    p.add_argument('--settle', type=float, default=0.5,
                   help='seconds to wait after opening before the first call')
    p.add_argument('--samples', type=int, default=200)
    p.add_argument('--seconds', type=float, default=5.0)
    p.add_argument('--interval', type=float, default=0.5, help='watch: seconds between reads')
    p.add_argument('--no-led', action='store_true', help='check: do not send set_color')
    p.add_argument('mode', choices=('check', 'latency', 'rate', 'watch'))
    args = p.parse_args(argv)

    mc = connect(args)
    {'check': cmd_check, 'latency': cmd_latency, 'rate': cmd_rate,
     'watch': cmd_watch}[args.mode](mc, args)
    return 0


if __name__ == '__main__':
    sys.exit(main())
