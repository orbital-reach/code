#!/usr/bin/env python3
"""
Pair a replacement smart plug with the station, and check the plugs.

Run on the STATION COMPUTER, in a terminal on its desktop, with the station
closed:

    ~/arm_ws/scripts/new_plug_setup.py           # pair a new plug in an old one's place
    ~/arm_ws/scripts/new_plug_setup.py --check   # read every plug; change nothing

The station switches three Matter smart plugs (remote-power.md s15): node 1,
CAMERAS; node 2, REAL ARM (ARM_PLUG_NODE in ros.env); node 3, ROOM LIGHTS
(plug_node in lights.toml). A new plug is paired under the old one's node
number, so nothing else in the station changes. Pairing is s15's recipe:

    chip-tool pairing code-wifi <node> <wifi name> <wifi password> <code> \
        --paa-trust-store-path ~/snap/chip-tool/common/paa-root-certs

over Bluetooth (the station computer's USB adapter), then its start-up
setting: on after a power cut for the cameras' plug (1), off for the arm's
and the lights' (0), as s15 read them on the plugs there. The Wi-Fi name and
password are read from the ESPHome secrets.yaml the lights board uses (same
network), so the teacher types only the plug's 11-digit code.

Every chip-tool run takes the station's chip-tool lock (plug.py's
CHIP_TOOL_LOCK, which pi_wake.sh takes with flock too), and is read through
a pipe: chip-tool prints nothing into a file (s15, "Traps").

The engineering notes: docs/remote-power.md s16.

STATUS (2026-12-08): rehearsed on the dev laptop against a pretend chip-tool
only (src/arm_station/test/test_new_plug_setup.py). NOT YET RUN with a plug.
"""

import argparse
import datetime
import os
from pathlib import Path
import re
import shutil
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import new_arm_setup as common  # noqa: E402
import new_station_setup as station  # noqa: E402

REPO = HERE.parent
CHIP_TOOL = '/snap/bin/chip-tool'
CHIP_HOME = Path('snap') / 'chip-tool' / 'common'
LOCK = Path('.cache') / 'arm_station' / 'chip-tool.lock'
# Where the Wi-Fi name and password are, newest first: lights.toml's own
# `secrets`, then the two boards' copies (led-strips.yaml: "a copy of
# firmware/remote_power/secrets.yaml (same Wi-Fi and passwords)").
SECRETS = ('firmware/led_strips/secrets.yaml', 'firmware/remote_power/secrets.yaml')
PAIR_TIMEOUT_S = 240
DONE_WORDS = 'Device commissioning completed with success'
SUCCESS = 'status = 0x00 (SUCCESS)'
# remote-power.md s15: start-up-on-off 1 on node 1, 0 on nodes 2 and 3.
START_UP = {'CAMERAS': 1}
POWERS = {
    'CAMERAS': "the camera computer, and the cameras' USB hub",
    'REAL ARM': "the arm, its USB strip, and the magnet's power supply",
    'ROOM LIGHTS': "the room lights' 24 V supply, the lights board, and the cooling fans",
}

STEPS = ('check this computer', 'choose the plug', 'pair the new plug',
         'what it does after a power cut', 'check it')

_ANSI = re.compile(r'\x1b\[[0-9;]*m')


def read_secrets(path):
    """Return {key: value} from an ESPHome secrets.yaml's simple key: value lines."""
    found = {}
    try:
        text = Path(path).read_text(encoding='utf-8')
    except OSError:
        return found
    for line in text.splitlines():
        match = re.match(r'^([A-Za-z_][A-Za-z0-9_]*):\s*(.*?)\s*$', line)
        if not match or match.group(2).startswith('#'):
            continue
        value = match.group(2)
        if len(value) >= 2 and value[0] == value[-1] and value[0] in '"\'':
            value = value[1:-1]
        found[match.group(1)] = value
    return found


def code_digits(text):
    """Return the plug's pairing code as digits, or '' if it is not 11 or 21 of them."""
    digits = re.sub(r'\D', '', text or '')
    return digits if len(digits) in (11, 21) else ''


