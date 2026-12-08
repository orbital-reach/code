"""
scripts/camera_pi_prepare.sh: prepare a new camera computer's card, on the Pi.

A rehearsal, end to end, with no Pi: new_camera_pi_setup.py's make_stick
writes a real stick folder (its git bundle from a small stand-in repo), and
the prepare script runs from it with a scratch HOME. sudo, systemctl, nmcli
and id are stand-ins (one Python program, below) that keep their state in a
JSON file and map /etc into a scratch folder; git, cp, cmp, install and the
rest are real. The internet check reaches a listener on this machine.

What it cannot show: Ubuntu's apt, systemd and NetworkManager on a real Pi
doing what the stand-ins do. Nothing here has run on a Raspberry Pi.
"""

import argparse
import getpass
import importlib.util
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import textwrap

import pytest

WS_ROOT = Path(__file__).resolve().parents[3]
SETUP = WS_ROOT / 'scripts' / 'new_camera_pi_setup.py'

STUB = textwrap.dedent('''\
    #!/usr/bin/env python3
    """sudo, systemctl, nmcli and id, as the prepare script meets them."""
    import json, os, shutil, subprocess, sys
    state_path = os.environ['STUB_STATE']
    root = os.environ['FAKE_ROOT']
    with open(state_path) as f:
        state = json.load(f)
    def save():
        with open(state_path, 'w') as f:
            json.dump(state, f)
    def mapped(a):
        return root + a if a.startswith('/etc/') else a
    name = os.path.basename(sys.argv[0])
    args = sys.argv[1:]
    if name != 'id':
        with open(os.environ['STUB_LOG'], 'a') as f:
            f.write(' '.join([name] + args) + '\\n')
    def systemctl(args):
        if args[:1] == ['get-default']:
            print(state.get('target', 'graphical.target')); return 0
        if args[:1] == ['set-default']:
            state['target'] = args[1]; save(); return 0
        if args[:1] == ['is-enabled']:
            unit = args[-1].replace('.service', '')
            on = unit in state.get('enabled', [])
            if '--quiet' not in args:
                print('enabled' if on else 'disabled')
            return 0 if on else 1
        if args[:1] == ['enable']:
            units = [a.replace('.service', '') for a in args[1:] if not a.startswith('-')]
            state['enabled'] = sorted(set(state.get('enabled', [])) | set(units)); save()
            return 0
        return 0
    def nmcli(args):
        if args == ['-t', '-f', 'DEVICE,TYPE', 'device', 'status']:
            print('eth0:ethernet'); print('wlan0:wifi'); return 0
        if args[:2] == ['-g', 'ipv4.addresses']:
            if args[-1] in state.get('profiles', {}):
                print(state['profiles'][args[-1]]); return 0
            return 10
        if args[:2] == ['connection', 'add']:
            name = args[args.index('con-name') + 1]
            state['profiles'] = dict(state.get('profiles', {}),
                                     **{name: args[args.index('ipv4.addresses') + 1]})
            state['profile_args'] = args; save(); return 0
        if args[:2] == ['connection', 'modify']:
            state['profiles'][args[2]] = args[args.index('ipv4.addresses') + 1]; save()
            return 0
        return 0
    if name == 'id':
        if args == ['-nG']:
            out = subprocess.run(['/usr/bin/id', '-nG'], capture_output=True, text=True).stdout
            print(out.strip() + (' video' if state.get('video') else '')); sys.exit(0)
        os.execv('/usr/bin/id', ['id'] + args)
    if name == 'systemctl':
        sys.exit(systemctl(args))
    if name == 'nmcli':
        sys.exit(nmcli(args))
    # sudo
    if args[:1] in (['-v'], ['-n']):
        sys.exit(0)
    cmd, rest = args[0], args[1:]
    if cmd == 'env':
        while rest and '=' in rest[0]:
            rest = rest[1:]
        state.setdefault('apt', []).append(rest[-1] if rest else ''); save()
        if 'openssh-server' in rest:
            open(os.environ['ARM_PREPARE_SSHD'], 'w').close()
            os.chmod(os.environ['ARM_PREPARE_SSHD'], 0o755)
        sys.exit(0)
    if cmd in ('dpkg', 'shutdown', 'visudo'):
        sys.exit(0)
    if cmd == 'usermod':
        state['video'] = True; save(); sys.exit(0)
    if cmd == 'cmp':
        sys.exit(subprocess.run(['cmp'] + [mapped(a) for a in rest]).returncode)
    if cmd == 'install':
        src, dest = rest[-2], mapped(rest[-1])
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        shutil.copyfile(src, dest); sys.exit(0)
    if cmd == 'systemctl':
        sys.exit(systemctl(rest))
    if cmd == 'nmcli':
        sys.exit(nmcli(rest))
    sys.exit('sudo stub: unexpected ' + ' '.join(args))
''')

