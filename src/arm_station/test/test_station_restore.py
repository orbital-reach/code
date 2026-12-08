"""
scripts/station_restore.sh, run from a real kit with stand-ins (D-087).

The kit is made by new_station_setup.make_kit from a stand-in repo and a
scratch station home, unlocked with gpg as the manual's paste does, and the
restore script run from it with a scratch HOME. sudo, systemctl, apt and snap
are one stub that keeps a log; git, rsync and tar are real; a local listener
stands in for the internet, and stub scripts for the build, the voices and
the manual's offline copy.
"""

import argparse
import getpass
import importlib.util
import os
from pathlib import Path
import socket
import subprocess
import tarfile
import textwrap

import pytest

WS_ROOT = Path(__file__).resolve().parents[3]
SETUP = WS_ROOT / 'scripts' / 'new_station_setup.py'
RESTORE = WS_ROOT / 'scripts' / 'station_restore.sh'
PASSPHRASE = 'correct horse battery staple'

STUB = textwrap.dedent("""\
    #!/usr/bin/env python3
    \"\"\"sudo, systemctl, snap and id, as the restore script meets them.\"\"\"
    import os, subprocess, sys
    name = os.path.basename(sys.argv[0])
    args = sys.argv[1:]
    group = os.environ['STUB_LOG'] + '.dialout'
    if name == 'id':
        # The real id, but a user that usermod put in dialout is in it.
        if args[:1] == ['-nG'] and os.path.exists(group):
            out = subprocess.run(['/usr/bin/id'] + args, capture_output=True, text=True).stdout
            print(out.strip() + ' dialout')
            sys.exit(0)
        os.execv('/usr/bin/id', ['id'] + args)
    with open(os.environ['STUB_LOG'], 'a') as f:
        f.write(' '.join([name] + args) + '\\n')
    if name == 'systemctl':
        sys.exit(0)
    if args[:1] in (['-v'], ['-n']) or args[:1] in (['systemctl'], ['dpkg']):
        sys.exit(0)
    if args[:2] == ['usermod', '-aG']:
        open(group, 'w').close()
        sys.exit(0)
    if args[:1] == ['env']:
        sys.exit(0)
    if args[:3] == ['snap', 'install', 'chip-tool']:
        path = os.environ['ARM_RESTORE_CHIP_TOOL']
        open(path, 'w').close()
        os.chmod(path, 0o755)
        sys.exit(0)
    sys.exit('stub: unexpected ' + ' '.join([name] + args))
""")


@pytest.fixture(scope='module')
def nss():
    spec = importlib.util.spec_from_file_location('new_station_setup_r', SETUP)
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


def git_repo(path, files):
    """Make a git repo at path holding `files`; return its commit."""
    for rel, (text, mode) in files.items():
        (path / rel).parent.mkdir(parents=True, exist_ok=True)
        (path / rel).write_text(text)
        (path / rel).chmod(mode)
    env = dict(os.environ, GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@t',
               GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t@t')
    for argv in (['git', 'init', '-q', '-b', 'main'], ['git', 'add', '-A'],
                 ['git', 'commit', '-q', '-m', 'stand-in']):
        subprocess.run(argv, cwd=path, env=env, check=True)
    return subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=path, capture_output=True,
                          text=True, check=True).stdout.strip()


HOME_FILES = {
    '.config/arm_station/ros.env': 'ROS_DOMAIN_ID=16\n',
    '.config/arm_station/pin': '1234\n',
    '.local/share/arm_station/missions/m1/mission.json': '{}',
    'snap/chip-tool/common/chip_tool_config.ini': 'fabric',
    '.ssh/id_ed25519': 'PRIVATE',
    '.ssh/id_ed25519.pub': 'ssh-ed25519 AAAA station',
    '.ssh/known_hosts': '192.168.0.246 ssh-ed25519 AAAA\n',
}


