#!/usr/bin/env python3
"""
Write the station's program onto a replacement ESP32 board, and check it.

Run on the STATION COMPUTER, in a terminal on its desktop, with the station
closed and the new board on one of its USB sockets:

    ~/arm_ws/scripts/new_board_setup.py           # flash a new board
    ~/arm_ws/scripts/new_board_setup.py --check   # the tools and the lights board only

Two boards, each an ESP32 DevKit (esp32dev):

- THE LIGHTS BOARD (docs/led-strips/README.md): ESPHome,
  firmware/led_strips/led-strips.yaml, with the Wi-Fi and passwords in its
  git-ignored secrets.yaml beside it (which the station kit carries). It
  joins the exhibit's Wi-Fi and takes an address from the router, so after
  the flash its address is read from its own log on the USB cable, and
  ~/.config/arm_station/lights.toml's `host` is set to it.
- THE FLASHLIGHT BOARD (docs/flashlight.md): PlatformIO,
  firmware/flashlight/. It has no Wi-Fi; it rides on the arm's USB strip and
  also switches the magnet and reads the door (D-058, D-061). After the
  flash it must answer STATE (`LIGHT`, `MAGNET`, `DOOR`, changing nothing).

Both are built and flashed with the station's own tools, in
~/.local/share/esp-tools (remote-power.md s11: `env -u PYTHONPATH`, or ROS's
Python path leaks into the venv), already holding everything they build
from, so no internet is needed (a station computer restored from its kit
gets them in station_restore.sh). The serial port needs the dialout group;
a login older than the group is run through `sg dialout` (remote-power.md
s11).

The engineering notes: docs/led-strips/README.md, "Replacing the lights
board", and docs/flashlight.md s13.

STATUS (2026-12-08): rehearsed on the dev laptop against stand-ins only
(src/arm_station/test/test_new_board_setup.py). NOT YET RUN with a board.
"""

import argparse
import datetime
import os
from pathlib import Path
import re
import shlex
import shutil
import sys
import urllib.error
import urllib.request

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import new_arm_setup as common  # noqa: E402
import new_station_setup as station  # noqa: E402

REPO = HERE.parent
TOOLS = Path('.local') / 'share' / 'esp-tools'
LIGHTS_YAML = Path('firmware') / 'led_strips' / 'led-strips.yaml'
LIGHTS_SECRETS = Path('firmware') / 'led_strips' / 'secrets.yaml'
FLASHLIGHT = Path('firmware') / 'flashlight'
BY_PATH = '/dev/serial/by-path'
FLASH_TIMEOUT_S = 1500
LOG_S = 45

BOARDS = (
    ('lights', 'the lights board: the ESP32 that drives the room lights (LED strips)'),
    ('flashlight', "the flashlight board: the ESP32 on the arm's USB strip that drives the "
                   'flashlight and the magnet, and reads the door'),
)
STEPS = ('check this computer', 'choose the board', 'find it on the USB',
         'write its program', 'check it')

# Asks the flashlight board for its state, on the venv's Python (pyserial
# comes with esptool), and prints every line it answers in 4 s.
STATE_QUERY = r"""
import sys, time, serial
port = serial.Serial(sys.argv[1], 115200, timeout=0.2)
time.sleep(2.5)                      # the board restarts as the port opens
port.reset_input_buffer()            # its boot lines, and any old ones
port.write(b'STATE\n')
end = time.monotonic() + 4
while time.monotonic() < end:
    line = port.readline().decode('ascii', 'replace').strip()
    if line:
        print(line, flush=True)
"""


def ip_from_log(text):
    """Return the last IPv4 address an ESPHome log says the board has, or ''."""
    found = re.findall(r'IP Address:\s*(\d+\.\d+\.\d+\.\d+)', text or '')
    return found[-1] if found else ''


def set_host(toml_text, host):
    """Return lights.toml's text with `host` set, the rest as it was."""
    new, n = re.subn(r'^host\s*=\s*"[^"]*"', 'host = "%s"' % host, toml_text, count=1,
                     flags=re.M)
    return new if n else 'host = "%s"\n' % host + toml_text