class Setup:
    """Pair a new plug in an old one's place, or read them all."""

    def __init__(self, ui, shell, args, home, plugs=None):
        self.ui = ui
        self.shell = shell
        self.args = args
        self.home = Path(home)
        self.plugs = plugs if plugs is not None else station.station_plugs
        self.env = common.read_ros_env(self.home / '.config' / 'arm_station' / 'ros.env',
                                       os.environ)
        self.ssid = self.password = ''
        self.found = []

    def chip_tool(self, args, timeout=60):
        """Run chip-tool under the station's lock; return (its output, uncoloured, and code)."""
        lock = self.home / LOCK
        lock.parent.mkdir(parents=True, exist_ok=True)
        done = self.shell.run(['flock', str(lock), CHIP_TOOL] + [str(a) for a in args],
                              timeout=timeout)
        return _ANSI.sub('', (done.stdout or '') + (done.stderr or '')), done.returncode

    def tail(self, output, lines=3):
        """Return chip-tool's last lines, as one line."""
        kept = [line.strip() for line in output.splitlines() if line.strip()]
        return ' | '.join(kept[-lines:]) or '(nothing)'

    # 1 ---------------------------------------------------------------------------
    def check_computer(self):
        """Return False when no plug can be paired or read from here."""
        ui = self.ui
        ui.step(1, STEPS[0])
        running = station.running_station(self.shell)
        if running:
            ui.fail('The station is still open (%s running): it reads the plugs itself. '
                    'Close it with SHUT DOWN first, then run this again.'
                    % ', '.join(running))
            return False
        ui.ok('The station is closed.')
        try:
            self.found = self.plugs(self.home, self.env, station.PlugLog(ui))
        except Exception as error:  # the station's own code, which may be broken here
            ui.fail("Could not load the station's plug code: %s" % error)
            return False
        if self.found is None:
            ui.fail('chip-tool, which pairs and switches the plugs, is not installed. A '
                    'station computer restored from its kit has it; otherwise it needs the '
                    'internet once: sudo snap install chip-tool')
            return False
        ui.ok('chip-tool is installed; the station has %d plugs: %s.'
              % (len(self.found), ', '.join(title for title, _ in self.found)))
        if self.args.check:
            return True
        adapters = self.shell.run(['ls', '/sys/class/bluetooth'], timeout=5).stdout.split()
        if not any(name.startswith('hci') for name in adapters):
            ui.fail('This computer has no Bluetooth, which pairing needs. Plug the small USB '
                    'Bluetooth adapter into a USB socket, then run this again.')
            return False
        ui.ok('Bluetooth: %s.' % ', '.join(n for n in adapters if n.startswith('hci')))
        certs = self.home / CHIP_HOME / 'paa-root-certs'
        if not (certs.is_dir() and any(certs.iterdir())):
            ui.fail('The certificates pairing needs are missing (%s). A station computer '
                    'restored from its kit has them; otherwise tell the team or see '
                    'remote-power.md s15.' % certs)
            return False
        ui.ok('The pairing certificates are here (%d).' % len(list(certs.iterdir())))
        return self.wifi()

    def wifi(self):
        """Find the exhibit's Wi-Fi name and password: from the boards' secrets, else asked."""
        ui = self.ui
        lights = self.home / '.config' / 'arm_station' / 'lights.toml'
        paths = []
        try:
            match = re.search(r'^secrets\s*=\s*"([^"]+)"', lights.read_text(encoding='utf-8'),
                              re.M)
            if match:
                paths.append(Path(os.path.expanduser(match.group(1))))
        except OSError:
            pass
        paths += [REPO / p for p in SECRETS]
        for path in paths:
            values = read_secrets(path)
            if values.get('wifi_ssid') and values.get('wifi_password'):
                self.ssid, self.password = values['wifi_ssid'], values['wifi_password']
                ui.ok('The Wi-Fi the plugs join: "%s" (its password from %s).'
                      % (self.ssid, path))
                return True
        ui.say("  This computer does not have the exhibit's Wi-Fi name and password. They")
        ui.say("  are on the exhibit's password sheet.")
        self.ssid = ui.ask('The Wi-Fi name: ').strip()
        self.password = ui.password('The Wi-Fi password: ')
        if not self.ssid or not self.password:
            ui.fail('No Wi-Fi name or password was given.')
            return False
        return True

    # 2 ---------------------------------------------------------------------------
    def choose(self):
        """Return (title, plug) for the plug being replaced, or None."""
        ui = self.ui
        ui.step(2, STEPS[1])
        ui.say('  Which plug is being replaced?')
        for n, (title, plug) in enumerate(self.found, 1):
            what = POWERS.get(title, '')
            ui.say('    %d. %s: %s (Matter node %s)' % (n, title, what, plug.node))
        choice = ui.ask('Type its number, then press Enter: ').strip()
        if not (choice.isdigit() and 1 <= int(choice) <= len(self.found)):
            ui.fail('No plug was chosen.')
            return None
        title, plug = self.found[int(choice) - 1]
        ui.ok('Replacing the %s plug, Matter node %s.' % (title, plug.node))
        return title, plug

    # 3 ---------------------------------------------------------------------------
    def pair(self, title, plug):
        """Pair the new plug under the old one's node. Return True when it is paired."""
        ui = self.ui
        ui.step(3, STEPS[2])
        ui.say('  1. Unplug the old %s plug, and plug what was in it into the new one.'
               % title)
        ui.say('  2. Plug the new plug in where the old one was. It can be paired only for')
        ui.say('     a few minutes after it gets power.')
        ui.say('  3. Find its pairing code: 11 digits, printed on the plug or its box, beside')
        ui.say('     its QR code. Take a photo of it now and keep it with the password sheet.')
        for attempt in range(3):
            code = code_digits(ui.ask("The plug's pairing code (dashes are fine): "))
            if code:
                break
            ui.say('  That is not 11 digits. Type the code again.')
        else:
            ui.fail('No pairing code was given.')
            return False
        ui.say('  Pairing, over Bluetooth: about a minute...')
        ui.log('pairing node %s (the Wi-Fi password and code are not written here)'
               % plug.node)
        output, code_exit = self.chip_tool(
            ['pairing', 'code-wifi', plug.node, self.ssid, self.password, code,
             '--paa-trust-store-path', str(self.home / CHIP_HOME / 'paa-root-certs')],
            timeout=PAIR_TIMEOUT_S)
        kept = output.replace(self.password, '********') if self.password else output
        ui.log('chip-tool pairing:\n' + '\n'.join(kept.splitlines()[-40:]))
        if DONE_WORDS not in output:
            ui.fail('The plug did not pair (%s). Unplug it, wait 10 seconds, plug it in '
                    'again, and run this again at once. A plug that was paired before, '
                    'anywhere, must be reset first: its instructions say how.'
                    % self.tail(kept))
            return False
        ui.changed('The new %s plug is paired, as Matter node %s' % (title, plug.node))
        return True

    # 4 ---------------------------------------------------------------------------
    def start_up(self, title, plug):
        """Set what the plug does when power comes back after a cut."""
        ui = self.ui
        ui.step(4, STEPS[3])
        value = START_UP.get(title, 0)
        output, _ = self.chip_tool(['onoff', 'write', 'start-up-on-off', value, plug.node,
                                    plug.endpoint])
        words = 'comes back ON' if value else 'stays OFF'
        if SUCCESS not in output:
            ui.fail('Could not set what it does after a power cut (%s). Run this again.'
                    % self.tail(output))
            return False
        ui.changed('After a power cut, the %s plug %s' % (title, words))
        return True

    # 5 ---------------------------------------------------------------------------
    def check(self, only=None):
        """Read each plug (or only one) as the station reads it."""
        ui = self.ui
        ui.step(5, STEPS[4])
        for title, plug in self.found:
            if only is not None and title != only:
                continue
            state = plug.is_on(tries=1)
            if state is None:
                ui.fail('%s plug: did not answer. Check it is plugged in. If it is new, '
                        'run this again to pair it.' % title)
            else:
                ui.ok('%s plug: answers, %s.' % (title, 'ON' if state else 'OFF'))

    def summary(self, paired):
        """Say READY or NOT READY."""
        ui = self.ui
        ui.say('')
        ui.say('=' * 64)
        if ui.changes:
            ui.say('Changed:')
            for change in ui.changes:
                ui.say('  - ' + change)
        if ui.failures:
            ui.say('NOT READY: %d problem(s) to fix:' % len(ui.failures))
            for n, text in enumerate(ui.failures, 1):
                ui.say('  %d. %s' % (n, text))
        else:
            ui.say('READY: the station can switch %s.' % (
                'the new plug' if paired else 'every plug'))
            if paired:
                ui.say('Make a new station kit now: the old one does not know this plug')
                ui.say('("Station Kit" in the manual).')
        ui.say('A record of this run is in %s' % ui.log_path)
        ui.say('=' * 64)

    def run(self):
        """Run every step. Return the exit status."""
        self.ui.say('Read the smart plugs' if self.args.check else
                    'Pair a new smart plug with the station')
        paired = False
        if self.check_computer():
            if self.args.check:
                self.check()
            else:
                chosen = self.choose()
                if chosen and self.pair(*chosen):
                    paired = True
                    self.start_up(*chosen)
                    self.check(only=chosen[0])
        self.summary(paired)
        return 1 if self.ui.failures else 0


