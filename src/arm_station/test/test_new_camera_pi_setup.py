"""
scripts/new_camera_pi_setup.py: set up a replacement camera computer, and check it.

The script talks to the camera computer only through ssh, run by a Shell, and
finds it through a scanner and a TCP probe; each is a seam. These tests put
a fake camera computer behind them (FakePi below), so a whole run is
exercised with no Pi and no network: the search, the password login, the
group, the shutdown rule, the settings, the service, the address move, the
station's host key, the restart, the cameras in their sockets and their
pictures. The settings script it sends runs for real, in a scratch home.

What the fake cannot show: that a real Pi's nmcli, sudo and sshd behave as
the fake does. Nothing here has run against a real camera computer.
"""

import argparse
import importlib.util
from pathlib import Path
import re
import shlex
import subprocess
import sys
import xml.dom.minidom

import pytest

WS_ROOT = Path(__file__).resolve().parents[3]
SCRIPT = WS_ROOT / 'scripts' / 'new_camera_pi_setup.py'

PI_HOST = '192.168.0.246'
NEW_IP = '192.168.0.131'
PI_MAC = 'd8:3a:dd:40:01:99'
PASSWORD = 'pi-password'
STATION_KEY = 'ssh-ed25519 AAAASTATIONKEY orbitalreach@station'
CARD_KEYS = ['ssh-ed25519 AAAACARDKEY', 'ecdsa-sha2-nistp256 AAAACARDECDSA']
OLD_KEY = 'ssh-ed25519 AAAAOLDCARDKEY'
DOMAIN = '16'