RUN_CAMERAS = textwrap.dedent("""\
    #!/bin/bash
    [ "$1" = --print-service ] || exit 2
    printf '[Unit]\\nDescription=stand-in\\n[Service]\\nUser=%s\\nExecStart=%s\\n' \\
        "$(/usr/bin/id -un)" "$0"
""")

BOOTSTRAP = textwrap.dedent("""\
    #!/bin/bash
    echo "bootstrap ran" >> "$STUB_LOG"
    mkdir -p "$HOME/arm_ws/install" && touch "$HOME/arm_ws/install/setup.bash"
""")


@pytest.fixture(scope='module')
def cps():
    spec = importlib.util.spec_from_file_location('new_camera_pi_setup_prep', SETUP)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def listener():
    """Yield a TCP port that accepts, standing in for the internet."""
    sock = socket.socket()
    sock.bind(('127.0.0.1', 0))
    sock.listen(8)
    yield sock.getsockname()[1]
    sock.close()


def stand_in_repo(path):
    """Make a small git repo with the two scripts the prepare script runs from it."""
    (path / 'scripts').mkdir(parents=True)
    for name, text in (('run_cameras.sh', RUN_CAMERAS), ('bootstrap.sh', BOOTSTRAP)):
        f = path / 'scripts' / name
        f.write_text(text)
        f.chmod(0o755)
    env = dict(os.environ, GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@t',
               GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t@t')
    for argv in (['git', 'init', '-q', '-b', 'main'], ['git', 'add', '.'],
                 ['git', 'commit', '-q', '-m', 'stand-in'],
                 ['git', 'remote', 'add', 'origin', 'git@example.invalid:arm.git']):
        subprocess.run(argv, cwd=path, env=env, check=True)
    return subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=path, capture_output=True,
                          text=True, check=True).stdout.strip()


class Rig:
    """A stick made by make_stick, a scratch Pi home, and the stand-ins."""

    def __init__(self, cps, tmp_path, monkeypatch, port):
        self.tmp = tmp_path
        repo = tmp_path / 'repo'
        self.commit = stand_in_repo(repo)
        monkeypatch.setattr(cps, 'REPO', repo)
        monkeypatch.setattr(cps, 'PI_USER', getpass.getuser())
        monkeypatch.setattr(cps, 'SUDOERS_LINE', '%s ALL=(root) NOPASSWD: '
                            '/usr/sbin/shutdown -h now\n' % getpass.getuser())
        # The shell's own settings win over ros.env, as in station_env.sh:
        # without these the stick took a test run's private domain.
        for name in ('ROS_DOMAIN_ID', 'CAMERA_PI_HOST'):
            monkeypatch.delenv(name, raising=False)
        station = tmp_path / 'station'
        (station / '.config' / 'arm_station').mkdir(parents=True)
        (station / '.config' / 'arm_station' / 'ros.env').write_text('ROS_DOMAIN_ID=16\n')
        (station / '.ssh').mkdir()
        (station / '.ssh' / 'id_ed25519').write_text('private\n')
        (station / '.ssh' / 'id_ed25519.pub').write_text('ssh-ed25519 AAAASTATION st\n')
        self.stick = tmp_path / 'stick'
        self.stick.mkdir()
        ui = cps.common.Ui(None, color=False, answers=[])

        class Shell(cps.common.Shell):
            def run(self, argv, stdin=None, env=None, timeout=60):
                if argv[:2] == ['ssh', '-G']:
                    return subprocess.CompletedProcess(
                        argv, 0, 'identityfile %s/.ssh/id_ed25519\n' % station, '')
                return super().run(argv, stdin=stdin, env=env, timeout=timeout)

        args = argparse.Namespace(stick=str(self.stick))
        assert cps.make_stick(ui, Shell(), args, station) == 0, ui.failures
        self.folder = self.stick / cps.STICK_FOLDER
        self.home = tmp_path / 'pi'
        self.home.mkdir()
        self.root = tmp_path / 'root'
        self.root.mkdir()
        self.bin = tmp_path / 'bin'
        self.bin.mkdir()
        stub = self.bin / 'stub.py'
        stub.write_text(STUB)
        stub.chmod(0o755)
        for name in ('sudo', 'systemctl', 'nmcli', 'id'):
            (self.bin / name).symlink_to(stub)
        self.state = tmp_path / 'state.json'
        self.state.write_text('{}')
        self.log = tmp_path / 'stub.log'
        self.model = tmp_path / 'model'
        self.model.write_bytes(b'Raspberry Pi 4 Model B Rev 1.4\x00')
        self.os_release = tmp_path / 'os-release'
        self.os_release.write_text('PRETTY_NAME="Ubuntu 24.04.3 LTS"\nVERSION_CODENAME=noble\n')
        self.port = port

    def run(self, answer='n\n', **extra):
        env = {'HOME': str(self.home), 'PATH': '%s:/usr/bin:/bin' % self.bin,
               'USER': getpass.getuser(), 'LANG': 'C.UTF-8',
               'STUB_STATE': str(self.state), 'FAKE_ROOT': str(self.root),
               'STUB_LOG': str(self.log),
               'ARM_PREPARE_MODEL_FILE': str(self.model),
               'ARM_PREPARE_OS_RELEASE': str(self.os_release),
               'ARM_PREPARE_NET_HOST': '127.0.0.1', 'ARM_PREPARE_NET_PORT': str(self.port),
               'ARM_PREPARE_NEED_GB': '0', 'ARM_PREPARE_SSHD': str(self.tmp / 'sshd')}
        env.update(extra)
        return subprocess.run(['bash', str(self.folder / 'camera_pi_prepare.sh')],
                              input=answer, capture_output=True, text=True, env=env,
                              timeout=120)

    def calls(self):
        return self.log.read_text().splitlines() if self.log.exists() else []

    def state_now(self):
        return json.loads(self.state.read_text())


