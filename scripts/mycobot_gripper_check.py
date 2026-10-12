#!/usr/bin/env python3
"""
Drive ONLY the gripper through a fixed, timed sequence, for a person to watch.

    python3 scripts/mycobot_gripper_check.py --host 192.168.50.2

Through the relay (scripts/jetson_relay.py), which takes ONE client: close the
station first. It needs pymycobot 4.0.7's MyCobot280Socket (gripper_type
4 = flexible), so run it with the venv the bridge uses:
~/.venvs/mycobot/bin/python.

WHY IT EXISTS (2026-10-12, docs/gripper-handoff.md). On the arm the station's
gripper commands reached the arm and were acknowledged within ~4 ms, yet the
operator saw a "decently large delay" before the gripper moved, and value 1
("closed") left it partly open. Its position cannot be read back (it answers
251 or 255), so only a person watching can say when it moves and how far.
This sends one command at a time with long pauses, and prints when each went
out, so what was seen can be matched to what was sent.

WHAT IT MOVES: the gripper's jaws, and nothing else. No joint is commanded:
the only calls are get/set_gripper_value, set_gripper_state and set_color.
test_mycobot_gripper_check.py holds that.

THE ARM ANNOUNCES ITSELF, as scripts/mycobot_move.py does: the Atom LED
blinks red through the countdown, turns green as each command goes out and
amber while the step is watched, and blue when the sequence is finished.
"""
import argparse
import sys
import time

GRIPPER_TYPE = 4          # pymycobot 4.0.7: flexible gripper
WATCH_S = 5.0             # each step is watched this long
COUNTDOWN_S = 3

# (label, what to watch for, call). Calls are (method, args).
STEPS = [
    ('OPEN, speed 100', 'how long until it starts to open, and is it fully open?',
     [('set_gripper_value', (100, 100, GRIPPER_TYPE))]),
    ('CLOSE, speed 100', 'how long until it starts to close, and is it FULLY closed?',
     [('set_gripper_value', (0, 100, GRIPPER_TYPE))]),
    ('OPEN, speed 50 (the station uses 50)', 'slower than step 1?',
     [('set_gripper_value', (100, 50, GRIPPER_TYPE))]),
    ('CLOSE, speed 50', 'slower than step 2? fully closed?',
     [('set_gripper_value', (0, 50, GRIPPER_TYPE))]),
    ('OPEN as Elephant opens it: set_gripper_state open', 'fully open?',
     [('set_gripper_state', (0, 100, GRIPPER_TYPE))]),
    ('CLOSE as Elephant closes it: set_gripper_state close', 'further closed than step 2?',
     [('set_gripper_state', (1, 100, GRIPPER_TYPE))]),
    ('OPEN again, speed 100', '(reset for the stream)',
     [('set_gripper_value', (100, 100, GRIPPER_TYPE))]),
    ('CLOSE as the station streams it: 100 to 0 in steps of 10, every 0.24 s, speed 50',
     'does it follow, or wait until the stream ends?',
     [('set_gripper_value', (v, 50, GRIPPER_TYPE)) for v in range(90, -1, -10)]),
]
STREAM_GAP_S = 0.24       # what the bridge produced on 2026-10-12


def led(arm, rgb, enabled):
    if enabled:
        try:
            arm.set_color(*rgb)
        except Exception:                          # noqa: BLE001 - cosmetic
            pass


def run(arm, steps=STEPS, watch_s=WATCH_S, countdown_s=COUNTDOWN_S,
        sleep=time.sleep, now=time.monotonic, out=print, use_led=True):
    """Run the sequence on `arm`. Returns [(t, label, call, reply)]."""
    record = []
    out('Gripper check: %d steps, %.0f s each. ONLY the gripper moves.'
        % (len(steps), watch_s))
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
            for k, (method, args) in enumerate(calls):
                if k:
                    sleep(STREAM_GAP_S)
                t = now() - t0
                reply = getattr(arm, method)(*args)
                record.append((t, label, (method, args), reply))
                out('  +%6.2f s  %s%s -> %r' % (t, method, args, reply))
            led(arm, (255, 160, 0), use_led)
            sleep(watch_s)
            try:
                value = arm.get_gripper_value(GRIPPER_TYPE)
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
    a = p.parse_args(argv)
    try:
        from pymycobot import MyCobot280Socket
    except ImportError:
        sys.exit('pymycobot is missing: run with ~/.venvs/mycobot/bin/python')
    arm = MyCobot280Socket(a.host, a.port)
    time.sleep(0.5)
    run(arm, use_led=not a.no_led)


if __name__ == '__main__':
    main()