class Rig:
    """A kit made and unlocked into downloads/, a new HOME, and the stand-ins."""

    def __init__(self, nss, tmp_path, monkeypatch, port):
        self.tmp = tmp_path
        user = getpass.getuser()
        self.commit = git_repo(tmp_path / 'repo', {'README': ('stand-in\n', 0o644)})
        subprocess.run(['git', '-C', str(tmp_path / 'repo'), 'remote', 'add', 'origin',
                        'git@example.invalid:arm.git'], check=True)
        monkeypatch.setattr(nss, 'REPO', tmp_path / 'repo')
        monkeypatch.setenv('USER', user)
        old = tmp_path / 'old_home'
        for rel, text in HOME_FILES.items():
            (old / rel).parent.mkdir(parents=True, exist_ok=True)
            (old / rel).write_text(text)
        (old / '.ssh').chmod(0o700)
        (old / '.ssh' / 'id_ed25519').chmod(0o600)
        stick = tmp_path / 'stick'
        stick.mkdir()
        work = tmp_path / 'work'
        work.mkdir()

        class Shell(nss.common.Shell):
            def run(self, argv, stdin=None, env=None, timeout=60):
                if argv[:2] == ['ps', '-C']:
                    return subprocess.CompletedProcess(argv, 0, '', '')
                if argv[0] in ('nmcli', 'cat'):
                    return subprocess.CompletedProcess(argv, 1, '', '')
                return super().run(argv, stdin=stdin, env=env, timeout=timeout)

        ui = nss.common.Ui(None, color=False, answers=[PASSPHRASE, PASSPHRASE])
        args = argparse.Namespace(kit=str(stick), check=False, gpg_ok=False)
        assert nss.make_kit(ui, Shell(), args, old, work) == 0, ui.failures
        kit = next(stick.glob('station-kit-*.gpg'))
        gnupg = tmp_path / 'gnupg'
        gnupg.mkdir(mode=0o700)
        env = dict(os.environ, GNUPGHOME=str(gnupg))
        self.tarball = tmp_path / 'kit.tar.gz'
        subprocess.run(['gpg', '--batch', '--no-symkey-cache', '--pinentry-mode', 'loopback',
                        '--passphrase-fd', '0', '--decrypt', '--output', str(self.tarball),
                        str(kit)], input=PASSPHRASE + '\n', env=env, check=True,
                       capture_output=True, text=True)
        subprocess.run(['gpgconf', '--kill', 'gpg-agent'], env=env, capture_output=True)
        self.downloads = tmp_path / 'downloads'
        self.downloads.mkdir()
        self.unpack()
        self.home = tmp_path / 'home'
        self.home.mkdir()
        self.home.chmod(0o750)          # as Ubuntu 24.04 makes a home folder
        self.bin = tmp_path / 'bin'
        self.bin.mkdir()
        stub = self.bin / 'stub.py'
        stub.write_text(STUB)
        stub.chmod(0o755)
        for name in ('sudo', 'systemctl', 'id'):
            (self.bin / name).symlink_to(stub)
        self.log = tmp_path / 'stub.log'
        self.os_release = tmp_path / 'os-release'
        self.os_release.write_text('PRETTY_NAME="Ubuntu 24.04.3 LTS"\nVERSION_CODENAME=noble\n')
        self.marks = tmp_path / 'marks'
        self.marks.mkdir()
        for name in ('bootstrap', 'voice', 'board'):
            script = tmp_path / ('%s.sh' % name)
            script.write_text('#!/bin/bash\ntouch "%s/%s"\n' % (self.marks, name))
            script.chmod(0o755)
        git_repo(tmp_path / 'manual', {'scripts/install-offline.sh': (
            '#!/bin/bash\ntouch "%s/manual"\n' % self.marks, 0o755)})
        self.port = port

    def unpack(self, name='station-kit'):
        """Unpack the unlocked kit into downloads/, as the paste's tar does."""
        with tarfile.open(self.tarball) as tar:
            tar.extractall(self.downloads, filter='tar')
        if name != 'station-kit':
            os.replace(self.downloads / 'station-kit', self.downloads / name)
        return self.downloads / name

    def run(self, answer='n\n', folder='station-kit', **extra):
        env = {'HOME': str(self.home), 'PATH': '%s:/usr/bin:/bin' % self.bin,
               'USER': getpass.getuser(), 'LANG': 'C.UTF-8', 'STUB_LOG': str(self.log),
               'ARM_RESTORE_ARCH': 'x86_64', 'ARM_RESTORE_OS_RELEASE': str(self.os_release),
               'ARM_RESTORE_NET_HOST': '127.0.0.1', 'ARM_RESTORE_NET_PORT': str(self.port),
               'ARM_RESTORE_NEED_GB': '0',
               'ARM_RESTORE_CHIP_TOOL': str(self.tmp / 'chip-tool'),
               'ARM_RESTORE_MANUAL_URL': str(self.tmp / 'manual'),
               'ARM_RESTORE_BOOTSTRAP': str(self.tmp / 'bootstrap.sh'),
               'ARM_RESTORE_VOICE': str(self.tmp / 'voice.sh'),
               'ARM_RESTORE_BOARD_TOOLS': str(self.tmp / 'board.sh')}
        env.update(extra)
        return subprocess.run(['bash', str(self.downloads / folder / 'station_restore.sh')],
                              input=answer, capture_output=True, text=True, env=env,
                              timeout=120)

    def calls(self):
        return self.log.read_text().splitlines() if self.log.exists() else []


@pytest.fixture
def rig(nss, tmp_path, monkeypatch, listener):
    return Rig(nss, tmp_path, monkeypatch, listener)


