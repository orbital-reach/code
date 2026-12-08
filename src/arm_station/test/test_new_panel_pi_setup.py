"""
scripts/new_panel_pi_setup.py, against a pretend control panel Pi.

FakePanelPi answers the program's facts script, sudo and its file writes as
the panel's Pi would, keeps what it was given, restarts, and serves the
sender's lines only while its service would be running. A new card is found
on the cable's link-local address; a card with everything is left alone.
"""

import argparse
import hashlib
import importlib.util
from pathlib import Path
import re
import shlex
import subprocess

import pytest

WS_ROOT = Path(__file__).resolve().parents[3]
SCRIPT = WS_ROOT / 'scripts' / 'new_panel_pi_setup.py'
PASSWORD = 'panel-password'
STATION_MAC = '54:bf:64:7e:ef:88'
NEW_MAC = 'a4:bb:6d:12:34:56'
LINK_LOCAL = 'fe80::ba27:ebff:fea1:afae%eno1'
HOST_KEYS = ['ssh-ed25519 AAAAPANELKEY', 'ecdsa-sha2-nistp256 AAAAPANELECDSA']
LINE = 'RAW seq=1 bits=1111111101110000101011111001111100000000 adc=1956,1558,1620\n'


@pytest.fixture(scope='module')
def nps():
    spec = importlib.util.spec_from_file_location('new_panel_pi_setup_t', SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakePanelPi:
    """The panel's Pi: its files, settings and service, as the program sees them."""

    def __init__(self, nps, *, prepared=False, network='nm', modules=True, mac=STATION_MAC):
        self.nps = nps
        self.files, self.modes = {}, {}
        self.config = ['[all]', 'dtparam=audio=on']
        self.network = network
        self.fallback = False
        self.nmaddress = ''
        self.modules = modules
        self.enabled = self.active = False
        self.reboots = 0
        self.root_commands = []
        if prepared:
            self.files[nps.SENDER] = nps.SENDER_IN_CODE.read_bytes()
            self.files[nps.UNIT] = nps.unit_for(mac).encode()
            self.files[nps.HOOK] = nps.HOOK_IN_CODE.read_bytes()
            self.modes[nps.HOOK] = '755'
            self.config += list(nps.CONFIG_LINES)
            self.fallback = network == 'dhcpcd'
            self.nmaddress = '192.168.0.73/24' if network == 'nm' else ''
            self.enabled = self.active = True
        self.at_address = prepared
        self.down = False

    def facts(self):
        lines = ['model=Raspberry Pi 3 Model B Plus Rev 1.4',
                 'os=Raspbian GNU/Linux 11 (bullseye)',
                 'modules=' + ('yes' if self.modules else 'no'),
                 'config=/boot/config.txt']
        lines += ['configline=' + line for line in self.config]
        lines.append('network=' + self.network)
        if self.fallback:
            lines.append('fallback=yes')
        if self.network == 'nm':
            lines.append('nmaddress=' + self.nmaddress)
        for path, data in self.files.items():
            lines.append('md5=%s %s' % (path, hashlib.md5(data).hexdigest()))
        lines += ['hookmode=' + self.modes.get(self.nps.HOOK, ''),
                  'enabled=' + ('enabled' if self.enabled else 'disabled'),
                  'active=' + ('active' if self.active else 'inactive'), 'sudo=yes']
        lines += ['hostkey=' + k for k in HOST_KEYS]
        return '\n'.join(lines) + '\n'

    def root(self, inner, stdin):
        self.root_commands.append(inner)
        put = re.search(r'install -m (\d+) "\$t" (\S+);', inner)
        if put:
            self.files[put.group(2)] = stdin.encode()
            self.modes[put.group(2)] = put.group(1)
            return 0
        if 'systemctl enable panel-sender.service' in inner:
            self.enabled = True
            return 0
        if '>> /boot/config.txt' in inner:
            added = shlex.split(inner.split('printf %s ', 1)[1])[0]
            self.config += [line for line in added.splitlines() if line and line[0] != '#']
            return 0
        if '>> /etc/dhcpcd.conf' in inner:
            self.fallback = True
            return 0
        if 'nmcli connection add' in inner:
            self.nmaddress = re.search(r'ipv4.addresses (\S+)', inner).group(1)
            return 0
        if 'reboot' in inner:
            self.reboots += 1
            self.active = self.enabled
            self.at_address = self.fallback or bool(self.nmaddress)
            return 0
        return 1

    def ssh(self, argv, stdin, env):
        password = (env or {}).get('NEW_ARM_SSH_PASSWORD')
        if password != PASSWORD:
            return subprocess.CompletedProcess(argv, 255, '', 'pi@x: Permission denied '
                                                              '(publickey,password).')
        remote = argv[-1]
        if remote == self.nps.FACTS:
            return subprocess.CompletedProcess(argv, 0, self.facts(), '')
        if remote.startswith('sudo -n sh -c '):
            code = self.root(shlex.split(remote)[4], stdin or '')
            return subprocess.CompletedProcess(argv, code, '', '' if code == 0 else 'refused')
        found = re.match(r'mkdir -p \S+ && cat > (\S+)\.tmp', remote)
        if found:
            self.files[found.group(1)] = (stdin or '').encode()
            return subprocess.CompletedProcess(argv, 0, '', '')
        return subprocess.CompletedProcess(argv, 1, '', 'unexpected: ' + remote[:60])

    def tcp(self, host):
        if self.down:
            return None
        if host == '192.168.0.73':
            return b'SSH-2.0' if self.at_address else None
        return b'SSH-2.0' if host == LINK_LOCAL and not self.at_address else None


class FakeStation:
    """The station computer's side: its port, the cable's neighbours, ssh to the Pi."""

    def __init__(self, pi, running=(), panel_port=True, mac=STATION_MAC):
        self.pi = pi
        self.running = list(running)
        self.panel_port = panel_port
        self.mac = mac
        self.calls = []

    def run(self, argv, stdin=None, env=None, timeout=60):
        argv = [str(a) for a in argv]
        self.calls.append(argv)
        ok = lambda out='': subprocess.CompletedProcess(argv, 0, out, '')  # noqa: E731
        if argv[:2] == ['ps', '-C']:
            return ok(''.join(n + '\n' for n in self.running))
        if argv[:2] == ['ip', '-o']:
            out = '2: enx00e06c0a2cbd    inet 192.168.0.220/24 brd 192.168.0.255 scope global\n'
            if self.panel_port:
                out += '3: eno1    inet 192.168.0.221/32 scope global eno1\n'
            return ok(out)
        if argv[0] == 'cat' and argv[1] == '/sys/class/net/eno1/address':
            return ok(self.mac + '\n')
        if argv[0] == 'ping':
            return ok()
        if argv[:3] == ['ip', '-6', 'neigh']:
            if self.pi.at_address:
                return ok('')
            return ok('fe80::ba27:ebff:fea1:afae lladdr b8:27:eb:a1:af:ae REACHABLE\n'
                      'fe80::1 lladdr 00:11:22:33:44:55 STALE\n')
        if argv[0] == 'ssh':
            return self.pi.ssh(argv, stdin, env)
        if argv[0] == 'ssh-keygen':
            return ok()
        return subprocess.CompletedProcess(argv, 127, '', 'unexpected %s' % argv)


class Clock:
    def __init__(self, pi):
        self.now, self.pi = 0.0, pi

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def setup_for(nps, tmp_path, pi, answers, check=False, **station):
    """Return (Setup, FakeStation) for one run."""
    home = tmp_path / 'home'
    home.mkdir(exist_ok=True)
    work = tmp_path / ('work%d' % len(list(tmp_path.glob('work*'))))
    work.mkdir()
    ui = nps.common.Ui(tmp_path / 'run.log', color=False, answers=list(answers),
                       steps=nps.STEPS)
    fake = FakeStation(pi, **station)

    def reader(host, port, seconds):
        if host != '192.168.0.73' or not (pi.active and pi.at_address):
            return None
        return LINE * int(seconds * 50)

    setup = nps.Setup(ui, fake, argparse.Namespace(check=check), home, work,
                      reader=reader, clock=Clock(pi), tcp=pi.tcp)
    return setup, fake


def test_a_new_card_is_found_on_the_cable_set_up_and_restarted(nps, tmp_path):
    pi = FakePanelPi(nps)
    setup, _ = setup_for(nps, tmp_path, pi, [PASSWORD, 'y'], mac=NEW_MAC)
    assert setup.run() == 0, setup.ui.failures
    assert pi.files[nps.SENDER] == nps.SENDER_IN_CODE.read_bytes()
    assert pi.files[nps.HOOK] == nps.HOOK_IN_CODE.read_bytes()
    assert pi.modes[nps.HOOK] == '755'
    unit = pi.files[nps.UNIT].decode()
    assert '--wake-mac %s ' % NEW_MAC in unit
    assert unit == nps.unit_for(NEW_MAC)
    assert all(line in pi.config for line in nps.CONFIG_LINES)
    assert pi.nmaddress == '192.168.0.73/24'
    assert pi.enabled and pi.active and pi.reboots == 1
    known = (tmp_path / 'home' / '.ssh' / 'known_hosts').read_text()
    assert known == ''.join('192.168.0.73 %s\n' % k for k in HOST_KEYS)
    log = (tmp_path / 'run.log').read_text()
    assert "The panel's readings arrive: 150 lines in 3 s" in log
    assert "READY: the control panel's computer is set up" in log
    assert PASSWORD not in log


def test_a_second_run_changes_nothing(nps, tmp_path):
    pi = FakePanelPi(nps)
    assert setup_for(nps, tmp_path, pi, [PASSWORD, 'y'])[0].run() == 0
    count = len(pi.root_commands)
    again, _ = setup_for(nps, tmp_path, pi, [PASSWORD])
    assert again.run() == 0, again.ui.failures
    assert again.ui.changes == []
    assert pi.root_commands[count:] == []
    assert pi.reboots == 1


@pytest.mark.parametrize('network', ['dhcpcd', 'nm'])
def test_the_card_there_now_passes_its_check_untouched(nps, tmp_path, network):
    """The old card in a new Pi: its check finds everything, and writes nothing."""
    pi = FakePanelPi(nps, prepared=True, network=network)
    setup, _ = setup_for(nps, tmp_path, pi, [PASSWORD], check=True)
    assert setup.run() == 0, setup.ui.failures
    assert pi.root_commands == []
    assert not (tmp_path / 'home' / '.ssh' / 'known_hosts').exists()


def test_a_dhcpcd_card_gets_demo_laptops_fallback(nps, tmp_path):
    pi = FakePanelPi(nps, network='dhcpcd')
    setup, _ = setup_for(nps, tmp_path, pi, [PASSWORD, 'y'])
    assert setup.run() == 0, setup.ui.failures
    assert pi.fallback and pi.nmaddress == ''


def test_the_fallback_is_demo_laptops_own(nps):
    """The dhcpcd block is demo-laptop.md s2's, line for line, but for its comment."""
    doc = (WS_ROOT / 'docs' / 'demo-laptop.md').read_text()
    block = doc.split("sudo tee -a /etc/dhcpcd.conf <<'EOF'\n", 1)[1].split('   EOF', 1)[0]
    keep = [line.strip() for line in block.splitlines()
            if line.strip() and not line.strip().startswith('#')]
    mine = [line.strip() for line in nps.FALLBACK.splitlines()
            if line.strip() and not line.startswith('#')]
    assert mine == keep == ['profile panel_fallback', 'static ip_address=192.168.0.73/24',
                            'interface eth0', 'fallback panel_fallback']


def test_check_names_what_a_new_card_lacks_and_writes_nothing(nps, tmp_path):
    pi = FakePanelPi(nps)
    pi.at_address = True        # found at its address, but bare
    setup, _ = setup_for(nps, tmp_path, pi, [PASSWORD], check=True)
    assert setup.run() == 1
    assert pi.root_commands == [] and pi.files == {}
    text = ' | '.join(setup.ui.failures)
    for words in ('The panel program is missing', 'lacks dtparam=i2c_arm=on',
                  'no fixed address', 'does not start by itself'):
        assert words in text, words


def test_a_card_without_the_python_modules_is_told_the_command(nps, tmp_path):
    pi = FakePanelPi(nps, modules=False)
    setup, _ = setup_for(nps, tmp_path, pi, [PASSWORD, 'y'])
    assert setup.run() == 1
    assert 'sudo apt install -y python3-rpi.gpio python3-smbus' in setup.ui.failures[0]
    assert pi.files == {} and pi.reboots == 0


def test_a_wrong_password_three_times_stops_it(nps, tmp_path):
    pi = FakePanelPi(nps)
    setup, _ = setup_for(nps, tmp_path, pi, ['a', 'b', 'c'])
    assert setup.run() == 1
    assert 'The password did not work three times' in setup.ui.failures[0]


def test_a_panel_not_found_says_what_to_check(nps, tmp_path):
    pi = FakePanelPi(nps)
    pi.down = True
    setup, fake = setup_for(nps, tmp_path, pi, [])
    fake.pi.at_address = True     # and no neighbour either
    assert setup.run() == 1
    assert "The control panel's computer was not found" in setup.ui.failures[0]


def test_the_stations_panel_port_must_be_set_up_first(nps, tmp_path):
    pi = FakePanelPi(nps)
    setup, _ = setup_for(nps, tmp_path, pi, [], panel_port=False)
    assert setup.run() == 1
    assert 'new_station_setup.py first' in setup.ui.failures[0]


def test_an_open_station_stops_it(nps, tmp_path):
    pi = FakePanelPi(nps)
    setup, _ = setup_for(nps, tmp_path, pi, [], running=['panel_driver'])
    assert setup.run() == 1
    assert 'The station is still open' in setup.ui.failures[0]


def test_a_failed_slider_read_is_a_warning(nps, tmp_path):
    pi = FakePanelPi(nps, prepared=True)
    setup, _ = setup_for(nps, tmp_path, pi, [PASSWORD], check=True)
    setup.reader = lambda host, port, seconds: LINE.replace('1558', '-') * 10
    assert setup.run() == 0
    assert any("A slider's reading failed" in w for w in setup.ui.warnings)


def test_the_unit_wakes_the_station_it_is_given(nps):
    text = nps.UNIT_IN_CODE.read_text()
    assert nps.unit_for(STATION_MAC) == text      # the code's copy names the OptiPlex
    assert nps.unit_for(NEW_MAC).count(NEW_MAC) == 1
    assert nps.md5(b'abc\n') == subprocess.run(['md5sum'], input=b'abc\n', capture_output=True
                                               ).stdout.split()[0].decode()


def test_link_local_raspberry_pis_only(nps):
    class Shell:
        def run(self, argv, timeout=60, **kw):
            out = ('fe80::ba27:ebff:fea1:afae lladdr b8:27:eb:a1:af:ae REACHABLE\n'
                   'fe80::1 lladdr 00:11:22:33:44:55 STALE\n'
                   'fe80::2 FAILED\n')
            return subprocess.CompletedProcess(argv, 0, out if argv[1] == '-6' else '', '')
    assert nps.link_local_pis(Shell(), 'eno1') == [LINK_LOCAL]


def test_the_facts_script_runs_in_bash(nps):
    done = subprocess.run(['bash', '-c', nps.FACTS], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    keys = {line.split('=', 1)[0] for line in done.stdout.splitlines() if '=' in line}
    assert {'model', 'os', 'modules', 'config', 'network', 'enabled', 'active', 'sudo',
            'uptime'} <= keys
