#!/usr/bin/env python3
"""
Set up a replacement control panel computer (its Raspberry Pi), and check it.

Run on the STATION COMPUTER, in a terminal on its desktop, with the panel's
network cable in the station computer's own network port and the panel
switched on:

    ~/arm_ws/scripts/new_panel_pi_setup.py           # set it up
    ~/arm_ws/scripts/new_panel_pi_setup.py --check   # look only; change nothing

The panel's Pi is the teammate's (CLAUDE.md, its row). What of ours is on it
is docs/control-panel.md s15's table, "What of ours is on the panel's Pi",
and this puts exactly that on a card that lacks it:

- the sender, ~/arm_panel/panel_sender.py, as scripts/panel_sender.py;
- its service, panel-sender.service, as scripts/panel-sender.service but
  waking THIS station computer's built-in port (its --wake-mac);
- the halt hook, /lib/systemd/system-shutdown/panel-halt-wake;
- and what the panel needs and the old card had from the teammate:
  config.txt's I2C lines (the ADC is on bus 3, s14), and the fixed address
  192.168.0.73 for the direct cable (demo-laptop.md s2's dhcpcd fallback,
  or a NetworkManager profile on a card that has no dhcpcd).

Python's RPi.GPIO and smbus must already be on the card: the Pi has no
internet on its cable. A card without them is named, with the command.

An OLD CARD in a new Pi needs nothing (2026-12-01: the panel's card moved
from a Pi 1 B+ to a Pi 3 B+ and ran as it was, control-panel.md s14); this
program's --check says so. A NEW CARD: Raspberry Pi Imager, the user pi, SSH
on, then this.

The engineering notes: docs/control-panel.md s26.

STATUS (2026-12-08): rehearsed on the dev laptop against a pretend Pi only
(src/arm_station/test/test_new_panel_pi_setup.py). NOT YET RUN on the panel.
"""

import argparse
import datetime
import hashlib
import os
from pathlib import Path
import re
import shlex
import shutil
import socket
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import new_arm_setup as common  # noqa: E402
import new_camera_pi_setup as cam  # noqa: E402
import new_station_setup as station  # noqa: E402

REPO = HERE.parent
SENDER_IN_CODE = HERE / 'panel_sender.py'
UNIT_IN_CODE = HERE / 'panel-sender.service'
HOOK_IN_CODE = HERE / 'panel-halt-wake'

PANEL_HOST = station.PANEL_HOST
PANEL_USER = station.PANEL_USER
PANEL_PORT = 9200
SENDER = '/home/pi/arm_panel/panel_sender.py'
UNIT = station.PANEL_UNIT
HOOK = '/lib/systemd/system-shutdown/panel-halt-wake'
# The teammate's two lines (control-panel.md s15, "Not ours, left as found").
CONFIG_LINES = ('dtparam=i2c_arm=on',
                'dtoverlay=i2c-gpio,bus=3,i2c_gpio_sda=21,i2c_gpio_scl=20')
# demo-laptop.md s2, word for word but for its date.
FALLBACK = """
# arm_ws D-048: with no DHCP server (a cable straight to the station
# computer), take 192.168.0.73. Written by scripts/new_panel_pi_setup.py.
profile panel_fallback
static ip_address=192.168.0.73/24

interface eth0
fallback panel_fallback
"""
NM_PROFILE = 'panel-cable'
WAIT_DOWN_S = 60
WAIT_UP_S = 240
LINES_S = 3.0

STEPS = ('check this computer', "find the control panel's computer", 'log in to it',
         'set it up', 'restart it', 'check it')

