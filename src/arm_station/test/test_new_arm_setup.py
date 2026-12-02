"""
scripts/new_arm_setup.py: set up a replacement arm, and check it.

The script talks to the arm only through ssh, run by a Shell, and finds it
through a scanner and a TCP probe; every one of those is a seam. These tests
put a fake arm behind them (FakeArm below), so a whole run is exercised with
no arm and no network: the search, the password login, the key, the group,
the address move, the station's host key, the restart and the checks.

What the fake cannot show: that the real arm's nmcli, sudo and sshd behave
as the fake does. Nothing here has run against a real arm.
"""

import argparse
import ast
import importlib.util
import ipaddress
from pathlib import Path
import shlex
import subprocess

import pytest

WS_ROOT = Path(__file__).resolve().parents[3]
SCRIPT = WS_ROOT / 'scripts' / 'new_arm_setup.py'

ARM_HOST = '192.168.50.2'
NEW_IP = '192.168.0.57'
PASSWORD = 'arm-password'
STATION_KEY = 'ssh-ed25519 AAAASTATIONKEY orbitalreach@station'
NEW_KEYS = ['ssh-ed25519 AAAANEWARMKEY', 'ecdsa-sha2-nistp256 AAAANEWARMECDSA']
OLD_KEY = 'ssh-ed25519 AAAAOLDARMKEY'
ESP32 = 'usb-Silicon_Labs_CP2102_USB_to_UART_Bridge_Controller_0001-if00-port0'
LIDAR = ('usb-Silicon_Labs_CP2102N_USB_to_UART_Bridge_Controller_'
         'a2621b78ed31f111ac6e8d5f30d20014-if00-port0')
# The pymycobot calls that can move the arm or change its state, as
# test_mycobot_probe.py lists them.
MOTION_CALLS = (
    'send_angle', 'send_angles', 'send_radians', 'send_coord', 'send_coords',
    'sync_send_angles', 'sync_send_coords', 'jog_angle', 'jog_coord',
    'jog_increment', 'jog_stop', 'set_encoder', 'set_encoders',
    'release_all_servos', 'release_servo', 'focus_servo', 'power_off',
    'power_on', 'set_gripper_value', 'set_gripper_state', 'set_free_mode',
    'set_fresh_mode', 'set_joint_min', 'set_joint_max', 'pause', 'resume',
    'stop', 'set_basic_output', 'set_pin_mode', 'set_digital_output',
)


