#!/usr/bin/env python3
"""
Drive ONLY the gripper through a fixed, timed sequence, for a person to watch.

    python3 scripts/mycobot_gripper_check.py --host 192.168.50.2
    python3 scripts/mycobot_gripper_check.py --host 192.168.50.2 --gripper adaptive

Through the relay (scripts/jetson_relay.py), which takes ONE client: close the
station first. It needs pymycobot 4.0.7's MyCobot280Socket (gripper_type
4 = flexible, 1 = adaptive; --gripper picks, flexible unless told), so run it
with the venv the bridge uses: ~/.venvs/mycobot/bin/python. The adaptive
gripper (D-063) is docs/adaptive-gripper.md.

WHY IT EXISTS (2026-10-12, docs/gripper-handoff.md). On the arm the station's
gripper commands reached the arm and were acknowledged within ~4 ms, yet the
operator saw a "decently large delay" before the gripper moved, and value 1
("closed") left it partly open. Its position cannot be read back (it answers
251 or 255), so only a person watching can say when it moves and how far.
This sends one command at a time with long pauses, and prints when each went
out, so what was seen can be matched to what was sent.

WHAT IT MOVES: the gripper's jaws, and nothing else. No joint is commanded:
the only calls are get/set_gripper_value, set_gripper_state, set_color and
two reads, is_gripper_moving and get_servo_data on servo 7 (the gripper's
id on the adaptive gripper; whether the flexible one answers there is what
the read finds out). test_mycobot_gripper_check.py holds that.

THE ARM TIMES ITSELF (added 2026-10-13). While a step is watched, the
gripper's moving flag is read every POLL_S and each change printed against
the step's first command, so the delay before it moves and how long it
moves are on the arm's own clock, not a person's. Only if the flag answered
a read before the sequence; otherwise the step is just waited out.

THE ARM ANNOUNCES ITSELF, as scripts/mycobot_move.py does: the Atom LED
blinks red through the countdown, turns green as each command goes out and
amber while the step is watched, and blue when the sequence is finished.
"""
import argparse
import sys
import time

GRIPPER_TYPE = 4          # pymycobot 4.0.7: flexible gripper
GRIPPER_TYPES = {'flexible': 4, 'adaptive': 1}   # --gripper, pymycobot 4.0.7's types
WATCH_S = 5.0             # each step is watched this long
COUNTDOWN_S = 3


def steps_for(gripper_type):
    """Return the sequence, every gripper call naming gripper_type.

    Each step is (label, what to watch for, calls); a call is (method, args).
    """
    return [
        ('OPEN, speed 100', 'how long until it starts to open, and is it fully open?',
         [('set_gripper_value', (100, 100, gripper_type))]),
        ('CLOSE, speed 100', 'how long until it starts to close, and is it FULLY closed?',
         [('set_gripper_value', (0, 100, gripper_type))]),
        ('OPEN, speed 50 (the station uses 50)', 'slower than step 1?',
         [('set_gripper_value', (100, 50, gripper_type))]),
        ('CLOSE, speed 50', 'slower than step 2? fully closed?',
         [('set_gripper_value', (0, 50, gripper_type))]),
        ('OPEN as Elephant opens it: set_gripper_state open', 'fully open?',
         [('set_gripper_state', (0, 100, gripper_type))]),
        ('CLOSE as Elephant closes it: set_gripper_state close', 'further closed than step 2?',
         [('set_gripper_state', (1, 100, gripper_type))]),
        ('OPEN again, speed 100', '(reset for the stream)',
         [('set_gripper_value', (100, 100, gripper_type))]),
        ('CLOSE as the station streams it: 100 to 0 in steps of 10, every 0.24 s, speed 50',
         'does it follow, or wait until the stream ends?',
         [('set_gripper_value', (v, 50, gripper_type)) for v in range(90, -1, -10)]),
    ]


STEPS = steps_for(GRIPPER_TYPE)
STREAM_GAP_S = 0.24       # what the bridge produced on 2026-10-12
POLL_S = 0.1              # how often the moving flag is read while watching


def probes_for(gripper_type):
    """Return the read-only checks, the gripper's read naming gripper_type.

    Read once, before anything moves. Servo 7, register 5 is the servo's own
    id and 56 its present position (two bytes), in the register layout
    scripts/mycobot_servo_params.py reads for joints 1-6.
    """
    return [('is_gripper_moving', ()),
            ('get_gripper_value', (gripper_type,)),
            ('get_servo_data', (7, 5)),
            ('get_servo_data', (7, 56, 1))]