def main(argv=None):
    """Parse the arguments and run."""
    parser = argparse.ArgumentParser(
        description='Pair a replacement smart plug with the station, or read the plugs. '
                    'Run it on the station computer, with the station closed.')
    parser.add_argument('--check', action='store_true',
                        help='only read every plug; change nothing')
    args = parser.parse_args(argv)
    if os.geteuid() == 0:
        sys.exit("Run this as the station's own user, not with sudo: chip-tool keeps its "
                 "pairing in the user's own folder (remote-power.md s15).")
    for tool in ('flock', 'ps'):
        if shutil.which(tool) is None:
            sys.exit('This computer has no %s, which this needs.' % tool)
    home = Path.home()
    logs = home / '.local' / 'share' / 'arm_station' / 'new_plug_setup'
    logs.mkdir(parents=True, exist_ok=True)
    log_path = logs / ('%s.log' % datetime.datetime.now().strftime('%Y-%m-%d_%H%M%S'))
    ui = common.Ui(log_path, sys.stdout.isatty(), steps=STEPS)
    ui.log('new_plug_setup.py %s, from %s' % (' '.join(argv or sys.argv[1:]), REPO))
    try:
        return Setup(ui, common.Shell(), args, home).run()
    except KeyboardInterrupt:
        ui.say('')
        ui.say('Stopped. Run it again to carry on.')
        return 2


if __name__ == '__main__':
    sys.exit(main())