@pytest.fixture(scope='module')
def cps():
    """Import the script by path, since it is a script and not a module."""
    spec = importlib.util.spec_from_file_location('new_camera_pi_setup', SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeClock:
    """A monotonic clock that sleep() moves on, so waits take no time."""

    def __init__(self):
        self.now = 1000.0

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class FakePi:
    """A camera computer as the script sees it over ssh, with a real home folder."""

    def __init__(self, cps, home, ip=NEW_IP, *, keyed=True, prepared=True, settled=True,
                 profile=False):
        self.cps = cps
        self.home = Path(home)
        self.home.mkdir(parents=True, exist_ok=True)
        self.ip = ip
        self.keys = {STATION_KEY} if keyed else set()
        self.groups = ['orbitalreach', 'adm', 'sudo'] + (['video'] if settled else [])
        self.sudo_all = False
        self.sudo_shutdown = settled
        self.target = 'multi-user.target' if settled else 'graphical.target'
        self.service_enabled = 'enabled' if settled else 'disabled'
        self.service_active = 'active' if settled else 'inactive'
        self.ros = self.built = self.run_cameras = prepared
        self.model = 'Raspberry Pi 4 Model B Rev 1.4'
        self.codename = 'noble'
        self.profiles = ([('uuid-9', 'arm-lan', 'manual', PI_HOST + '/24', 'eth0')]
                         if profile else
                         [('uuid-1', 'Wired connection 1', 'auto', '', '')])
        self.host_keys = list(CARD_KEYS)
        self.throttled = '0x0'
        self.power_lines = []
        self.cameras = [cid for cid, _, _ in cps.pi_cameras(cps.CAMERAS_YAML)]
        self.socket = None
        self.uptime = 5000.0
        self.reboots = 0
        self.down = False
        self.root_commands = []
        self.user_scripts = 0
        if settled:
            config = self.home / '.config' / 'arm_station'
            config.mkdir(parents=True, exist_ok=True)
            (config / 'ros.env').write_text(
                'ROS_DOMAIN_ID=%s\nARM_DDS_PROFILE=~/.config/arm_station/fastdds.xml\n'
                'ARM_CAMERA_WIDTH=1600\nARM_CAMERA_HEIGHT=1200\n' % DOMAIN)
            (config / 'fastdds.xml').write_text(
                '<dds>\n<address>%s</address>\n</dds>\n' % PI_HOST)

    def camera_paths(self):
        ports = {cid: port for cid, _, port in self.cps.pi_cameras(self.cps.CAMERAS_YAML)}
        paths = []
        for cid in self.cameras:
            path = ports[cid]
            if self.socket:
                path = path.replace('usb-0:1.1.', 'usb-0:%s.' % self.socket)
            paths.append((path, 'Innomaker_U20CAM'))
        return paths

    def config_lines(self):
        config = self.home / '.config' / 'arm_station'
        lines = []
        env = config / 'ros.env'
        if env.exists():
            lines += ['rosenv=' + line for line in env.read_text().splitlines()]
        dds = config / 'fastdds.xml'
        if dds.exists():
            lines += ['ddsaddr=' + a for a in
                      re.findall(r'<address>([^<]*)</address>', dds.read_text())]
        return lines

    def facts(self):
        lines = ['user=orbitalreach', 'groups=' + ' '.join(self.groups),
                 'hostname=camera-computer', 'os=Ubuntu 24.04.3 LTS',
                 'codename=' + self.codename, 'arch=aarch64', 'model=' + self.model,
                 'ros=' + ('yes' if self.ros else 'no'),
                 'built=' + ('yes' if self.built else 'no'),
                 'run_cameras=' + ('yes' if self.run_cameras else 'no'),
                 'commit=1234567',
                 'sudo_all=' + ('yes' if self.sudo_all else 'no'),
                 'sudo_shutdown=' + ('yes' if self.sudo_shutdown else 'no')]
        lines += self.config_lines()
        lines += ['target=' + self.target, 'service_enabled=' + self.service_enabled,
                  'service_active=' + self.service_active,
                  'addr=eth0 %s/24' % self.ip, 'mac=eth0 ' + PI_MAC, 'nmcli=yes']
        for uuid, name, method, addrs, ifname in self.profiles:
            lines.append('profile=%s|%s|%s|%s|%s|eth0' % (uuid, name, method, addrs, ifname))
        for n, (path, product) in enumerate(self.camera_paths()):
            lines.append('v4lpath=%s /dev/video%d' % (path, 2 * n))
            lines.append('v4lid=usb-%s_SN%04d-video-index0 /dev/video%d' % (product, n, 2 * n))
        lines += ['hostkey=' + k for k in self.host_keys]
        lines += ['throttled=' + self.throttled] + self.power_lines
        lines += ['uptime=%.2f' % self.uptime]
        return '\n'.join(lines) + '\n'

    def root(self, inner):
        """Do what root would do with `inner` on the camera computer."""
        self.root_commands.append(inner)
        if 'usermod -aG video orbitalreach' in inner:
            self.groups.append('video')
        elif 'visudo -cf' in inner:
            assert self.cps.SUDOERS_FILE in inner
            self.sudo_shutdown = True
        elif 'set-default multi-user.target' in inner:
            self.target = 'multi-user.target'
        elif 'systemctl enable arm-cameras.service' in inner:
            self.service_enabled = 'enabled'
        elif 'nmcli connection' in inner:
            if 'connection add' in inner:
                self.profiles.append(('uuid-9', 'arm-lan', 'manual', PI_HOST + '/24', 'eth0'))
            self.ip = PI_HOST
        elif 'shutdown -r now' in inner:
            self.reboots += 1
            self.uptime = 1.0
            self.down = True
            self.service_active = 'active' if self.service_enabled == 'enabled' else 'inactive'
        return 0, ''

    def run_user_script(self, stdin):
        """Run the settings script for real, with this fake Pi's home as HOME."""
        self.user_scripts += 1
        done = subprocess.run([sys.executable, '-'], input=stdin, capture_output=True,
                              text=True, env={'HOME': str(self.home), 'PATH': '/usr/bin:/bin'},
                              timeout=30)
        return done.returncode, done.stdout, done.stderr


class FakeStation:
    """The station computer's side: ps, ip, git, ssh -G, ssh-keygen, and ssh itself."""

    def __init__(self, cps, home, pi, running=(), known=OLD_KEY):
        self.cps = cps
        self.home = Path(home)
        self.pi = pi
        self.running = list(running)
        self.calls = []
        self.neighbours = ''
        ssh_dir = self.home / '.ssh'
        ssh_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        (ssh_dir / 'id_ed25519').write_text('private\n')
        (ssh_dir / 'id_ed25519.pub').write_text(STATION_KEY + '\n')
        self.known = ssh_dir / 'known_hosts'
        self.known.write_text('%s %s\n' % (PI_HOST, known))

    def run(self, argv, stdin=None, env=None, timeout=60):
        self.calls.append((list(argv), stdin, env))
        done = lambda code=0, out='', err='': subprocess.CompletedProcess(  # noqa: E731
            argv, code, out, err)
        if argv[0] == 'ps':
            return done(0, ''.join('%d %s\n' % (100 + i, n) for i, n in enumerate(self.running)))
        if argv[:2] == ['ip', '-o']:
            return done(0, '2: enx00e06c0a2cbd    inet 192.168.0.220/24 brd x scope global\n'
                           '2: enx00e06c0a2cbd    inet 192.168.50.220/24 brd x scope global\n'
                           '3: eno1    inet 192.168.0.221/32 brd x scope global\n')
        if argv[:3] == ['ip', 'neigh', 'show']:
            return done(0, self.neighbours)
        if argv[0] == 'git':
            return done(0, '1234567\n')
        if argv[:2] == ['ssh', '-G']:
            return done(0, 'user orbitalreach\nidentityfile %s/.ssh/id_ed25519\n'
                           'userknownhostsfile %s ~/.ssh/known_hosts2\n'
                        % (self.home, self.known))
        if argv[0] == 'ssh-keygen' and argv[1] == '-R':
            host, path = argv[2], Path(argv[4])
            lines = [line for line in path.read_text().splitlines()
                     if line.split()[0] != host]
            path.write_text(''.join(line + '\n' for line in lines))
            return done()
        if argv[0] == 'ssh':
            return self.ssh(argv, stdin, env, done)
        raise AssertionError('unexpected command %r' % (argv,))

    def ssh(self, argv, stdin, env, done):
        pi = self.pi
        user, host = argv[-2].split('@')
        assert user == 'orbitalreach'
        remote = argv[-1]
        opts = dict(argv[i + 1].split('=', 1) for i, a in enumerate(argv[:-2]) if a == '-o')
        if pi.down or host != pi.ip:
            return done(255, '', 'ssh: connect to host %s port 22: No route to host' % host)
        known = opts.get('UserKnownHostsFile')
        if known is None:
            entries = self.known.read_text().splitlines()
            if not any(line == '%s %s' % (host, pi.host_keys[0]) for line in entries):
                return done(255, '', 'Host key verification failed.')
        elif opts.get('StrictHostKeyChecking') == 'yes':
            entries = Path(known).read_text().splitlines()
            if not any(line.split(' ', 1)[1] in pi.host_keys for line in entries):
                return done(255, '', 'Host key verification failed.')
        if opts.get('BatchMode') == 'no':
            if env.get('NEW_ARM_SSH_PASSWORD') != PASSWORD:
                return done(255, '', 'orbitalreach@%s: Permission denied (publickey,password).'
                            % host)
        elif STATION_KEY not in pi.keys:
            return done(255, '', 'orbitalreach@%s: Permission denied (publickey,password).'
                        % host)
        return self.remote(remote, stdin, done)

    def remote(self, remote, stdin, done):
        pi = self.pi
        cps = self.cps
        if remote == 'true':
            return done()
        if remote.startswith('KEY='):
            key = shlex.split(remote)[0][4:]
            if key in pi.keys:
                return done(0, 'KEY_PRESENT\n')
            pi.keys.add(key)
            return done(0, 'KEY_ADDED\n')
        if remote == 'bash -s':
            assert stdin == cps.FACTS
            return done(0, pi.facts())
        if remote == 'python3 -':
            code, out, err = pi.run_user_script(stdin)
            return done(code, out, err)
        if remote == cps.PRINT_UNIT:
            if not pi.run_cameras:
                return done(1, '', 'bash: run_cameras.sh: No such file or directory')
            return done(0, 'UNIT /tmp/tmp.unit123\n')
        if remote.startswith('sudo '):
            words = shlex.split(remote)
            if words[1] == '-S':
                assert stdin == PASSWORD + '\n'
            elif not pi.sudo_all:
                return done(1, '', 'sudo: a password is required')
            assert words[-3:-1] == ['sh', '-c'], words
            inner = words[-1]
            if inner.startswith('setsid nohup sh -c '):
                inner = shlex.split(inner)[4]
            code, err = pi.root(inner)
            return done(code, '', err)
        if remote == "cut -d' ' -f1 /proc/uptime":
            return done(0, '%.2f 1.0\n' % pi.uptime)
        raise AssertionError('unexpected remote command %r' % remote)


def make_setup(cps, tmp_path, monkeypatch, pi, *, answers, candidates=(), running=(),
               known=OLD_KEY, pictures=None, **flags):
    """Return (Setup, FakeStation) for one run, with the station's ros.env written."""
    monkeypatch.delenv('CAMERA_PI_HOST', raising=False)
    monkeypatch.delenv('ROS_DOMAIN_ID', raising=False)
    home = tmp_path / 'station'
    config = home / '.config' / 'arm_station'
    config.mkdir(parents=True)
    (config / 'ros.env').write_text('ROS_DOMAIN_ID=%s\nMYCOBOT_HOST=192.168.50.2\n' % DOMAIN)
    station = FakeStation(cps, home, pi, running, known)
    work = tmp_path / 'work'
    work.mkdir()
    args = argparse.Namespace(check=False, address=None, no_restart=False, yes=False,
                              stick=None)
    vars(args).update(flags)
    ui = cps.common.Ui(tmp_path / 'run.log', color=False, answers=list(answers),
                       steps=cps.STEPS)
    scanned = []

    def scanner(shell, networks, skip):
        scanned.append(([str(n) for n in networks], set(skip)))
        return list(candidates)

    def tcp(host):
        if pi.down:
            pi.down = False
            return None
        return b'SSH-2.0-OpenSSH_9.6p1 Ubuntu-3ubuntu13' if host == pi.ip else None

    asked = []

    def fake_pictures(shell, ids, seconds):
        asked.append(list(ids))
        seen = pictures(ids) if pictures else {cid: True for cid in ids}
        return seen, subprocess.CompletedProcess([], 0, '', '')

    setup = cps.Setup(ui, station, args, home, work, scanner=scanner, clock=FakeClock(),
                      tcp=tcp, pictures=fake_pictures)
    setup.scanned = scanned
    setup.asked = asked
    return setup, station


def candidate(cps, ip=NEW_IP, mac=PI_MAC, device='enx00e06c0a2cbd'):
    return cps.Candidate(ip, mac, 'SSH-2.0-OpenSSH_9.6p1 Ubuntu-3ubuntu13', device)


def log_of(tmp_path):
    return (tmp_path / 'run.log').read_text()


# --- whole runs -------------------------------------------------------------

def test_the_old_card_in_a_new_board_is_found_given_its_address_and_checked(
        cps, tmp_path, monkeypatch):
    """The card had .246 from the router; on a new board it is found by search and keeps it."""
    pi = FakePi(cps, tmp_path / 'pi')
    # Its key opens it, so no question before setting it up; sudo still wants
    # the password, once, for the address.
    setup, station = make_setup(cps, tmp_path, monkeypatch, pi, answers=[PASSWORD, 'y'],
                                candidates=[candidate(cps)], known=CARD_KEYS[0])
    assert setup.run() == 0, setup.ui.failures
    nm = [c for c in pi.root_commands if 'nmcli connection add' in c]
    assert len(nm) == 1, pi.root_commands
    assert 'ifname eth0 con-name arm-lan' in nm[0]
    assert 'ipv4.method manual ipv4.addresses 192.168.0.246/24' in nm[0]
    assert nm[0].endswith('&& nmcli connection up arm-lan')
    assert pi.ip == PI_HOST
    # The same card, so the same identity: the station's trust is unchanged.
    assert station.known.read_text() == '%s %s\n' % (PI_HOST, CARD_KEYS[0])
    assert not any(argv[0] == 'ssh-keygen' for argv, _, _ in station.calls)
    assert pi.reboots == 1
    # Nothing else was needed: no group, no rule, no service, no target.
    assert [c for c in pi.root_commands if 'nmcli' not in c and 'shutdown' not in c] == []
    assert setup.asked == [pi.cameras]
    log = log_of(tmp_path)
    assert 'READY: the station can use the camera computer at 192.168.0.246' in log
    assert PASSWORD not in log


def test_a_prepared_card_at_its_address_gets_the_stations_trust(cps, tmp_path, monkeypatch):
    """A new card comes up at .246 with the key; the station drops the old card's host key."""
    pi = FakePi(cps, tmp_path / 'pi', ip=PI_HOST, profile=True)
    setup, station = make_setup(cps, tmp_path, monkeypatch, pi, answers=['y', PASSWORD])
    assert setup.run() == 0, setup.ui.failures
    known = station.known.read_text()
    assert OLD_KEY not in known
    for key in CARD_KEYS:
        assert '%s %s\n' % (PI_HOST, key) in known
    assert not [c for c in pi.root_commands if 'nmcli' in c]
    # The search ran once, to be sure no second camera computer is about.
    assert len(setup.scanned) == 1
    assert pi.reboots == 1


def test_a_card_that_lacks_the_settings_gets_them(cps, tmp_path, monkeypatch):
    """Video, the shutdown rule, the target, the service and the settings, each done once."""
    pi = FakePi(cps, tmp_path / 'pi', ip=PI_HOST, keyed=False, settled=False, profile=True)
    setup, station = make_setup(cps, tmp_path, monkeypatch, pi, answers=['y', PASSWORD, 'y'])
    assert setup.run() == 0, setup.ui.failures
    assert STATION_KEY in pi.keys
    assert 'video' in pi.groups
    assert pi.sudo_shutdown
    assert pi.target == 'multi-user.target'
    assert pi.service_enabled == 'enabled'
    units = [c for c in pi.root_commands if 'install -m 0644' in c]
    assert units == ['install -m 0644 /tmp/tmp.unit123 /etc/systemd/system/arm-cameras.service'
                     ' && systemctl daemon-reload && systemctl enable arm-cameras.service; '
                     's=$?; rm -f /tmp/tmp.unit123; exit $s']
    config = pi.home / '.config' / 'arm_station'
    assert (config / 'ros.env').read_text() == (
        'ROS_DOMAIN_ID=16\nARM_DDS_PROFILE=~/.config/arm_station/fastdds.xml\n')
    assert (config / 'fastdds.xml').read_text() == cps.dds_profile(PI_HOST)
    sudoers = [c for c in pi.root_commands if 'visudo' in c]
    assert len(sudoers) == 1
    assert shlex.quote(cps.SUDOERS_LINE) in sudoers[0]
    log = log_of(tmp_path)
    assert PASSWORD not in log


def test_a_second_run_changes_nothing(cps, tmp_path, monkeypatch):
    pi = FakePi(cps, tmp_path / 'pi', ip=PI_HOST, keyed=False, settled=False, profile=True)
    setup, _ = make_setup(cps, tmp_path, monkeypatch, pi, answers=['y', PASSWORD, 'y'])
    assert setup.run() == 0, setup.ui.failures
    done = list(pi.root_commands)
    (tmp_path / 'station').rename(tmp_path / 'station1')
    (tmp_path / 'work').rename(tmp_path / 'work1')
    again, _ = make_setup(cps, tmp_path, monkeypatch, pi, answers=['n'],
                          known=CARD_KEYS[0])
    assert again.run() == 0, again.ui.failures
    assert pi.root_commands == done
    assert again.ui.changes == []


def test_a_service_left_unstarted_says_how_to_start_it(cps, tmp_path, monkeypatch):
    pi = FakePi(cps, tmp_path / 'pi', ip=PI_HOST, keyed=False, settled=False, profile=True)
    setup, _ = make_setup(cps, tmp_path, monkeypatch, pi, answers=['y', PASSWORD, 'n'])
    assert setup.run() == 1
    assert len(setup.ui.failures) == 1
    assert 'answer y to the restart' in setup.ui.failures[0]


def test_the_settings_keep_the_old_cards_other_lines_and_make_it_the_first_pi(
        cps, tmp_path, monkeypatch):
    """A card from the second camera Pi becomes the first; its other settings stay."""
    pi = FakePi(cps, tmp_path / 'pi', ip=PI_HOST, profile=True)
    env = pi.home / '.config' / 'arm_station' / 'ros.env'
    env.write_text('# mine\nROS_DOMAIN_ID=42\nARM_CAMERA_HOST=pi3\nARM_CAMERA_WIDTH=1600\n'
                   'ROS_DOMAIN_ID=43\n')
    setup, _ = make_setup(cps, tmp_path, monkeypatch, pi, answers=['n'], known=CARD_KEYS[0])
    assert setup.run() == 0, setup.ui.failures
    assert env.read_text() == ('# mine\nROS_DOMAIN_ID=16\nARM_CAMERA_WIDTH=1600\n'
                               'ARM_DDS_PROFILE=~/.config/arm_station/fastdds.xml\n')
    assert env.with_name('ros.env.before-setup').read_text().startswith('# mine\nROS_DOMAIN_ID=42')
    # The profile already named .246: the old card's own file is kept.
    dds = env.with_name('fastdds.xml')
    assert dds.read_text() == '<dds>\n<address>%s</address>\n</dds>\n' % PI_HOST
    assert any('ARM_CAMERA_HOST' in c and 'ROS_DOMAIN_ID' in c for c in setup.ui.changes)


def test_a_card_that_was_never_prepared_is_sent_back(cps, tmp_path, monkeypatch):
    pi = FakePi(cps, tmp_path / 'pi', keyed=False, prepared=False, settled=False)
    setup, _ = make_setup(cps, tmp_path, monkeypatch, pi, answers=['y', PASSWORD],
                          candidates=[candidate(cps)])
    assert setup.run() == 2
    assert pi.root_commands == []
    assert pi.user_scripts == 0
    assert any('it was not prepared' in f and 'New Card' in f for f in setup.ui.failures)


def test_a_raspberry_pi_5_is_refused(cps, tmp_path, monkeypatch):
    pi = FakePi(cps, tmp_path / 'pi', ip=PI_HOST, profile=True)
    pi.model = 'Raspberry Pi 5 Model B Rev 1.0'
    setup, _ = make_setup(cps, tmp_path, monkeypatch, pi, answers=['y'])
    assert setup.run() == 2
    assert any('Raspberry Pi 4 Model B' in f for f in setup.ui.failures)
    assert pi.root_commands == []


def test_check_changes_nothing_on_a_camera_computer_that_is_set_up(cps, tmp_path, monkeypatch):
    pi = FakePi(cps, tmp_path / 'pi', ip=PI_HOST, profile=True)
    setup, station = make_setup(cps, tmp_path, monkeypatch, pi, answers=[], check=True,
                                known=CARD_KEYS[0])
    assert setup.run() == 0, setup.ui.failures
    assert pi.root_commands == []
    assert pi.user_scripts == 0
    assert setup.scanned == []
    assert not any(argv[0] == 'ssh-keygen' for argv, _, _ in station.calls)
    assert 'READY' in log_of(tmp_path)


def test_check_on_the_card_there_now_warns_only_of_the_reservation(cps, tmp_path, monkeypatch):
    """The camera computer as it is today: .246 by the router, every other line OK."""
    pi = FakePi(cps, tmp_path / 'pi', ip=PI_HOST)
    setup, _ = make_setup(cps, tmp_path, monkeypatch, pi, answers=[], check=True,
                          known=CARD_KEYS[0])
    assert setup.run() == 0, setup.ui.failures
    assert len(setup.ui.warnings) == 1
    assert "only by the router's reservation" in setup.ui.warnings[0]


def test_check_while_the_station_is_open_is_allowed_but_set_up_is_not(cps, tmp_path, monkeypatch):
    pi = FakePi(cps, tmp_path / 'pi', ip=PI_HOST, profile=True)
    setup, _ = make_setup(cps, tmp_path, monkeypatch, pi, answers=[], check=True,
                          running=['rviz2'], known=CARD_KEYS[0])
    assert setup.run() == 0, setup.ui.failures
    (tmp_path / 'station').rename(tmp_path / 'station1')
    (tmp_path / 'work').rename(tmp_path / 'work1')
    again, _ = make_setup(cps, tmp_path, monkeypatch, pi, answers=['y'],
                          running=['rviz2'], known=CARD_KEYS[0])
    assert again.run() == 2
    assert 'The station is still open' in again.ui.failures[0]


def test_two_camera_computers_on_the_network_stop_it(cps, tmp_path, monkeypatch):
    pi = FakePi(cps, tmp_path / 'pi', ip=PI_HOST, profile=True)
    setup, _ = make_setup(cps, tmp_path, monkeypatch, pi, answers=['y'],
                          candidates=[candidate(cps)])
    assert setup.run() == 2
    assert 'Two camera computers' in setup.ui.failures[0]
    assert pi.root_commands == []


def test_the_search_never_offers_the_panels_pi(cps, tmp_path, monkeypatch):
    """The control panel's Pi is a Raspberry Pi on eno1: skipped by address and by port."""
    pi = FakePi(cps, tmp_path / 'pi')
    panel = candidate(cps, ip='192.168.0.73', mac='b8:27:eb:00:00:01', device='eno1')
    setup, _ = make_setup(cps, tmp_path, monkeypatch, pi, answers=[PASSWORD, 'y'],
                          candidates=[panel, candidate(cps)], known=CARD_KEYS[0])
    assert setup.run() == 0, setup.ui.failures
    assert cps.PANEL_PI_HOST in setup.scanned[0][1]
    assert setup.scanned[0][0] == ['192.168.0.0/24', '192.168.50.0/24']


def test_a_pi_that_does_not_answer_ssh_is_named_as_unprepared(cps, tmp_path, monkeypatch):
    pi = FakePi(cps, tmp_path / 'pi')
    setup, station = make_setup(cps, tmp_path, monkeypatch, pi, answers=['n', ''])
    station.neighbours = ('192.168.0.131 lladdr dc:a6:32:cd:ab:d7 STALE\n'
                          '192.168.0.73 lladdr b8:27:eb:00:00:01 REACHABLE\n'
                          '192.168.0.1 lladdr 50:91:e3:41:b3:c8 REACHABLE\n')
    assert setup.run() == 2
    assert any('A Raspberry Pi answers at 192.168.0.131, but not to SSH' in w
               for w in setup.ui.warnings)
    assert not any('192.168.0.73' in w for w in setup.ui.warnings)


def test_the_hub_in_another_socket_is_said_as_such(cps, tmp_path, monkeypatch):
    pi = FakePi(cps, tmp_path / 'pi', ip=PI_HOST, profile=True)
    pi.socket = '1.3'
    setup, _ = make_setup(cps, tmp_path, monkeypatch, pi, answers=[], check=True,
                          known=CARD_KEYS[0])
    assert setup.run() == 1
    assert len(setup.ui.failures) == 1
    assert "The cameras' hub is plugged into a different USB socket" in setup.ui.failures[0]
    assert 'under socket 1.3; the station expects 1.1' in setup.ui.failures[0]
    assert setup.asked == []


def test_a_camera_out_of_its_socket_is_named(cps, tmp_path, monkeypatch):
    pi = FakePi(cps, tmp_path / 'pi', ip=PI_HOST, profile=True)
    gone = pi.cameras.pop(1)
    setup, _ = make_setup(cps, tmp_path, monkeypatch, pi, answers=[], check=True,
                          known=CARD_KEYS[0])
    assert setup.run() == 1
    label = {cid: label for cid, label, _ in cps.pi_cameras(cps.CAMERAS_YAML)}[gone]
    assert setup.ui.failures == [f for f in setup.ui.failures if f.startswith(label)]
    assert len(setup.ui.failures) == 1
    assert setup.asked == [pi.cameras]


def test_a_camera_whose_pictures_do_not_arrive_fails(cps, tmp_path, monkeypatch):
    pi = FakePi(cps, tmp_path / 'pi', ip=PI_HOST, profile=True)
    quiet = pi.cameras[0]
    setup, _ = make_setup(cps, tmp_path, monkeypatch, pi, answers=[], check=True,
                          known=CARD_KEYS[0],
                          pictures=lambda ids: {cid: cid != quiet for cid in ids})
    assert setup.run() == 1
    assert len(setup.ui.failures) == 1
    assert 'no pictures reached this computer' in setup.ui.failures[0]


def test_a_power_shortage_is_a_warning(cps, tmp_path, monkeypatch):
    pi = FakePi(cps, tmp_path / 'pi', ip=PI_HOST, profile=True)
    pi.throttled = '0x50000'
    setup, _ = make_setup(cps, tmp_path, monkeypatch, pi, answers=[], check=True,
                          known=CARD_KEYS[0])
    assert setup.run() == 0
    assert any('short of power since it started' in w for w in setup.ui.warnings)


def test_power_is_read_from_the_kernel_where_vcgencmd_says_nothing(cps, tmp_path, monkeypatch):
    pi = FakePi(cps, tmp_path / 'pi', ip=PI_HOST, profile=True)
    pi.throttled = ''
    pi.power_lines = ['volt_alarm=0', 'undervoltage_logged=1']
    setup, _ = make_setup(cps, tmp_path, monkeypatch, pi, answers=[], check=True,
                          known=CARD_KEYS[0])
    assert setup.run() == 0
    assert any('short of power since it started' in w for w in setup.ui.warnings)


# --- the pieces -------------------------------------------------------------

def test_the_dds_profile_parses_and_names_one_address_as_station_env_reads_it(cps):
    text = cps.dds_profile(PI_HOST)
    xml.dom.minidom.parseString(text.encode())
    # station_env.sh and run_cameras.sh read the addresses with this sed.
    done = subprocess.run(['sed', '-n', r's:.*<address>\([^<]*\)</address>.*:\1:p'],
                          input=text, capture_output=True, text=True, check=True)
    assert done.stdout == PI_HOST + '\n'
    assert '<useBuiltinTransports>false</useBuiltinTransports>' in text
    assert '--' not in text.split('<!--', 1)[1].split('-->', 1)[0]


def test_the_shutdown_rule_is_the_one_the_station_runs(cps):
    """The rule's command, word for word, is what switches.py and camera_pi_power.py send."""
    switches = (WS_ROOT / 'src' / 'arm_station' / 'arm_station' / 'power' /
                'switches.py').read_text()
    sent = re.search(r"CAMERA_PI_SHUTDOWN = 'sudo -n (.*)'", switches).group(1)
    assert cps.SUDOERS_LINE == 'orbitalreach ALL=(root) NOPASSWD: %s\n' % sent
    assert re.search(r"CAMERA_PI_USER = '%s'" % cps.PI_USER, switches)
    assert re.search(r"CAMERA_PI_HOST = '%s'" % re.escape(cps.DEFAULT_PI_HOST), switches)


def test_the_camera_list_is_the_four_corners(cps):
    ids = [cid for cid, _, _ in cps.pi_cameras(cps.CAMERAS_YAML)]
    assert ids == ['front_left', 'front_right', 'back_left', 'back_right']


@pytest.mark.parametrize('throttled, alarm, logged, status, words', [
    ('0x0', '', '', 'ok', 'since it started'),
    ('0x50000', '', '', 'warn', 'since it started'),
    ('0x50005', '', '', 'warn', 'NOW'),
    ('0xe0000', '', '', 'ok', 'since it started'),
    # vcgencmd silent: the rpi_volt alarm and the kernel log instead.
    ('', '1', '0', 'warn', 'NOW'),
    ('', '0', '1', 'warn', 'since it started'),
    ('', '0', '0', 'ok', 'since it started'),
    ('', '0', '', 'ok', 'could not be read'),
    ('', '', '2', 'warn', 'since it started'),
    ('', '', '', 'info', 'could not read'),
    ('nonsense', '', '', 'info', 'could not read')])
def test_power_notes(cps, throttled, alarm, logged, status, words):
    (got, text), = cps.power_notes(throttled, alarm, logged)
    assert (got, words in text) == (status, True), text


def test_mounts_under_finds_a_stick_with_a_space_in_its_name(cps):
    text = ('/dev/sda1 / ext4 rw 0 0\n'
            '/dev/sdb1 /media/orbitalreach/MY\\040STICK vfat rw 0 0\n'
            '/dev/sdc1 /media/someoneelse/X vfat rw 0 0\n')
    assert cps.mounts_under(text, '/media/orbitalreach') == ['/media/orbitalreach/MY STICK']


def test_the_settings_script_runs_on_the_pis_python():
    """Nothing in it newer than Ubuntu 24.04's Python 3.12; compiled, not run."""
    spec = importlib.util.spec_from_file_location('cps_compile', SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    compile(module.user_settings_script('16', PI_HOST), '<settings>', 'exec')
    compile(module.PICTURE_CHECK, '<pictures>', 'exec')


def test_the_unit_comes_from_run_cameras(cps):
    """--print-service prints the unit install_service installs, and changes nothing."""
    done = subprocess.run([str(WS_ROOT / 'scripts' / 'run_cameras.sh'), '--print-service'],
                          capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
    assert done.stderr == ''
    assert '\nExecStart=%s/scripts/run_cameras.sh\n' % WS_ROOT in done.stdout
    assert '\nSupplementaryGroups=video\n' in done.stdout
    assert '\nRestart=always\n' in done.stdout