FACTS = r"""
kv() { printf '%s=%s\n' "$1" "$2"; }
kv model "$(tr -d '\0' < /proc/device-tree/model 2>/dev/null)"
kv os "$(. /etc/os-release 2>/dev/null; echo "$PRETTY_NAME")"
python3 -c 'import RPi.GPIO, smbus' 2>/dev/null && kv modules yes || kv modules no
config=/boot/firmware/config.txt
[ -f "$config" ] || config=/boot/config.txt
kv config "$config"
while IFS= read -r line; do kv configline "$line"; done < "$config"
if systemctl is-active --quiet dhcpcd 2>/dev/null; then kv network dhcpcd
elif command -v nmcli >/dev/null 2>&1; then kv network nm
else kv network unknown; fi
grep -q '^profile panel_fallback' /etc/dhcpcd.conf 2>/dev/null && kv fallback yes
command -v nmcli >/dev/null 2>&1 && \
  kv nmaddress "$(nmcli -g ipv4.addresses connection show @PROFILE@ 2>/dev/null)"
for f in @SENDER@ @UNIT@ @HOOK@; do
  [ -f "$f" ] && kv md5 "$f $(md5sum < "$f" | cut -d' ' -f1)"
done
kv hookmode "$(stat -c %a @HOOK@ 2>/dev/null)"
kv enabled "$(systemctl is-enabled panel-sender 2>/dev/null)"
kv active "$(systemctl is-active panel-sender 2>/dev/null)"
sudo -n true 2>/dev/null && kv sudo yes || kv sudo no
[ -e "$HOME/panel_stay_on" ] && kv stayon yes
for f in /etc/ssh/ssh_host_*_key.pub; do [ -r "$f" ] && kv hostkey "$(cut -d' ' -f1,2 "$f")"; done
kv uptime "$(cut -d' ' -f1 /proc/uptime)"
""".replace('@SENDER@', SENDER).replace('@UNIT@', UNIT).replace('@HOOK@', HOOK) \
    .replace('@PROFILE@', NM_PROFILE)


def md5(data):
    """Return the md5 of bytes, as md5sum prints it."""
    return hashlib.md5(data).hexdigest()


def unit_for(mac, text=None):
    """Return the code's panel-sender.service, waking `mac`."""
    text = text if text is not None else UNIT_IN_CODE.read_text(encoding='utf-8')
    new, n = re.subn(r'--wake-mac\s+[0-9a-fA-F:]{17}', '--wake-mac ' + mac, text)
    if n != 1:
        raise ValueError('panel-sender.service names --wake-mac %d times, not once' % n)
    return new


def lines_from(text):
    """Return the RAW lines in what the sender sent."""
    return [line for line in text.splitlines() if line.startswith('RAW seq=')]


def read_panel(host, port, seconds):
    """Return what the panel's sender sends in `seconds`, or None if it does not answer."""
    try:
        with socket.create_connection((host, port), timeout=5) as sock:
            sock.settimeout(1.0)
            end, got = time.monotonic() + seconds, b''
            while time.monotonic() < end:
                try:
                    chunk = sock.recv(65536)
                except socket.timeout:
                    continue
                if not chunk:
                    break
                got += chunk
            return got.decode('ascii', 'replace')
    except OSError:
        return None


def link_local_pis(shell, port):
    """Return the fe80 addresses on `port` whose MAC is a Raspberry Pi's."""
    shell.run(['ping', '-6', '-c', '2', '-w', '3', 'ff02::1%' + port], timeout=10)
    out = shell.run(['ip', '-6', 'neigh', 'show', 'dev', port], timeout=10).stdout
    found = []
    for addr, mac in re.findall(r'^(fe80::[0-9a-f:]+) lladdr ([0-9a-f:]{17})', out, re.M):
        if mac.startswith(cam.RASPBERRY_OUIS) and addr not in found:
            found.append(addr)
    return ['%s%%%s' % (a, port) for a in found]