PROBES = probes_for(GRIPPER_TYPE)


def probe(arm, now, out, probes=PROBES):
    """Make the read-only checks. True if the moving flag answered, quickly."""
    flag_ok = False
    for method, args in probes:
        t = now()
        try:
            reply = getattr(arm, method)(*args)
        except Exception as exc:                   # noqa: BLE001 - diagnostic
            reply = 'failed: %s' % exc
        took = now() - t
        out('  read %s%s -> %r in %.0f ms' % (method, args, reply, took * 1000))
        if method == 'is_gripper_moving':
            flag_ok = reply in (0, 1) and took < 0.3
    return flag_ok


def watch_flag(arm, watch_s, sleep, now, poll):
    """Wait watch_s; when poll, return [(t, flag)] at each change of the flag."""
    end = now() + watch_s
    changes, last = [], None
    while now() < end:
        if poll:
            t = now()
            try:
                flag = arm.is_gripper_moving()
            except Exception as exc:               # noqa: BLE001 - diagnostic
                flag = 'failed: %s' % exc
            if flag != last:
                changes.append((t, flag))
                last = flag
        sleep(POLL_S)
    return changes


def led(arm, rgb, enabled):
    if enabled:
        try:
            arm.set_color(*rgb)
        except Exception:                          # noqa: BLE001 - cosmetic
            pass


def run(arm, steps=None, watch_s=WATCH_S, countdown_s=COUNTDOWN_S,
        sleep=time.sleep, now=time.monotonic, out=print, use_led=True,
        gripper_type=GRIPPER_TYPE):
    """Run the sequence on `arm`. Returns [(t, label, call, reply)]."""
    steps = steps_for(gripper_type) if steps is None else steps
    record = []
    out('Gripper check: %d steps, %.0f s each, gripper_type %d. ONLY the '
        'gripper moves.' % (len(steps), watch_s, gripper_type))
    poll = probe(arm, now, out, probes_for(gripper_type))
    out('  moving flag %s' % ('answers: timed every %.1f s while watching'
                              % POLL_S if poll else 'does not answer: not timed'))
    for i in range(countdown_s, 0, -1):
        out('  starting in %d...' % i)
        led(arm, (255, 0, 0), use_led)
        sleep(0.5)
        led(arm, (0, 0, 0), use_led)
        sleep(0.5)
    t0 = now()
    try:
        for n, (label, watch, calls) in enumerate(steps, 1):
            out('')
            out('STEP %d at +%.1f s: %s' % (n, now() - t0, label))
            out('  watch: %s' % watch)
            led(arm, (0, 255, 0), use_led)
            first = None
            for k, (method, args) in enumerate(calls):
                if k:
                    sleep(STREAM_GAP_S)
                t = now() - t0
                first = t if first is None else first
                reply = getattr(arm, method)(*args)
                record.append((t, label, (method, args), reply))
                out('  +%6.2f s  %s%s -> %r in %.0f ms'
                    % (t, method, args, reply, (now() - t0 - t) * 1000))
            led(arm, (255, 160, 0), use_led)
            changes = watch_flag(arm, watch_s, sleep, now, poll)
            if changes:
                out('  moving flag, from the first command: %s' % ', '.join(
                    '+%.2f s %r' % (t - t0 - first, flag)
                    for t, flag in changes))
            try:
                value = arm.get_gripper_value(gripper_type)
            except Exception as exc:               # noqa: BLE001 - diagnostic
                value = 'read failed: %s' % exc
            out('  reads back: %r' % (value,))
    finally:
        led(arm, (0, 0, 255), use_led)
    out('')
    out('Done. Say, per step: how long before it moved, and how far it got.')
    return record


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    p.add_argument('--host', required=True)
    p.add_argument('--port', type=int, default=9000)
    p.add_argument('--no-led', action='store_true')
    p.add_argument('--gripper', choices=sorted(GRIPPER_TYPES), default='flexible',
                   help='which gripper is fitted (default flexible)')
    a = p.parse_args(argv)
    try:
        from pymycobot import MyCobot280Socket
    except ImportError:
        sys.exit('pymycobot is missing: run with ~/.venvs/mycobot/bin/python')
    arm = MyCobot280Socket(a.host, a.port)
    time.sleep(0.5)
    run(arm, use_led=not a.no_led, gripper_type=GRIPPER_TYPES[a.gripper])


if __name__ == '__main__':
    main()