@pytest.fixture
def rig(cps, tmp_path, monkeypatch, listener):
    return Rig(cps, tmp_path, monkeypatch, listener)


def test_the_stick_holds_what_the_prepare_script_reads(cps, rig):
    names = sorted(p.name for p in rig.folder.iterdir())
    assert names == ['README.txt', 'arm-camera-power', 'arm_ws.bundle', 'camera_pi_prepare.sh',
                     'fastdds.xml', 'ros.env', 'settings.env', 'station_key.pub']
    settings = (rig.folder / 'settings.env').read_text()
    assert 'STATION_COMMIT=%s\n' % rig.commit in settings
    assert "NM_SETTINGS='ipv4.method manual ipv4.addresses 192.168.0.246/24 " in settings
    assert (rig.folder / 'ros.env').read_text().splitlines()[2:4] == [
        'ROS_DOMAIN_ID=16', 'ARM_DDS_PROFILE=~/.config/arm_station/fastdds.xml']
    assert (rig.folder / 'fastdds.xml').read_text() == cps.dds_profile('192.168.0.246')
    assert (rig.folder / 'camera_pi_prepare.sh').read_text() == \
        (WS_ROOT / 'scripts' / 'camera_pi_prepare.sh').read_text()


def test_a_new_card_is_prepared_end_to_end(rig):
    done = rig.run()
    assert done.returncode == 0, done.stdout + done.stderr
    assert 'DONE: this camera computer is prepared' in done.stdout
    assert '[FAIL]' not in done.stdout
    ws = rig.home / 'arm_ws'
    head = subprocess.run(['git', '-C', str(ws), 'rev-parse', 'HEAD'], capture_output=True,
                          text=True).stdout.strip()
    assert head == rig.commit
    assert subprocess.run(['git', '-C', str(ws), 'remote', 'get-url', 'origin'],
                          capture_output=True, text=True).stdout.strip() \
        == 'git@example.invalid:arm.git'
    calls = rig.calls()
    assert 'bootstrap ran' in calls
    # The updates come before the bootstrap, with unattended-upgrade stopped first.
    stop = calls.index('sudo systemctl stop unattended-upgrades.service apt-daily.service '
                       'apt-daily-upgrade.service')
    upgrade = next(i for i, c in enumerate(calls) if c.endswith('full-upgrade'))
    assert stop < upgrade < calls.index('bootstrap ran')
    state = rig.state_now()
    assert state['apt'][:2] == ['update', 'full-upgrade']
    assert state['video'] is True
    assert state['target'] == 'multi-user.target'
    assert 'arm-cameras' in state['enabled'] and 'ssh' in state['enabled']
    assert state['profiles'] == {'arm-lan': '192.168.0.246/24'}
    assert state['profile_args'][:6] == ['connection', 'add', 'type', 'ethernet', 'ifname',
                                         'eth0']
    # Never brought up here: the cable may be this place's internet.
    assert not any(c.startswith('sudo nmcli connection up') for c in calls)
    assert (rig.root / 'etc' / 'sudoers.d' / 'arm-camera-power').read_text() == \
        (rig.folder / 'arm-camera-power').read_text()
    unit = (rig.root / 'etc' / 'systemd' / 'system' / 'arm-cameras.service').read_text()
    assert 'ExecStart=%s/arm_ws/scripts/run_cameras.sh' % rig.home in unit
    config = rig.home / '.config' / 'arm_station'
    for name in ('ros.env', 'fastdds.xml'):
        assert (config / name).read_text() == (rig.folder / name).read_text()
    assert (rig.home / '.ssh' / 'authorized_keys').read_text() == 'ssh-ed25519 AAAASTATION st\n'
    assert '. ~/arm_ws/scripts/station_env.sh' in (rig.home / '.bashrc').read_text()
    # Not switched off: the answer was n.
    assert not any(c.startswith('sudo shutdown') for c in calls)
    # The record is on the stick.
    logs = list((rig.folder / 'logs').iterdir())
    assert len(logs) == 1 and 'DONE' in logs[0].read_text()