class Setup:
    """Set up (or check) the control panel's Pi, from the station computer."""

    def __init__(self, ui, shell, args, home, workdir, reader=read_panel, clock=time,
                 tcp=None):
        self.ui = ui
        self.shell = shell
        self.args = args
        self.home = Path(home)
        self.workdir = Path(workdir)
        self.reader = reader
        self.clock = clock
        self.tcp = tcp or (lambda host: common.tcp_open(host, 22))
        self.password = None
        self.facts = {}
        self.port = None
        self.mac = ''
        self.changed_boot = False

    def link(self, address, password=None):
        """Return an ssh link to the panel's Pi, by password, any host key."""
        return common.ArmLink(self.shell, address, self.workdir, trust='scratch',
                              password=password, user=PANEL_USER)

    # 1 -------------------------------------------------------------------------
    def check_station(self):
        """Return False when this computer cannot do the job."""
        ui = self.ui
        ui.step(1, STEPS[0])
        running = station.running_station(self.shell)
        if running and not self.args.check:
            ui.fail('The station is still open (%s running). Close it with SHUT DOWN first, '
                    'then run this again.' % ', '.join(running))
            return False
        ui.ok('The station is closed.' if not running else
              'The station is open. That is fine for a check.')
        interfaces = common.station_interfaces(
            self.shell.run(['ip', '-o', '-4', 'addr', 'show'], timeout=10).stdout)
        ports = [dev for dev, iface in interfaces
                 if str(iface.ip) == station.PANEL_ADDRESS.split('/')[0]]
        if not ports:
            ui.fail("This computer's port for the control panel is not set up (no %s). Run "
                    '~/arm_ws/scripts/new_station_setup.py first.'
                    % station.PANEL_ADDRESS.split('/')[0])
            return False
        self.port = ports[0]
        self.mac = station.port_mac(self.shell, self.port)
        ui.ok("The control panel's cable goes to this computer's port %s (%s)."
              % (self.port, self.mac or 'address unread'))
        return True

    # 2 -------------------------------------------------------------------------
    def find(self):
        """Return the panel Pi's address: its own, or a link-local one; None if not found."""
        ui = self.ui
        ui.step(2, STEPS[1])
        if self.tcp(PANEL_HOST) is not None:
            ui.ok("The control panel's computer answers at %s." % PANEL_HOST)
            return PANEL_HOST
        if self.args.check:
            ui.fail("The control panel's computer does not answer at %s. Is the panel "
                    "switched on, and its cable in this computer's own network port?"
                    % PANEL_HOST)
            return None
        found = link_local_pis(self.shell, self.port)
        if len(found) == 1:
            ui.ok("A Raspberry Pi answers on the panel's cable, without its address (%s): "
                  'a new card.' % found[0])
            return found[0]
        if len(found) > 1:
            ui.fail("More than one Raspberry Pi answers on the panel's cable (%s): only the "
                    "panel's computer should be on it." % ', '.join(found))
            return None
        ui.fail("The control panel's computer was not found. Check: switch 1 is on, and "
                "the panel's two supplies are plugged into surge protector A; its cable goes "
                "into this computer's own network port; it has had two minutes to start; and "
                "a new card has SSH turned on (Raspberry Pi Imager's settings, as the manual "
                'says).')
        return None

    # 3 -------------------------------------------------------------------------
    def log_in(self, address):
        """Log in by password and read its facts. Return False if that cannot be done."""
        ui = self.ui
        ui.step(3, STEPS[2])
        for attempt in range(3):
            self.password = ui.password("The control panel's computer's password: ")
            link = self.link(address, self.password)
            done = link.run(FACTS, timeout=60)
            if done.returncode == 0:
                self.facts = common.parse_kv(done.stdout)
                ui.ok('Logged in as %s.' % PANEL_USER)
                return True
            reason = common.last_line(done.stderr)
            if 'Permission denied' not in reason:
                ui.fail("Could not log in to the control panel's computer: %s" % reason)
                return False
            ui.say('  That password did not work.')
        ui.fail('The password did not work three times. Find the password, then run this '
                'again.')
        return False

    def run_root(self, link, command, timeout=120):
        """Run `command` as root on the Pi, by sudo -n or with the password."""
        need = common.first(self.facts, 'sudo') != 'yes'
        return link.run(common.as_root(command, need),
                        stdin=(self.password + '\n') if need else None, timeout=timeout)

    def put_file(self, link, path, data, mode, root):
        """Write `data` to `path` on the Pi, by a temporary file and a rename."""
        quoted = shlex.quote(path)
        if root:
            command = ('t=$(mktemp) && cat > "$t" && install -m %o "$t" %s; s=$?; '
                       'rm -f "$t"; exit $s' % (mode, quoted))
            need = common.first(self.facts, 'sudo') != 'yes'
            if need:      # sudo reads the password first, then the file follows
                data = (self.password + '\n').encode() + data
            return link.run(common.as_root(command, need), stdin=data.decode(), timeout=60)
        command = ('mkdir -p %s && cat > %s.tmp && chmod %o %s.tmp && mv %s.tmp %s'
                   % (shlex.quote(os.path.dirname(path)), quoted, mode, quoted, quoted,
                      quoted))
        return link.run(command, stdin=data.decode(), timeout=60)

    # 4 -------------------------------------------------------------------------
    def model_and_modules(self):
        """Say what the Pi is; FAIL without the Python modules the sender needs."""
        ui = self.ui
        model = common.first(self.facts, 'model')
        if not model.startswith('Raspberry Pi'):
            ui.fail("The control panel's computer says it is \"%s\", not a Raspberry Pi."
                    % (model or 'nothing'))
            return False
        if '3 Model B Plus' in model:
            ui.ok('Its board: %s.' % model)
        else:
            ui.warn('Its board is a %s. The panel was built for a Raspberry Pi 3 Model B+; '
                    'another with the same 40-pin header may work.' % model)
        ui.ok('Its system: %s.' % (common.first(self.facts, 'os') or 'unknown'))
        if common.first(self.facts, 'modules') != 'yes':
            ui.fail("Its system lacks Python's GPIO or I2C module, and it has no internet "
                    'on its cable. Connect it to the internet (its Wi-Fi), then on it run: '
                    'sudo apt install -y python3-rpi.gpio python3-smbus')
            return False
        ui.ok('It has the Python modules the panel needs (RPi.GPIO, smbus).')
        return True

    def set_up(self, address):
        """Put on the Pi what of ours the panel needs, each only when missing."""
        ui = self.ui
        ui.step(4, STEPS[3])
        if not self.model_and_modules():
            return False
        link = self.link(address, self.password)
        md5s = dict(line.split(' ', 1) for line in self.facts.get('md5', []))
        ok = True
        if not self.mac:
            ui.fail("Could not read this computer's port address, which the panel wakes it by.")
            return False
        wanted = (
            ('The panel program', SENDER, SENDER_IN_CODE.read_bytes(), 0o644, False),
            ("The panel program's service", UNIT, unit_for(self.mac).encode(), 0o644, True),
            ('The halt hook (switch 1 on: restart, not halt)', HOOK, HOOK_IN_CODE.read_bytes(),
             0o755, True),
        )
        for what, path, data, mode, root in wanted:
            mode_ok = path != HOOK or common.first(self.facts, 'hookmode') == '755'
            if md5s.get(path) == md5(data) and mode_ok:
                ui.ok('%s is as in the code (%s).' % (what, path))
                continue
            if self.args.check:
                ui.fail('%s is %s. Run this without --check to put it on.'
                        % (what, 'different from the code' if path in md5s else 'missing'))
                ok = False
                continue
            done = self.put_file(link, path, data, mode, root)
            if done.returncode != 0:
                ui.fail('Could not write %s: %s' % (path, common.last_line(done.stderr)))
                ok = False
                continue
            ui.changed('%s put on (%s)' % (what, path))
            self.changed_boot = True
        enabled = common.first(self.facts, 'enabled') == 'enabled'
        if enabled and not self.changed_boot:
            ui.ok('The panel program starts by itself.')
        elif self.args.check:
            ui.fail('The panel program does not start by itself. Run this without --check.')
            ok = False
        else:
            done = self.run_root(link, 'systemctl daemon-reload && systemctl enable '
                                       'panel-sender.service')
            if done.returncode == 0:
                if not enabled:
                    ui.changed('The panel program starts by itself')
            else:
                ui.fail('Could not make the panel program start by itself: %s'
                        % common.last_line(done.stderr))
                ok = False
        ok = self.config_lines(link) and ok
        ok = self.fixed_address(link) and ok
        if self.facts.get('stayon'):
            ui.info('~/panel_stay_on is on it: switch 1 off will not shut it down until '
                    'that file is deleted (control-panel.md s15).')
        return ok

    def config_lines(self, link):
        """Add config.txt's I2C lines, for the ADC on bus 3."""
        ui = self.ui
        have = [line.strip() for line in self.facts.get('configline', [])]
        missing = [line for line in CONFIG_LINES if line not in have]
        path = common.first(self.facts, 'config') or '/boot/config.txt'
        if not missing:
            ui.ok("Its I2C settings for the panel's ADC are in %s." % path)
            return True
        if self.args.check:
            ui.fail('%s lacks %s. Run this without --check.' % (path, '; '.join(missing)))
            return False
        add = '\n# The control panel (arm_ws scripts/new_panel_pi_setup.py)\n' + \
            ''.join(line + '\n' for line in missing)
        command = 'cp -n %s %s.before-panel-setup; printf %%s %s >> %s' % (
            shlex.quote(path), shlex.quote(path), shlex.quote(add), shlex.quote(path))
        done = self.run_root(link, command)
        if done.returncode != 0:
            ui.fail('Could not add the I2C settings: %s' % common.last_line(done.stderr))
            return False
        ui.changed('Added %s to %s, from its next start' % ('; '.join(missing), path))
        self.changed_boot = True
        return True

    def fixed_address(self, link):
        """Give it 192.168.0.73 on the direct cable, where no DHCP server answers."""
        ui = self.ui
        network = common.first(self.facts, 'network')
        if network == 'dhcpcd':
            if self.facts.get('fallback'):
                ui.ok("It takes %s on the cable (dhcpcd's panel_fallback)." % PANEL_HOST)
                return True
            if self.args.check:
                ui.fail('It has no fixed address for the cable. Run this without --check.')
                return False
            command = ('cp -n /etc/dhcpcd.conf /etc/dhcpcd.conf.before-panel-setup; '
                       'printf %%s %s >> /etc/dhcpcd.conf' % shlex.quote(FALLBACK))
        elif network == 'nm':
            if common.first(self.facts, 'nmaddress') == PANEL_HOST + '/24':
                ui.ok('It takes %s on the cable (profile "%s").' % (PANEL_HOST, NM_PROFILE))
                return True
            if self.args.check:
                ui.fail('It has no fixed address for the cable. Run this without --check.')
                return False
            # Not brought up now: this login may be on the link-local address
            # the change would move. It takes over at the restart.
            command = ('nmcli connection delete %s >/dev/null 2>&1; nmcli connection add '
                       'type ethernet ifname eth0 con-name %s ipv4.method manual '
                       'ipv4.addresses %s/24 ipv4.never-default yes ipv6.method link-local '
                       'connection.autoconnect-priority 10 >/dev/null'
                       % (NM_PROFILE, NM_PROFILE, PANEL_HOST))
        else:
            ui.fail('Its network is run by neither dhcpcd nor NetworkManager: tell the team.')
            return False
        done = self.run_root(link, command)
        if done.returncode != 0:
            ui.fail('Could not give it its fixed address: %s' % common.last_line(done.stderr))
            return False
        ui.changed('It takes %s on the cable, from its next start' % PANEL_HOST)
        self.changed_boot = True
        return True

    # 5 -------------------------------------------------------------------------
    def restart(self, address):
        """Restart the Pi when anything changed, and wait for it at its own address."""
        ui = self.ui
        ui.step(5, STEPS[4])
        active = common.first(self.facts, 'active') == 'active'
        if self.args.check or (not self.changed_boot and active):
            ui.info('Not needed.' if not self.args.check else 'Skipped.')
            return address
        ui.say("  The control panel's computer restarts once, so its new settings take")
        ui.say('  over and the panel program starts by itself. About two minutes.')
        if not ui.yes("Restart the control panel's computer now?"):
            ui.info('Skipped: restart it (switch 1 off, then on) before the station uses it.')
            return None
        link = self.link(address, self.password)
        done = self.run_root(link, common.detached('reboot'), timeout=30)
        if done.returncode != 0:
            ui.fail('It refused to restart: %s' % common.last_line(done.stderr))
            return None
        start = self.clock.monotonic()
        while self.clock.monotonic() - start < WAIT_DOWN_S:
            if self.tcp(PANEL_HOST) is None and self.tcp(address) is None:
                break
            ui.wait('waiting for it to stop', self.clock.monotonic() - start)
            self.clock.sleep(2)
        start = self.clock.monotonic()
        while self.clock.monotonic() - start < WAIT_UP_S:
            if self.tcp(PANEL_HOST) is not None:
                ui.end_wait()
                ui.ok('It came back at %s by itself.' % PANEL_HOST)
                return PANEL_HOST
            ui.wait('waiting for it to come back', self.clock.monotonic() - start)
            self.clock.sleep(3)
        ui.end_wait()
        ui.fail("It did not come back at %s. Unplug both of the panel's supplies from surge "
                'protector A, plug them back in, wait two minutes, and run this again.'
                % PANEL_HOST)
        return None

    # 6 -------------------------------------------------------------------------
    def check(self, address):
        """Read the panel's lines, and make this computer trust the Pi's identity."""
        ui = self.ui
        ui.step(6, STEPS[5])
        if address is None:
            ui.info('Skipped: it is not back yet.')
            return
        if not self.args.check:
            link = self.link(address, self.password)
            done = link.run(FACTS, timeout=60)
            if done.returncode == 0:
                self.facts = common.parse_kv(done.stdout)
        if common.first(self.facts, 'active') == 'active':
            ui.ok('The panel program is running.')
        else:
            ui.fail('The panel program is not running (%s). Run this again, and answer y to '
                    'the restart.' % (common.first(self.facts, 'active') or 'unknown'))
        text = self.reader(PANEL_HOST, PANEL_PORT, LINES_S)
        lines = lines_from(text or '')
        if text is None:
            ui.fail('The panel program does not answer on port %d.' % PANEL_PORT)
        elif not lines:
            ui.fail('The panel program answers on port %d, but sends no readings.' % PANEL_PORT)
        else:
            adc = re.search(r'adc=(\S+)', lines[-1])
            ui.ok("The panel's readings arrive: %d lines in %.0f s (it sends 50 a second); "
                  'the last: adc=%s.' % (len(lines), LINES_S, adc.group(1) if adc else '?'))
            if adc and '-' in adc.group(1).split(','):
                ui.warn("A slider's reading failed (a - in adc=): check the panel's wiring "
                        "(the manual's Control Panel Wiring).")
        if not self.args.check and self.facts.get('hostkey'):
            self.trust(address)

    def trust(self, address):
        """Write the Pi's host keys into this computer's known_hosts for its address."""
        known = self.home / '.ssh' / 'known_hosts'
        known.parent.mkdir(mode=0o700, exist_ok=True)
        keys = self.facts.get('hostkey', [])
        have = known.read_text(encoding='utf-8') if known.exists() else ''
        lines = ['%s %s' % (PANEL_HOST, k) for k in keys]
        if all(line in have.splitlines() for line in lines):
            self.ui.ok("This computer knows the control panel computer's identity.")
            return
        if known.exists():
            self.shell.run(['ssh-keygen', '-R', PANEL_HOST, '-f', str(known)], timeout=10)
        with open(known, 'a', encoding='utf-8') as handle:
            handle.write(''.join(line + '\n' for line in lines))
        os.chmod(known, 0o600)
        self.ui.changed("This computer now knows the control panel computer's identity "
                        '(%s)' % known)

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
            ui.say('Fix them, then run this again: what is already done is skipped.')
        else:
            ui.say("READY: the control panel's computer is set up for the station.")
        ui.say('A record of this run is in %s' % ui.log_path)
        ui.say('=' * 64)

    def run(self):
        """Run every step. Return the exit status."""
        self.ui.say("Check the control panel's computer" if self.args.check else
                    "Set up the control panel's computer")
        if self.check_station():
            address = self.find()
            if address is not None and self.log_in(address):
                if self.set_up(address) or self.args.check:
                    self.check(self.restart(address))
        self.summary()
        return 1 if self.ui.failures else 0


