#!/usr/bin/env python3
"""
Read the myCobot's servo settings, and compare them with the factory's.

    ~/.venvs/mycobot/bin/python scripts/mycobot_servo_params.py              # read only
    ~/.venvs/mycobot/bin/python scripts/mycobot_servo_params.py --save s.json
    ~/.venvs/mycobot/bin/python scripts/mycobot_servo_params.py --set 1 23 1  # ONE write

Talks through the relay, like every other station-side script, and sends no
motion command at all.

WHY. On 2026-10-02 every joint was measured stopping 0.2-1.0 deg short of its
command, sagging under gravity, and needing 0.3-1.2 deg of error before it
would move at all (docs/mycobot-teleop-investigation.md). Elephant's own code
showed why that might be a setting rather than the hardware: their factory
test tool checks 22 servo registers per joint against a table and writes the
table back, and their change_pid.py demo ships "high precision" and
"stabilize" presets for the same registers (docs/mycobot-hardware.md
section 10). FACTORY below is that table, from
~/mycobottesttool/mycobot_data.xls on the arm.

WRITING CHANGES THE ARM. A servo register may well persist across power
cycles, and the arm has to be able to go home behaving exactly as it came.
So --set only touches the tuning registers in WRITABLE, prints the value it
found and the exact command that puts it back BEFORE writing, and reads the
register back afterwards. Record the undo in docs/mycobot-hardware.md
section 1 before using it.

Register names are the common serial-servo layout these addresses match
(21 P, 22 D, 23 I, 24 minimum startup force, 26/27 dead zone). That is an
inference from the vendor's demos, not a datasheet.
"""
import argparse
import json
import os
import sys
import time

# address: (name, factory value per joint 1-6), from mycobot_data.xls, and
# the read-only identity rows the factory tool checks.
FACTORY = {
    0: ('firmware major', [3, 3, 3, 3, 3, 3]),
    1: ('firmware minor', [9, 9, 9, 9, 9, 9]),
    3: ('model major', [9, 9, 9, 9, 9, 9]),
    4: ('model minor', [8, 8, 8, 7, 2, 2]),
    5: ('servo id', [1, 2, 3, 4, 5, 6]),
    6: ('', [0] * 6),
    7: ('', [0] * 6),
    8: ('', [1] * 6),
    9: ('', [0] * 6),
    13: ('', [70] * 6),
    14: ('', [125, 125, 125, 90, 90, 90]),
    15: ('', [40] * 6),
    19: ('', [44, 44, 44, 38, 38, 38]),
    20: ('', [47, 47, 47, 38, 38, 38]),
    21: ('P', [15, 32, 32, 25, 25, 25]),
    22: ('D', [20, 8, 8, 25, 25, 25]),
    23: ('I', [0] * 6),
    24: ('min startup force', [0] * 6),
    26: ('dead zone cw', [3] * 6),
    27: ('dead zone ccw', [3] * 6),
    30: ('', [1] * 6),
    34: ('', [20] * 6),
    35: ('', [200] * 6),
    36: ('', [80] * 6),
    38: ('', [200, 200, 200, 1, 1, 1]),
    55: ('', [1] * 6),
    81: ('', [1] * 6),
}
WRITABLE = {21: (0, 100), 22: (0, 100), 23: (0, 10), 24: (0, 50),
            26: (0, 20), 27: (0, 20)}
TRIES = 3


def read(mc, joint, address):
    """One register, retried as the factory tool does; None if it never came."""
    for _ in range(TRIES):
        v = mc.get_servo_data(joint, address)
        if isinstance(v, int) and v >= 0:
            return v
        time.sleep(0.1)
    return None


def read_all(mc, joints):
    """{joint: {address: value}} for every address in FACTORY."""
    return {j: {a: read(mc, j, a) for a in FACTORY} for j in joints}


def print_table(values, joints):
    print('addr  name                ' + ''.join('  joint%d   ' % j for j in joints))
    differ = 0
    for a, (name, factory) in FACTORY.items():
        cells = []
        for j in joints:
            v, f = values[j][a], factory[j - 1]
            mark = ' ' if v == f else '*'
            differ += v != f
            cells.append('%4s %s(%3d) ' % ('?' if v is None else v, mark, f))
        print('%4d  %-18s  %s' % (a, name, ''.join(cells)))
    print('\n(factory value in brackets; * = differs from it): %d differ' % differ)
    return differ


def main():
    p = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    p.add_argument('--host', default=os.environ.get('MYCOBOT_HOST', '192.168.0.184'))
    p.add_argument('--port', type=int, default=int(os.environ.get('MYCOBOT_PORT', 9000)))
    p.add_argument('--joints', type=int, nargs='+', default=[1, 2, 3, 4, 5, 6])
    p.add_argument('--save', help='write the values read to this JSON file')
    p.add_argument('--set', type=int, nargs=3, metavar=('JOINT', 'ADDRESS', 'VALUE'),
                   help='write ONE tuning register, then read it back')
    a = p.parse_args()
    if not all(1 <= j <= 6 for j in a.joints):
        sys.exit('joints are 1-6')
    from pymycobot import MyCobot280Socket
    mc = MyCobot280Socket(a.host, a.port)
    time.sleep(0.5)

    if a.set:
        joint, address, value = a.set
        if not 1 <= joint <= 6 or address not in WRITABLE:
            sys.exit('--set takes joint 1-6 and one of addresses %s'
                     % sorted(WRITABLE))
        lo, hi = WRITABLE[address]
        if not lo <= value <= hi:
            sys.exit('address %d takes %d-%d here' % (address, lo, hi))
        before = read(mc, joint, address)
        if before is None:
            sys.exit('could not read joint%d address %d - not writing' % (joint, address))
        name = FACTORY[address][0]
        print('joint%d address %d (%s): now %d, factory %d'
              % (joint, address, name, before, FACTORY[address][1][joint - 1]))
        print('UNDO: %s --set %d %d %d' % (sys.argv[0], joint, address, before))
        if before == value:
            print('already %d - nothing written' % value)
            return 0
        mc.set_servo_data(joint, address, value)
        time.sleep(0.3)
        after = read(mc, joint, address)
        print('wrote %d, read back %s' % (value, after))
        return 0 if after == value else 1

    values = read_all(mc, a.joints)
    differ = print_table(values, a.joints)
    if a.save:
        with open(a.save, 'w') as f:
            json.dump({'read_at': time.strftime('%Y-%m-%d %H:%M:%S'),
                       'values': {str(j): {str(k): v for k, v in d.items()}
                                  for j, d in values.items()}}, f, indent=1)
        print('saved to %s' % a.save)
    return 0 if differ == 0 else 2


if __name__ == '__main__':
    sys.exit(main())
