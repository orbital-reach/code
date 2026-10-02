#!/usr/bin/env python3
"""
Does the arm answer set_encoders_drag (opcode 0x3E)? Asked without moving it.

    ~/.venvs/mycobot/bin/python scripts/mycobot_drag_probe.py

Through the relay, like every station-side script. Then look in the relay's
output for a `return datas` line whose fourth byte is 0x3e.

WHY. Elephant's drag-teaching demo replays motion with
set_encoders_drag(encoders, speeds), which gives every joint its OWN speed in
encoder steps per second (docs/mycobot-hardware.md section 10). Teleop's
send_angles gives all six one speed, which the servos turn into at least
~25 deg/s and then a stop - the "servos cannot go slow" finding in
docs/mycobot-teleop-investigation.md. Per-joint speeds might get under that
floor. But scripts/jetson_relay.py waits up to 0.5 s for an answer to every
command, so if the board never answers 0x3E, streaming it through the relay
tops out near 2 Hz until the relay learns not to wait. That is what this
asks, first.

WHY NOTHING SHOULD MOVE. The target it sends is the arm's own encoder
reading, taken a moment before, at 100 steps/s (~9 deg/s) per joint. It
refuses to send at all unless those encoders agree with get_angles() to
within REFUSE_DEG, so a bad read cannot become a target somewhere else. It
reads the encoders again a second later and prints the change.

Elephant's own source marks set_encoders_drag "TODO 22-5-19 need test".
"""
import os
import sys
import time

STEP_DEG = 360.0 / 4096.0
REFUSE_DEG = 3.0
PROBE_SPEED = 100          # encoder steps/s, ~9 deg/s, for every joint


def main():
    from pymycobot import MyCobot280Socket
    host = os.environ.get('MYCOBOT_HOST', '192.168.0.184')
    port = int(os.environ.get('MYCOBOT_PORT', 9000))
    mc = MyCobot280Socket(host, port)
    time.sleep(0.5)
    ang = mc.get_angles()
    enc = mc.get_encoders()
    spd = mc.get_servo_speeds()
    print('angles       %s' % ang)
    print('encoders     %s' % enc)
    print('servo speeds %s' % spd)
    if not (isinstance(enc, list) and len(enc) == 6
            and isinstance(ang, list) and len(ang) == 6):
        sys.exit('a read failed - nothing sent')
    derived = [(e - 2048) * STEP_DEG for e in enc]
    worst = max(abs(d - a) for d, a in zip(derived, ang))
    print('from encoders %s  largest disagreement %.2f deg'
          % ([round(d, 2) for d in derived], worst))
    if worst > REFUSE_DEG:
        sys.exit('encoders and angles disagree by %.2f deg - nothing sent' % worst)
    time.sleep(0.3)
    t0 = time.monotonic()
    r = mc.set_encoders_drag(enc, [PROBE_SPEED] * 6)
    print('set_encoders_drag returned %r after %.3f s' % (r, time.monotonic() - t0))
    time.sleep(0.3)
    t0 = time.monotonic()
    after = mc.get_angles()
    print('the next get_angles took %.3f s: %s' % (time.monotonic() - t0, after))
    time.sleep(1.0)
    enc2 = mc.get_encoders()
    if isinstance(enc2, list) and len(enc2) == 6:
        print('encoders a second later %s  change %s'
              % (enc2, [b - a for a, b in zip(enc, enc2)]))
    return 0


if __name__ == '__main__':
    sys.exit(main())