def main(argv=None):
    """Parse the arguments and run."""
    parser = argparse.ArgumentParser(
        description='Set up a replacement control panel computer, or check it. Run it on '
                    'the station computer, with the panel switched on.')
    parser.add_argument('--check', action='store_true', help='only look; change nothing')
    args = parser.parse_args(argv)
    if os.geteuid() == 0:
        sys.exit("Run this as the station's own user, not with sudo.")
    for tool in ('ssh', 'ip', 'ps', 'ping'):
        if shutil.which(tool) is None:
            sys.exit('This computer has no %s, which this needs.' % tool)
    home = Path.home()
    logs = home / '.local' / 'share' / 'arm_station' / 'new_panel_pi_setup'
    logs.mkdir(parents=True, exist_ok=True)
    log_path = logs / ('%s.log' % datetime.datetime.now().strftime('%Y-%m-%d_%H%M%S'))
    ui = common.Ui(log_path, sys.stdout.isatty(), steps=STEPS)
    ui.log('new_panel_pi_setup.py %s, from %s' % (' '.join(argv or sys.argv[1:]), REPO))
    with tempfile.TemporaryDirectory(prefix='new_panel_pi_setup_') as workdir:
        try:
            return Setup(ui, common.Shell(), args, home, workdir).run()
        except KeyboardInterrupt:
            ui.say('')
            ui.say('Stopped. Run it again to carry on: what is done is skipped.')
            return 2


if __name__ == '__main__':
    sys.exit(main())