def http_ok(host, password, timeout=8):
    """Return the lights board's answer to its web page with its password: 200, or why not."""
    url = 'http://%s/' % host
    manager = urllib.request.HTTPPasswordMgrWithDefaultRealm()
    manager.add_password(None, url, 'admin', password)
    opener = urllib.request.build_opener(urllib.request.HTTPDigestAuthHandler(manager))
    try:
        with opener.open(url, timeout=timeout) as reply:
            return reply.status
    except urllib.error.HTTPError as error:
        return error.code
    except OSError as error:
        return str(error)


class Setup:
    """Flash a new board, or check the tools and the lights board."""

    def __init__(self, ui, shell, args, home, http=http_ok):
        self.ui = ui
        self.shell = shell
        self.args = args
        self.home = Path(home)
        self.http = http
        self.venv = self.home / TOOLS / 'venv'
        self.wrap = []          # ['sg', 'dialout', '-c'] for a login older than the group

    def tool(self, argv, timeout, cwd=None, env=None):
        """Run an ESP tool without ROS's Python path, as dialout when needed."""
        base = ['env', '-u', 'PYTHONPATH'] + ['%s=%s' % kv for kv in (env or {}).items()]
        line = base + [str(a) for a in argv]
        if cwd:
            line = ['sh', '-c', 'cd %s && exec %s' % (shlex.quote(str(cwd)),
                                                      ' '.join(shlex.quote(a) for a in line))]
        if self.wrap:
            line = self.wrap + [' '.join(shlex.quote(a) for a in line)]
        return self.shell.run(line, timeout=timeout)

    # 1 ---------------------------------------------------------------------------
    def check_computer(self):
        """Return False when no board can be flashed from here."""
        ui = self.ui
        ui.step(1, STEPS[0])
        running = station.running_station(self.shell)
        if running and not self.args.check:
            ui.fail('The station is still open (%s running). Close it with SHUT DOWN first, '
                    'then run this again.' % ', '.join(running))
            return False
        ui.ok('The station is closed.' if not running else
              'The station is open. That is fine for a check.')
        missing = [name for name in ('esphome', 'pio', 'python')
                   if not (self.venv / 'bin' / name).exists()]
        if missing:
            ui.fail('The board tools are not installed (%s missing). A station computer '
                    'restored from its kit has them; otherwise, somewhere with internet, run '
                    '~/arm_ws/scripts/install_board_tools.sh.' % ', '.join(missing))
            return False
        ui.ok('The board tools are installed (%s).' % (self.home / TOOLS))
        groups = self.shell.run(['id', '-nG'], timeout=5).stdout.split()
        if 'dialout' in groups:
            ui.ok('This login can use the USB serial ports (dialout).')
            return True
        user = os.environ.get('USER') or self.home.name
        members = self.shell.run(['getent', 'group', 'dialout'], timeout=5).stdout
        if user not in members.strip().split(':')[-1].split(','):
            if self.args.check:
                ui.fail("This computer's user is not in the dialout group, which the USB "
                        'serial ports need. Run this without --check.')
                return False
            ui.say("  The USB serial ports need this computer's password once (sudo):")
            done = self.shell.run(['sudo', 'usermod', '-aG', 'dialout', user], timeout=300)
            if done.returncode != 0:
                ui.fail('Could not add %s to the dialout group: %s'
                        % (user, common.last_line(done.stderr)))
                return False
            ui.changed('%s can now use the USB serial ports (dialout)' % user)
        self.wrap = ['sg', 'dialout', '-c']
        ui.info('This login started before it joined dialout, so the board tools run '
                'through sg dialout until the next login.')
        return True

    # 2 ---------------------------------------------------------------------------
    def choose(self):
        """Return 'lights' or 'flashlight', or None."""
        ui = self.ui
        ui.step(2, STEPS[1])
        ui.say('  Which board is new?')
        for n, (_, what) in enumerate(BOARDS, 1):
            ui.say('    %d. %s' % (n, what))
        choice = ui.ask('Type its number, then press Enter: ').strip()
        if not (choice.isdigit() and 1 <= int(choice) <= len(BOARDS)):
            ui.fail('No board was chosen.')
            return None
        board = BOARDS[int(choice) - 1][0]
        if board == 'lights' and not (REPO / LIGHTS_SECRETS).is_file():
            ui.fail("The lights board's settings (%s: the Wi-Fi and its passwords) are not "
                    "on this computer. They come with the station kit; or see the exhibit's "
                    'password sheet and the engineering notes.' % (REPO / LIGHTS_SECRETS))
            return None
        ui.ok('The %s board.' % board)
        return board

    # 3 ---------------------------------------------------------------------------
    def find_port(self):
        """Return the new board's serial port, by its USB path, or None."""
        ui = self.ui
        ui.step(3, STEPS[2])
        ui.say('  Plug the new board into a USB socket of this computer, with a USB cable')
        ui.say('  that carries data (some carry only power). Unplug any other board.')
        ui.ask('Press Enter once it is plugged in: ')
        out = self.shell.run(['ls', BY_PATH], timeout=5).stdout.split()
        ports = ['%s/%s' % (BY_PATH, name) for name in out]
        if len(ports) == 1:
            ui.ok('The board is on %s.' % ports[0])
            return ports[0]
        if not ports:
            ui.fail('No board was found on the USB. Try another cable (it must carry data) '
                    'or another socket, then run this again.')
        else:
            ui.fail('%d USB serial devices are plugged in (%s). Unplug all but the new board, '
                    'then run this again.' % (len(ports), ', '.join(out)))
        return None

    # 4 ---------------------------------------------------------------------------
    def flash(self, board, port):
        """Build and write the board's program. Return True when it is written."""
        ui = self.ui
        ui.step(4, STEPS[3])
        ui.say('  Building its program and writing it to the board: a few minutes.')
        if board == 'lights':
            done = self.tool([self.venv / 'bin' / 'esphome', 'run', LIGHTS_YAML, '--device',
                              port, '--no-logs'], FLASH_TIMEOUT_S, cwd=REPO)
        else:
            done = self.tool([self.venv / 'bin' / 'pio', 'run', '-d', FLASHLIGHT, '-t',
                              'upload', '--upload-port', port], FLASH_TIMEOUT_S, cwd=REPO,
                             env={'PLATFORMIO_CORE_DIR': self.home / TOOLS / 'platformio'})
        out = (done.stdout or '') + (done.stderr or '')
        ui.log('flash output (last lines):\n' + '\n'.join(out.splitlines()[-30:]))
        if done.returncode != 0:
            ui.fail('Writing its program failed: %s. Check the cable and the socket, then '
                    'run this again.' % common.last_line(out))
            return False
        ui.changed('Wrote the %s program to the new board' % board)
        return True

    # 5 ---------------------------------------------------------------------------
    def check_flashlight(self, port):
        """Ask the new flashlight board for its state."""
        ui = self.ui
        done = self.tool([self.venv / 'bin' / 'python', '-c', STATE_QUERY, port], 30)
        lines = (done.stdout or '').splitlines()
        kinds = {line.split()[0] for line in lines if line.split()}
        if {'LIGHT', 'MAGNET', 'DOOR'} <= kinds:
            ui.ok('The board answers: %s.' % '; '.join(lines[-3:]))
            ui.say("  Unplug it from this computer and put it back on the arm's USB strip,")
            ui.say('  in the socket the old one was in.')
            ui.info("The arm's motion sensor keeps its calibration on this board, so a new "
                    'board starts without one (docs/flashlight.md s12, "Calibration").')
            return
        ui.fail('The board did not answer as the flashlight board should (%s). Run this '
                'again; if it says so again, call for help.'
                % (common.last_line(done.stdout or done.stderr) or 'nothing'))

    def check_lights(self, port):
        """Find the new lights board's address, give it to the station, and log in to it."""
        ui = self.ui
        toml = self.home / '.config' / 'arm_station' / 'lights.toml'
        secrets = {}
        try:
            text = (REPO / LIGHTS_SECRETS).read_text(encoding='utf-8')
        except OSError:
            ui.fail("The lights board's settings (%s) are not on this computer. They come "
                    'with the station kit.' % (REPO / LIGHTS_SECRETS))
            return
        for line in text.splitlines():
            m = re.match(r'^(\w+):\s*"?(.*?)"?\s*$', line)
            if m:
                secrets[m.group(1)] = m.group(2)
        if port:
            ui.say("  Reading the board's address from its log (up to %d s)..." % LOG_S)
            done = self.tool(['timeout', LOG_S, self.venv / 'bin' / 'esphome', 'logs',
                              LIGHTS_YAML, '--device', port], LOG_S + 30, cwd=REPO)
            host = ip_from_log((done.stdout or '') + (done.stderr or ''))
            if not host:
                ui.fail('The board did not say its address: it may not have joined the '
                        "exhibit's Wi-Fi. Check the router is on, then run this again.")
                return
            ui.ok('The board joined the Wi-Fi at %s.' % host)
            try:
                text = toml.read_text(encoding='utf-8')
            except OSError:
                text = ''
            old = re.search(r'^host\s*=\s*"([^"]*)"', text, re.M)
            if old and old.group(1) == host:
                ui.ok('The station already looks for the lights board there.')
            else:
                new = set_host(text, host)
                tmp = toml.with_name(toml.name + '.tmp')
                tmp.write_text(new, encoding='utf-8')
                os.replace(tmp, toml)
                ui.changed('The station now looks for the lights board at %s (lights.toml, '
                           'was %s)' % (host, old.group(1) if old else 'none'))
        else:
            old = re.search(r'^host\s*=\s*"([^"]*)"', toml.read_text(encoding='utf-8')
                            if toml.exists() else '', re.M)
            host = old.group(1) if old else ''
            if not host:
                ui.fail('This computer has no lights settings (lights.toml).')
                return
        answer = self.http(host, secrets.get('web_password', ''))
        if answer == 200:
            ui.ok("The lights board answers at %s, and takes the station's password." % host)
            if port:
                ui.say('  Unplug it from this computer, put it back in its place in the')
                ui.say('  enclosure, on its own power, and check the room lights from the')
                ui.say('  station once it is open.')
        else:
            ui.fail('The lights board did not answer at %s as the station needs (%s).'
                    % (host, answer))

    def summary(self):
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
            ui.say('READY.')
        ui.say('A record of this run is in %s' % ui.log_path)
        ui.say('=' * 64)

    def run(self):
        """Run every step. Return the exit status."""
        self.ui.say('Check the board tools and the lights board' if self.args.check else
                    "Write the station's program onto a new board")
        if self.check_computer():
            if self.args.check:
                self.ui.step(5, STEPS[4])
                self.check_lights(None)
            else:
                board = self.choose()
                port = self.find_port() if board else None
                if port and self.flash(board, port):
                    self.ui.step(5, STEPS[4])
                    if board == 'lights':
                        self.check_lights(port)
                    else:
                        self.check_flashlight(port)
        self.summary()
        return 1 if self.ui.failures else 0