@pytest.fixture(scope='module')
def nas():
    """Import the script by path, since it is a script and not a module."""
    spec = importlib.util.spec_from_file_location('new_arm_setup', SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# --- the fake arm and the fake station --------------------------------------

class FakeClock:
    """A monotonic clock that sleep() moves on, so waits take no time."""

    def __init__(self):
        self.now = 1000.0

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class FakeArm:
    """A factory myCobot 280 JN as the script sees it over ssh."""

    def __init__(self, nas, ip=NEW_IP, ready=False):
        self.nas = nas
        self.ip = ip
        self.keys = {STATION_KEY} if ready else set()
        self.groups = ['er', 'adm', 'sudo', 'video'] + (['dialout'] if ready else [])
        self.sudo_all = True
        self.sudo_shutdown = True
        self.profiles = ([('uuid-1', 'laptop-direct', 'manual', ARM_HOST + '/24', 'eth0')]
                         if ready else [])
        self.host_keys = list(NEW_KEYS)
        self.relay = 'ARGS self,host,port,serial_num,baud'
        self.port_states = ['getty', 'ready']
        self.angles = '[-2.81, -79.89, -73.47, -21.26, 94.92, 0.43]'
        self.serials = [ESP32, LIDAR]
        self.cameras = [('wrist', 'Arducam_USB_Camera'), ('overhead', 'HD_USB_Camera')]
        self.uptime = 5000.0
        self.reboots = 0
        self.down = False
        self.root_commands = []

    def camera_paths(self):
        ports = {cid: port for cid, _, port in self.nas.jetson_cameras(self.nas.CAMERAS_YAML)}
        return [(ports[cid], product) for cid, product in self.cameras if cid in ports]

    def facts(self):
        lines = ['user=er', 'groups=' + ' '.join(self.groups), 'hostname=nano',
                 'os=Ubuntu 20.04.6 LTS', 'python=3.8.10', 'pyserial=3.4',
                 'pymycobot=4.0.4b5', 'relay=' + self.relay,
                 'sudo_all=' + ('yes' if self.sudo_all else 'no'),
                 'sudo_shutdown=' + ('yes' if self.sudo_shutdown else 'no'),
                 'addr=eth0 %s/24' % self.ip, 'addr=wlan0 10.42.0.1/24',
                 'mac=eth0 3c:6d:66:00:00:01', 'nmcli=yes']
        for uuid, name, method, addrs, ifname in self.profiles:
            lines.append('profile=%s|%s|%s|%s|%s|eth0' % (uuid, name, method, addrs, ifname))
        lines += ['tty=777', 'nvgetty=inactive', 'autostart=yes', 'autologin=er',
                  'relay_running=no']
        lines += ['serial=' + s for s in self.serials]
        for n, (path, product) in enumerate(self.camera_paths()):
            lines.append('v4lpath=%s /dev/video%d' % (path, 2 * n))
            lines.append('v4lid=usb-%s_SN0001-video-index0 /dev/video%d' % (product, 2 * n))
        lines += ['hostkey=' + k for k in self.host_keys]
        lines.append('uptime=%.2f' % self.uptime)
        return '\n'.join(lines) + '\n'

    def root(self, inner):
        """Do what root would do with `inner` on the arm."""
        self.root_commands.append(inner)
        if 'usermod -aG dialout er' in inner:
            self.groups.append('dialout')
        elif 'visudo -cf' in inner:
            self.sudo_shutdown = True
        elif 'nmcli connection' in inner:
            if 'connection add' in inner:
                self.profiles.append(('uuid-2', 'laptop-direct', 'manual',
                                      ARM_HOST + '/24', 'eth0'))
            self.ip = ARM_HOST
        elif 'shutdown -r now' in inner:
            self.reboots += 1
            # Seconds since its kernel started: less than the restart took.
            self.uptime = 1.0
            self.down = True
        return 0, ''


class FakeStation:
    """
    The station computer's side: ps, ip, ssh -G, ssh-keygen, and ssh itself.

    ssh trusts the arm's host key by its known_hosts the way OpenSSH does:
    the station's own file, a scratch file that accepts new keys, or a
    pinned file that must hold the arm's key.
    """

    def __init__(self, nas, home, arm, running=()):
        self.nas = nas
        self.home = Path(home)
        self.arm = arm
        self.running = list(running)
        self.calls = []
        ssh_dir = self.home / '.ssh'
        ssh_dir.mkdir(mode=0o700, exist_ok=True)
        (ssh_dir / 'id_ed25519').write_text('private\n')
        (ssh_dir / 'id_ed25519.pub').write_text(STATION_KEY + '\n')
        self.known = ssh_dir / 'known_hosts'
        self.known.write_text('%s %s\n' % (ARM_HOST, OLD_KEY))

    def run(self, argv, stdin=None, env=None, timeout=60):
        self.calls.append((list(argv), stdin, env))
        done = lambda code=0, out='', err='': subprocess.CompletedProcess(  # noqa: E731
            argv, code, out, err)
        if argv[0] == 'ps':
            return done(0, ''.join('%d %s\n' % (100 + i, n) for i, n in enumerate(self.running)))
        if argv[:2] == ['ip', '-o']:
            return done(0, '2: enx00e06c0a2cbd    inet 192.168.0.220/24 brd x scope global\n'
                           '2: enx00e06c0a2cbd    inet 192.168.50.220/24 brd x scope global\n'
                           '3: eno1    inet 192.168.0.221/24 brd x scope global\n')
        if argv[:2] == ['ssh', '-G']:
            return done(0, 'user er\nidentityfile %s/.ssh/id_ed25519\n'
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
        arm = self.arm
        host = argv[-2].split('@')[1]
        remote = argv[-1]
        opts = dict(argv[i + 1].split('=', 1) for i, a in enumerate(argv[:-2]) if a == '-o')
        if arm.down or host != arm.ip:
            return done(255, '', 'ssh: connect to host %s port 22: No route to host' % host)
        known = opts.get('UserKnownHostsFile')
        if known is None:
            entries = self.known.read_text().splitlines()
            if not any(line == '%s %s' % (host, arm.host_keys[0]) for line in entries):
                return done(255, '', 'Host key verification failed.')
        elif opts.get('StrictHostKeyChecking') == 'yes':
            entries = Path(known).read_text().splitlines()
            if not any(line.split(' ', 1)[1] in arm.host_keys for line in entries):
                return done(255, '', 'Host key verification failed.')
        if opts.get('BatchMode') == 'no':
            if env.get('NEW_ARM_SSH_PASSWORD') != PASSWORD:
                return done(255, '', 'er@%s: Permission denied (publickey,password).' % host)
        elif STATION_KEY not in arm.keys:
            return done(255, '', 'er@%s: Permission denied (publickey,password).' % host)
        return self.remote(remote, stdin, done)

    def remote(self, remote, stdin, done):
        arm = self.arm
        nas = self.nas
        if remote == 'true':
            return done()
        if remote.startswith('KEY='):
            key = shlex.split(remote)[0][4:]
            if key in arm.keys:
                return done(0, 'KEY_PRESENT\n')
            arm.keys.add(key)
            return done(0, 'KEY_ADDED\n')
        if remote == 'bash -s':
            assert stdin.startswith(nas.FACTS.replace('@RELAY_PORT@', '9000')[:40])
            return done(0, arm.facts())
        if remote.startswith('sudo '):
            words = shlex.split(remote)
            if words[1] == '-S':
                assert stdin == PASSWORD + '\n'
            elif not arm.sudo_all:
                return done(1, '', 'sudo: a password is required')
            assert words[-3:-1] == ['sh', '-c'], words
            inner = words[-1]
            if inner.startswith('setsid nohup sh -c '):
                inner = shlex.split(inner)[4]
            code, err = arm.root(inner)
            return done(code, '', err)
        if remote == nas.PORT_READY:
            state = arm.port_states.pop(0) if len(arm.port_states) > 1 else arm.port_states[0]
            return done(0, state + '\n')
        if remote == "cut -d' ' -f1 /proc/uptime":
            return done(0, '%.2f 1.0\n' % arm.uptime)
        if remote == '/usr/bin/python3 -B -':
            assert stdin == nas.MOTOR_CHECK
            out = ['is_power_on=1', "get_system_version=7.3", 'get_atom_version=-1',
                   'get_error_information=0'] + ['get_angles=' + arm.angles] * 3
            out.append('get_servo_voltages=[12.2, 12.3, 12.2, 7.3, 7.0, 7.6]')
            return done(0, '\n'.join(out) + '\n')
        raise AssertionError('unexpected remote command %r' % remote)


def make_setup(nas, tmp_path, monkeypatch, arm, *, answers, candidates=(), running=(),
               **flags):
    """Return (Setup, FakeStation) for one run, with ros.env and flashlight.toml written."""
    monkeypatch.delenv('MYCOBOT_HOST', raising=False)
    monkeypatch.delenv('MYCOBOT_PORT', raising=False)
    home = tmp_path / 'home'
    config = home / '.config' / 'arm_station'
    config.mkdir(parents=True)
    (config / 'ros.env').write_text('ROS_DOMAIN_ID=16\nMYCOBOT_HOST=%s\n' % ARM_HOST)
    (config / 'flashlight.toml').write_text(
        'board = "jetson"\ndevice = "/dev/serial/by-id/%s"\n' % ESP32)
    station = FakeStation(nas, home, arm, running)
    work = tmp_path / 'work'
    work.mkdir()
    args = argparse.Namespace(check=False, address=None, no_restart=False, yes=False)
    vars(args).update(flags)
    ui = nas.Ui(tmp_path / 'run.log', color=False, answers=list(answers))
    scanned = []

    def scanner(shell, networks, skip):
        scanned.append(([str(n) for n in networks], set(skip)))
        return list(candidates)

    def tcp(host):
        if arm.down:
            # A restarting arm is seen gone once, then it is back.
            arm.down = False
            return None
        return b'SSH-2.0-OpenSSH_8.2p1' if host == arm.ip else None

    setup = nas.Setup(ui, station, args, home, work, scanner=scanner, clock=FakeClock(),
                      tcp=tcp)
    setup.scanned = scanned
    return setup, station


def candidate(nas, ip=NEW_IP, mac='3c:6d:66:00:00:01'):
    return nas.Candidate(ip, mac, 'SSH-2.0-OpenSSH_8.2p1 Ubuntu-4ubuntu0.13', True)


def remote_commands(station):
    return [argv[-1] for argv, _, _ in station.calls if argv[0] == 'ssh' and argv[1] != '-G']


# --- whole runs -------------------------------------------------------------

def test_a_factory_arm_is_found_set_up_moved_and_checked(nas, tmp_path, monkeypatch):
    arm = FakeArm(nas)
    arm.sudo_shutdown = True
    setup, station = make_setup(nas, tmp_path, monkeypatch, arm,
                                answers=['y', PASSWORD, 'y'], candidates=[candidate(nas)])
    assert setup.run() == 0, setup.ui.failures
    # The key, the group, and the address, as the old arm had them.
    assert STATION_KEY in arm.keys
    assert 'dialout' in arm.groups
    assert arm.ip == ARM_HOST
    nm = [c for c in arm.root_commands if 'nmcli connection add' in c]
    assert len(nm) == 1, arm.root_commands
    assert 'ifname eth0 con-name laptop-direct' in nm[0]
    assert 'ipv4.method manual ipv4.addresses 192.168.50.2/24' in nm[0]
    assert nm[0].endswith('&& nmcli connection up laptop-direct')
    # The station forgot the old arm's key and trusts the new one's.
    known = station.known.read_text()
    assert OLD_KEY not in known
    for key in NEW_KEYS:
        assert '%s %s\n' % (ARM_HOST, key) in known
    # Restarted once, and came back by itself.
    assert arm.reboots == 1
    # The search covered the router's network and the arm's, on the adapter.
    assert setup.scanned[0][0] == ['192.168.0.0/24', '192.168.50.0/24']
    assert ARM_HOST in setup.scanned[0][1] and '192.168.50.220' in setup.scanned[0][1]
    log = (tmp_path / 'run.log').read_text()
    assert PASSWORD not in log
    assert 'READY: the station can use the arm at 192.168.50.2' in log


def test_the_address_change_runs_detached_after_ssh_has_gone(nas, tmp_path, monkeypatch):
    arm = FakeArm(nas)
    setup, station = make_setup(nas, tmp_path, monkeypatch, arm,
                                answers=['y', PASSWORD, 'n'], candidates=[candidate(nas)])
    assert setup.run() == 0, setup.ui.failures
    sent = [r for r in remote_commands(station) if 'nmcli' in r]
    assert len(sent) == 1, sent
    detached = shlex.split(sent[0])[-1]
    assert detached.startswith('setsid nohup sh -c ')
    assert shlex.split(detached)[4].startswith('sleep 2; nmcli connection add')


def test_check_changes_nothing_on_an_arm_that_is_set_up(nas, tmp_path, monkeypatch):
    arm = FakeArm(nas, ip=ARM_HOST, ready=True)
    setup, station = make_setup(nas, tmp_path, monkeypatch, arm, answers=[], check=True)
    station.known.write_text('%s %s\n' % (ARM_HOST, NEW_KEYS[0]))
    before = station.known.read_text()
    assert setup.run() == 0, setup.ui.failures
    assert arm.root_commands == []
    assert not any(r.startswith(('sudo', 'KEY=')) for r in remote_commands(station))
    assert not any(argv[0] == 'ssh-keygen' for argv, _, _ in station.calls)
    assert station.known.read_text() == before
    assert setup.scanned == []


def test_check_reports_what_is_missing_without_fixing_it(nas, tmp_path, monkeypatch):
    arm = FakeArm(nas, ip=ARM_HOST, ready=True)
    arm.groups.remove('dialout')
    arm.profiles = []
    setup, station = make_setup(nas, tmp_path, monkeypatch, arm, answers=[], check=True)
    station.known.write_text('%s %s\n' % (ARM_HOST, NEW_KEYS[0]))
    assert setup.run() == 1
    assert arm.root_commands == []
    text = ' '.join(setup.ui.failures)
    assert 'dialout' in text and 'no saved profile for 192.168.50.2' in text


def test_a_rerun_on_a_set_up_arm_skips_what_is_done(nas, tmp_path, monkeypatch):
    arm = FakeArm(nas, ip=ARM_HOST, ready=True)
    setup, station = make_setup(nas, tmp_path, monkeypatch, arm, answers=['n'])
    station.known.write_text('%s %s\n' % (ARM_HOST, NEW_KEYS[0]))
    assert setup.run() == 0, setup.ui.failures
    assert arm.root_commands == []
    assert setup.ui.changes == []


def test_the_old_arm_still_connected_stops_the_run(nas, tmp_path, monkeypatch):
    arm = FakeArm(nas, ip=ARM_HOST, ready=True)
    setup, station = make_setup(nas, tmp_path, monkeypatch, arm, answers=[],
                                candidates=[candidate(nas)])
    assert setup.run() == 2
    assert arm.root_commands == []
    assert 'The old arm is still connected' in setup.ui.failures[0]


def test_an_open_station_stops_the_run_before_any_ssh(nas, tmp_path, monkeypatch):
    arm = FakeArm(nas)
    setup, station = make_setup(nas, tmp_path, monkeypatch, arm, answers=[],
                                candidates=[candidate(nas)], running=['arm_power'])
    assert setup.run() == 2
    assert not any(argv[0] == 'ssh' for argv, _, _ in station.calls)
    assert 'SHUT DOWN' in setup.ui.failures[0]


def test_three_wrong_passwords_stop_the_run(nas, tmp_path, monkeypatch):
    arm = FakeArm(nas)
    setup, station = make_setup(nas, tmp_path, monkeypatch, arm,
                                answers=['y', 'x', 'y', 'z'], candidates=[candidate(nas)])
    assert setup.run() == 2
    assert arm.keys == set()
    assert arm.root_commands == []


def test_sudo_with_a_password_when_the_image_asks_for_one(nas, tmp_path, monkeypatch):
    arm = FakeArm(nas)
    arm.sudo_all = False
    arm.sudo_shutdown = False
    setup, station = make_setup(nas, tmp_path, monkeypatch, arm,
                                answers=['y', PASSWORD, 'n'], candidates=[candidate(nas)])
    assert setup.run() == 0, setup.ui.failures
    sudo = [r for r in remote_commands(station) if r.startswith('sudo ')]
    assert sudo and all(r.startswith("sudo -S -p '' sh -c ") for r in sudo)
    assert any('visudo -cf' in c for c in arm.root_commands)


def test_a_missing_relay_file_is_a_failure(nas, tmp_path, monkeypatch):
    arm = FakeArm(nas, ip=ARM_HOST, ready=True)
    arm.relay = 'MISSING'
    setup, station = make_setup(nas, tmp_path, monkeypatch, arm, answers=[], check=True)
    station.known.write_text('%s %s\n' % (ARM_HOST, NEW_KEYS[0]))
    assert setup.run() == 1
    assert any('Server_280.py' in f for f in setup.ui.failures)


def test_a_restart_that_did_not_happen_is_a_failure(nas, tmp_path, monkeypatch):
    arm = FakeArm(nas, ip=ARM_HOST, ready=True)
    arm.root = lambda inner: (arm.root_commands.append(inner) or (0, ''))
    setup, station = make_setup(nas, tmp_path, monkeypatch, arm, answers=['y'])
    station.known.write_text('%s %s\n' % (ARM_HOST, NEW_KEYS[0]))
    assert setup.run() == 1
    assert any('did not restart' in f for f in setup.ui.failures)


def test_a_camera_in_the_wrong_socket_is_named(nas, tmp_path, monkeypatch):
    arm = FakeArm(nas, ip=ARM_HOST, ready=True)
    setup, station = make_setup(nas, tmp_path, monkeypatch, arm, answers=[], check=True)
    station.known.write_text('%s %s\n' % (ARM_HOST, NEW_KEYS[0]))
    original = arm.camera_paths
    arm.camera_paths = lambda: [(p.replace(':2.3.3:', ':2.3.4.1:'), prod)
                                for p, prod in original()]
    assert setup.run() == 1
    missing = [f for f in setup.ui.failures if 'NOT FOUND' in f]
    assert len(missing) == 1, setup.ui.failures
    assert 'HD USB Camera' in missing[0] and 'USB port 2.3.4.1' in missing[0]


# --- the pieces -------------------------------------------------------------

def test_ros_env_is_read_with_the_environment_winning(nas, tmp_path):
    path = tmp_path / 'ros.env'
    path.write_text('# a comment\nMYCOBOT_HOST=192.168.50.2\n1BAD=x\nMYCOBOT_PORT=9000\n')
    got = nas.read_ros_env(path, {'MYCOBOT_PORT': '9100'})
    assert got == {'MYCOBOT_HOST': '192.168.50.2', 'MYCOBOT_PORT': '9100'}
    assert nas.read_ros_env(tmp_path / 'none', {}) == {}


def test_the_arms_side_is_the_device_with_its_network(nas):
    interfaces = [('eno1', ipaddress.IPv4Interface('192.168.0.221/24')),
                  ('enx', ipaddress.IPv4Interface('192.168.0.220/24')),
                  ('enx', ipaddress.IPv4Interface('192.168.50.220/24')),
                  ('enx', ipaddress.IPv4Interface('10.0.0.5/16'))]
    dev, own, nets = nas.arm_side(interfaces, ARM_HOST)
    assert dev == 'enx' and str(own) == '192.168.50.220'
    assert [str(n) for n in nets] == ['192.168.0.0/24', '192.168.50.0/24']
    assert nas.arm_side(interfaces[:1], ARM_HOST) == (None, None, [])


def test_what_looks_like_an_arm(nas):
    assert nas.looks_like_arm('3C:6D:66:a9:cf:5d', '', False) == 'an NVIDIA computer'
    assert nas.looks_like_arm('aa:bb:cc:00:00:00', 'SSH-2.0-OpenSSH_8.2p1 Ubuntu', True)
    # The camera Pi: a Raspberry Pi's MAC, ssh, no remote desktop.
    assert nas.looks_like_arm('d8:3a:dd:40:01:08', 'SSH-2.0-OpenSSH_9.6p1 Ubuntu', False) == ''


def test_the_address_plan(nas):
    target = ARM_HOST + '/24'
    have = [{'name': 'laptop-direct', 'method': 'manual', 'addresses': [target]}]
    assert nas.address_plan(have, target) == ('present', 'laptop-direct')
    other = [{'name': 'laptop-direct', 'method': 'manual', 'addresses': ['10.0.0.2/24']}]
    assert nas.address_plan(other, target) == ('modify', 'laptop-direct')
    dhcp = [{'name': 'Wired connection 1', 'method': 'auto', 'addresses': []}]
    assert nas.address_plan(dhcp, target) == ('add', 'laptop-direct')
    with pytest.raises(ValueError):
        nas.nm_command(('present', 'x'), 'eth0', target)
    modify = nas.nm_command(('modify', 'laptop-direct'), 'eth0', target)
    assert modify.startswith('nmcli connection modify laptop-direct connection.interface-name '
                             'eth0 ipv4.method manual ipv4.addresses 192.168.50.2/24')


def test_the_root_commands_are_valid_shell(nas):
    for command in (nas.sudoers_command(),
                    nas.detached(nas.nm_command(('add', 'laptop-direct'), 'eth0', 'a/24')),
                    nas.as_root(nas.sudoers_command(), True)):
        assert subprocess.run(['sh', '-n', '-c', command]).returncode == 0, command
    assert nas.SUDOERS_LINE.endswith('\n')


def test_the_sudoers_line_passes_visudo(nas, tmp_path):
    visudo = '/usr/sbin/visudo'
    if not Path(visudo).exists():
        pytest.skip('no visudo here')
    path = tmp_path / 'line'
    path.write_text(nas.SUDOERS_LINE)
    done = subprocess.run([visudo, '-cf', str(path)], capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr


def test_the_arm_scripts_are_valid_for_the_arm(nas):
    for name in ('FACTS', 'INSTALL_KEY'):
        done = subprocess.run(['bash', '-n'], input=getattr(nas, name), text=True,
                              capture_output=True)
        assert done.returncode == 0, (name, done.stderr)
    # The arm runs Python 3.8 (docs/mycobot-hardware.md s3).
    ast.parse(nas.MOTOR_CHECK, feature_version=(3, 8))
    relay = nas.FACTS.split("<<'PY'")[1].split('\nPY\n')[0].split('\n', 1)[1]
    ast.parse(relay, feature_version=(3, 8))


def test_the_motor_check_only_reads(nas):
    """Every pymycobot call it can make is a getter, and it touches mc only by name."""
    tree = ast.parse(nas.MOTOR_CHECK)
    names = {node.value for node in ast.walk(tree)
             if isinstance(node, ast.Constant) and isinstance(node.value, str)
             and node.value.isidentifier()}
    assert names - {'absent'} <= set(nas.MOTOR_CALLS), names
    assert all(c.startswith(('get_', 'is_')) for c in nas.MOTOR_CALLS)
    assert not names & set(MOTION_CALLS)
    direct = [node.attr for node in ast.walk(tree)
              if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
              and node.value.id == 'mc']
    assert direct == [], direct


def test_the_station_cameras_on_the_arm_are_read_from_cameras_yaml(nas):
    cameras = nas.jetson_cameras(nas.CAMERAS_YAML)
    assert cameras, 'no camera with host: jetson in cameras.yaml'
    for cid, label, port in cameras:
        assert port.startswith('platform-') and port.endswith('video-index0'), port
        assert nas.strip_port(port) != '?'


def test_facts_keys_with_digits_are_kept(nas):
    """v4lpath and v4lid have a digit in them; dropping them lost every camera."""
    got = nas.parse_kv('v4lpath=a /dev/video0\nv4lid=b /dev/video0\nNOT=x\n')
    assert got == {'v4lpath': ['a /dev/video0'], 'v4lid': ['b /dev/video0']}


def test_usb_report(nas):
    cameras = [('wrist', 'Wrist', 'platform-x-usb-0:2.3.2:1.0-video-index0')]
    facts = nas.parse_kv(
        'v4lpath=platform-x-usb-0:2.3.2:1.0-video-index0 /dev/video0\n'
        'serial=%s\nserial=%s\n' % (ESP32, LIDAR))
    report = nas.usb_report(facts, cameras, {'board': 'jetson', 'device': 'auto'})
    assert [s for s, _ in report] == ['ok', 'ok', 'ok']
    bare = nas.usb_report(nas.parse_kv(''), cameras, {})
    assert [s for s, _ in bare] == ['fail', 'info', 'info']


def test_angles_and_versions(nas):
    assert nas.angles_from('[1.0, -2.5, 3, 4, 5, 6]') == [1.0, -2.5, 3.0, 4.0, 5.0, 6.0]
    assert nas.angles_from('-1') is None
    assert nas.angles_from('[]') is None
    facts = nas.parse_kv('os=Ubuntu 20.04.6 LTS\npython=3.8.10\npyserial=3.4\n'
                         'pymycobot=4.0.7\n')
    notes = dict((text.split(':')[0], status) for status, text in
                 nas.version_notes(facts, {'get_system_version': ['7.3']}))
    assert notes['pymycobot (Elephant\'s library)'] == 'warn'
    assert notes['Motor board firmware'] == 'ok'