def test_a_second_run_changes_nothing(rig):
    first = rig.run()
    assert first.returncode == 0, first.stdout
    rig.log.unlink()
    again = rig.run()
    assert again.returncode == 0, again.stdout
    assert '(done now)' not in again.stdout
    assert (rig.home / '.bashrc').read_text().count('# Robot arm exhibit: ROS in every') == 1
    assert (rig.home / '.ssh' / 'authorized_keys').read_text().count('AAAASTATION') == 1
    calls = rig.calls()
    assert not any(c.startswith(('sudo install', 'sudo nmcli', 'sudo usermod'))
                   for c in calls), calls


def test_yes_switches_it_off(rig):
    done = rig.run('\n')
    assert done.returncode == 0, done.stdout
    assert 'sudo shutdown -h now' in rig.calls()


@pytest.mark.parametrize('what, change, said', [
    ('a Raspberry Pi 5', lambda r: r.model.write_bytes(b'Raspberry Pi 5 Model B Rev 1.0\x00'),
     'The station needs a Raspberry Pi 4 Model B'),
    ('Ubuntu 22.04', lambda r: r.os_release.write_text(
        'PRETTY_NAME="Ubuntu 22.04.5 LTS"\nVERSION_CODENAME=jammy\n'),
     'The station needs Ubuntu 24.04'),
    ('another user', lambda r: (r.folder / 'settings.env').write_text(
        (r.folder / 'settings.env').read_text().replace(
            'PI_USER=%s' % getpass.getuser(), 'PI_USER=orbitalreach')),
     'The station logs in as "orbitalreach"'),
    ('no bundle', lambda r: (r.folder / 'arm_ws.bundle').unlink(),
     "The stick's folder is not complete"),
])
def test_a_card_it_cannot_use_stops_before_changing_anything(rig, what, change, said):
    change(rig)
    done = rig.run()
    assert done.returncode == 1, (what, done.stdout)
    assert said in done.stdout, (what, done.stdout)
    assert 'NOT DONE' in done.stdout
    assert rig.calls() == []
    assert not (rig.home / 'arm_ws').exists()


def test_no_internet_stops_before_changing_anything(rig, listener):
    done = rig.run(ARM_PREPARE_NET_PORT='1')
    assert done.returncode == 1
    assert 'It does not reach the internet' in done.stdout
    assert 'use the Wi-Fi' not in done.stdout
    assert [c for c in rig.calls() if not c.startswith('nmcli -g ')] == []


def test_no_internet_after_a_run_says_the_cable_is_the_exhibits(rig):
    """Once a run has added the address profile, a restart gives the cable to it."""
    assert rig.run().returncode == 0
    done = rig.run(ARM_PREPARE_NET_PORT='1')
    assert done.returncode == 1
    assert 'from its next start the cable has none here either, so use the Wi-Fi' in done.stdout


def test_a_failed_bootstrap_stops_it(rig):
    (rig.tmp / 'failing_bootstrap.sh').write_text('#!/bin/bash\nexit 3\n')
    (rig.tmp / 'failing_bootstrap.sh').chmod(0o755)
    done = rig.run(ARM_PREPARE_BOOTSTRAP=str(rig.tmp / 'failing_bootstrap.sh'))
    assert done.returncode == 1
    assert 'Installing ROS 2 or building the code failed' in done.stdout
    assert 'arm-cameras' not in rig.state_now().get('enabled', [])


def test_it_refuses_to_run_as_root(rig):
    text = (rig.folder / 'camera_pi_prepare.sh').read_text()
    assert '[ "$(id -u)" != 0 ] || stop' in text


def test_the_prepare_script_parses():
    done = subprocess.run(['bash', '-n', str(WS_ROOT / 'scripts' / 'camera_pi_prepare.sh')],
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert os.access(WS_ROOT / 'scripts' / 'camera_pi_prepare.sh', os.X_OK)
    assert sys.version_info >= (3, 8)