def test_a_new_disk_is_restored_end_to_end(rig):
    done = rig.run()
    assert done.returncode == 0, done.stdout
    ws = rig.home / 'arm_ws'
    head = subprocess.run(['git', '-C', str(ws), 'rev-parse', 'HEAD'], capture_output=True,
                          text=True).stdout.strip()
    assert head == rig.commit
    assert subprocess.run(['git', '-C', str(ws), 'remote', 'get-url', 'origin'],
                          capture_output=True, text=True).stdout.strip() == \
        'git@example.invalid:arm.git'
    for rel, text in HOME_FILES.items():
        assert (rig.home / rel).read_text() == text, rel
    assert (rig.home / '.ssh').stat().st_mode & 0o777 == 0o700
    assert rig.home.stat().st_mode & 0o777 == 0o750
    assert (rig.home / '.ssh' / 'id_ed25519').stat().st_mode & 0o777 == 0o600
    calls = rig.calls()
    assert 'sudo snap install chip-tool' in calls
    assert any(c.startswith('sudo env DEBIAN_FRONTEND=noninteractive apt-get')
               and c.endswith('-y full-upgrade') for c in calls)
    assert {p.name for p in rig.marks.iterdir()} == {'bootstrap', 'voice', 'manual', 'board'}
    assert (rig.home / 'arm_manual' / '.git').is_dir()
    assert 'ROS in every terminal (scripts/station_restore.sh)' in \
        (rig.home / '.bashrc').read_text()
    # Done: the unlocked copy, with the keys in the clear, is gone.
    assert not (rig.downloads / 'station-kit').exists()
    assert 'Deleted the unlocked copy of the kit' in done.stdout
    assert 'systemctl poweroff' not in calls
    records = list((rig.home / '.local/share/arm_station/station_restore').glob('*.log'))
    assert len(records) == 1


def test_a_second_run_changes_nothing(rig):
    assert rig.run().returncode == 0
    rig.unpack()
    calls = len(rig.calls())
    done = rig.run()
    assert done.returncode == 0, done.stdout
    assert '(done now)' not in done.stdout
    assert not list(rig.home.rglob('*.before-restore'))
    assert 'sudo snap install chip-tool' not in rig.calls()[calls:]


def test_a_file_the_kit_changes_is_kept_beside_it(rig):
    assert rig.run().returncode == 0
    pin = rig.home / '.config' / 'arm_station' / 'pin'
    pin.write_text('9999\n')
    rig.unpack()
    done = rig.run()
    assert done.returncode == 0, done.stdout
    assert pin.read_text() == '1234\n'
    assert pin.with_name('pin.before-restore').read_text() == '9999\n'
    assert "Put back the station's own files (1 of " in done.stdout


@pytest.mark.parametrize('extra, said', [
    ({'ARM_RESTORE_ARCH': 'aarch64'}, 'not a PC (x86_64)'),
    ({'USER': 'x'}, None),
    ({'ARM_RESTORE_NET_PORT': '1'}, 'It does not reach the internet')])
def test_a_computer_it_cannot_use_stops_before_changing_anything(rig, extra, said):
    if 'USER' in extra:
        settings = rig.downloads / 'station-kit' / 'settings.env'
        settings.write_text(settings.read_text().replace(
            'KIT_USER=%s' % getpass.getuser(), 'KIT_USER=someone_else'))
        extra, said = {}, 'and the kit\'s is "someone_else"'
    done = rig.run(**extra)
    assert done.returncode == 1
    assert said in done.stdout
    assert rig.calls() == []
    assert not (rig.home / 'arm_ws').exists()
    assert (rig.downloads / 'station-kit').is_dir()


def test_an_old_ubuntu_stops_it(rig):
    rig.os_release.write_text('PRETTY_NAME="Ubuntu 22.04.4 LTS"\nVERSION_CODENAME=jammy\n')
    done = rig.run()
    assert done.returncode == 1
    assert 'The station needs Ubuntu 24.04' in done.stdout


def test_a_failed_build_stops_it_and_keeps_the_kit(rig):
    (rig.tmp / 'failing.sh').write_text('#!/bin/bash\nexit 3\n')
    (rig.tmp / 'failing.sh').chmod(0o755)
    done = rig.run(ARM_RESTORE_BOOTSTRAP=str(rig.tmp / 'failing.sh'))
    assert done.returncode == 1
    assert 'Installing ROS 2 or building the code failed' in done.stdout
    assert (rig.downloads / 'station-kit').is_dir()


def test_it_deletes_no_folder_but_one_named_station_kit(rig):
    rig.unpack('kit-copy')
    done = rig.run(folder='kit-copy')
    assert done.returncode == 0, done.stdout
    assert (rig.downloads / 'kit-copy' / 'settings.env').is_file()
    assert 'Deleted' not in done.stdout


def test_yes_switches_it_off(rig):
    done = rig.run(answer='y\n')
    assert done.returncode == 0, done.stdout
    assert 'systemctl poweroff' in rig.calls()


def test_the_restore_script_parses():
    assert subprocess.run(['bash', '-n', str(RESTORE)]).returncode == 0