def main(argv=None):
    """Parse the arguments and run."""
    parser = argparse.ArgumentParser(
        description="Write the station's program onto a replacement ESP32 board (the lights "
                    'board or the flashlight board), or check. Run it on the station computer.')
    parser.add_argument('--check', action='store_true',
                        help='only check the tools and the lights board; change nothing')
    args = parser.parse_args(argv)
    if os.geteuid() == 0:
        sys.exit("Run this as the station's own user, not with sudo.")
    for tool in ('ps', 'id', 'getent'):
        if shutil.which(tool) is None:
            sys.exit('This computer has no %s, which this needs.' % tool)
    home = Path.home()
    logs = home / '.local' / 'share' / 'arm_station' / 'new_board_setup'
    logs.mkdir(parents=True, exist_ok=True)
    log_path = logs / ('%s.log' % datetime.datetime.now().strftime('%Y-%m-%d_%H%M%S'))
    ui = common.Ui(log_path, sys.stdout.isatty(), steps=STEPS)
    ui.log('new_board_setup.py %s, from %s' % (' '.join(argv or sys.argv[1:]), REPO))
    try:
        return Setup(ui, common.Shell(), args, home).run()
    except KeyboardInterrupt:
        ui.say('')
        ui.say('Stopped. Run it again to carry on.')
        return 2


if __name__ == '__main__':
    sys.exit(main())
