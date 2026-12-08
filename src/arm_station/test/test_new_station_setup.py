"""
scripts/new_station_setup.py, against a pretend station computer (D-087).

The kit is made for real: a stand-in git repo bundled, a scratch home packed,
locked with the real gpg and opened again. The exhibit's set-up runs against
a FakeStation that answers NetworkManager, ssh to the control panel's
computer, the icon installers and sudo as the station computer would, and
keeps their state, so a second run can be checked to change nothing.
"""

import argparse
import importlib.util
import os
from pathlib import Path
import re
import subprocess
import tarfile

import pytest

WS_ROOT = Path(__file__).resolve().parents[3]
SCRIPT = WS_ROOT / 'scripts' / 'new_station_setup.py'
PASSPHRASE = 'correct horse battery staple'
PANEL_PASSWORD = 'panel-password'
ENO1_MAC = '54:bf:64:7e:ef:88'
NEW_MAC = 'a4:bb:6d:12:34:56'
ADAPTER = 'enx00e06c0a2cbd'


@pytest.fixture(scope='module')
def nss():
    spec = importlib.util.spec_from_file_location('new_station_setup_t', SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# --- the pretend station --------------------------------------------------------

class FakePlug:
    """A plug that reads `state` (None: no answer)."""

    def __init__(self, state):
        self.state = state

    def is_on(self, tries=1):
        return self.state


def fresh_profiles():
    """Return what a new Ubuntu install has: one DHCP profile, on no port in particular."""
    return {'Wired connection 1': {
        'connection.interface-name': '', 'ipv4.method': 'auto', 'ipv4.addresses': '',
        'ipv4.routes': '', 'ipv4.never-default': 'no', 'ipv4.ignore-auto-dns': 'no',
        'ipv6.method': 'auto', 'connection.autoconnect-priority': '-999',
        '802-3-ethernet.wake-on-lan': 'default'}}


def station_profiles():
    """Return the OptiPlex's two profiles, as control-panel.md has them."""
    return {
        'Wired connection 1': {
            'connection.interface-name': ADAPTER, 'ipv4.method': 'manual',
            'ipv4.addresses': '192.168.0.220/24, 192.168.50.220/24', 'ipv4.routes': '',
            'ipv4.never-default': 'yes', 'ipv4.ignore-auto-dns': 'yes', 'ipv6.method': 'auto',
            'connection.autoconnect-priority': '10', '802-3-ethernet.wake-on-lan': 'default'},
        'panel-direct': {
            'connection.interface-name': 'eno1', 'ipv4.method': 'manual',
            'ipv4.addresses': '192.168.0.221/32', 'ipv4.routes': '192.168.0.73/32',
            'ipv4.never-default': 'yes', 'ipv4.ignore-auto-dns': 'no',
            'ipv6.method': 'link-local', 'connection.autoconnect-priority': '10',
            '802-3-ethernet.wake-on-lan': 'magic'},
    }


class FakeStation:
    """The station computer's commands, with state kept between runs."""

    def __init__(self, nss, home, repo, *, ports=('eno1', ADAPTER), macs=None, profiles=None,
                 running=(), panel='password', panel_mac=ENO1_MAC, reach=('camera', 'arm'),
                 check_out='ok: ROS jazzy\n    arm_station     : /x\n'):
        self.nss = nss
        self.home = Path(home)
        self.repo = Path(repo)
        self.ports = list(ports)
        self.macs = macs or {'eno1': ENO1_MAC, ADAPTER: '00:e0:6c:0a:2c:bd'}
        self.profiles = profiles if profiles is not None else fresh_profiles()
        self.running = list(running)
        self.panel = panel            # 'key', 'password' or 'off'
        self.panel_unit = ('ExecStart=/usr/bin/python3 -u /home/pi/arm_panel/panel_sender.py '
                           '--port 9200 --wake-pin 3 --wake-mac %s --halt\n' % panel_mac)
        self.reach = set(reach)
        self.check_out = check_out
        self.calls = []

    def answer(self, code=0, out='', err=''):
        return subprocess.CompletedProcess([], code, out, err)

    def ssh(self, argv, env):
        target, remote = argv[-2], argv[-1]
        user, host = target.split('@')
        by_password = 'PubkeyAuthentication=no' in argv
        if host == self.nss.PANEL_HOST:
            if self.panel == 'off':
                return self.answer(255, err='ssh: connect to host 192.168.0.73 port 22: '
                                            'No route to host')
            allowed = (self.panel == 'key' and not by_password) or (
                by_password and (env or {}).get('NEW_ARM_SSH_PASSWORD') == PANEL_PASSWORD)
            if not allowed:
                return self.answer(255, err='pi@192.168.0.73: Permission denied '
                                            '(publickey,password).')
            if remote == 'true':
                return self.answer()
            if remote.startswith('cat '):
                return self.answer(out=self.panel_unit)
            found = re.search(r"--wake-mac ([0-9a-f:]{17})/'", remote)
            if remote.startswith('sudo -n sed') and found:
                self.panel_unit = re.sub(r'--wake-mac \S+', '--wake-mac ' + found.group(1),
                                         self.panel_unit)
                return self.answer()
            return self.answer(1, err='unexpected: ' + remote)
        which = 'camera' if user == 'orbitalreach' else 'arm'
        if which in self.reach and remote == 'true':
            return self.answer()
        return self.answer(255, err='ssh: connect to host %s port 22: No route to host' % host)

    def nmcli(self, args):
        if args == ['-t', '-f', 'DEVICE,TYPE', 'device', 'status']:
            lines = ['%s:ethernet' % p for p in self.ports] + ['wlp2s0:wifi', 'lo:loopback']
            return self.answer(out='\n'.join(lines) + '\n')
        if args[:1] == ['-g'] and args[2:4] == ['connection', 'show']:
            profile = self.profiles.get(args[4])
            if profile is None:
                return self.answer(10, err='Error: %s - no such connection profile.' % args[4])
            return self.answer(out=profile.get(args[1], '') + '\n')
        if args[:2] == ['connection', 'add']:
            name = args[args.index('con-name') + 1]
            settings = args[args.index('con-name') + 2:]
            profile = {'connection.interface-name': args[args.index('ifname') + 1]}
            profile.update(zip(settings[::2], settings[1::2]))
            self.profiles[name] = profile
            return self.answer()
        if args[:2] == ['connection', 'modify']:
            settings = args[3:]
            self.profiles[args[2]].update(zip(settings[::2], settings[1::2]))
            return self.answer()
        if args[:2] == ['connection', 'up']:
            return self.answer()
        return self.answer(1, err='nmcli: unexpected %s' % args)

    def run(self, argv, stdin=None, env=None, timeout=60):
        argv = [str(a) for a in argv]
        self.calls.append(argv)
        if argv[:2] == ['ps', '-C']:
            return self.answer(out=''.join('%s\n' % n for n in self.running))
        if argv[0] == 'nmcli':
            return self.nmcli(argv[1:])
        if argv[0] == 'cat' and argv[1].startswith('/sys/class/net/'):
            mac = self.macs.get(argv[1].split('/')[4])
            return self.answer(out=mac + '\n') if mac else self.answer(1)
        if argv[0] == 'ssh':
            return self.ssh(argv, env)
        scripts = str(self.repo / 'scripts')
        apps = self.home / '.local' / 'share' / 'applications'
        made = {
            (scripts + '/run_station.sh', '--install-launcher'): apps / 'arm-station.desktop',
            (scripts + '/run_power_switches.sh', '--install-launcher'):
                apps / 'power-switches.desktop',
            (scripts + '/run_panel_keeper.sh', '--install-autostart'):
                self.home / '.config' / 'autostart' / 'arm-panel-keeper.desktop',
        }.get(tuple(argv[:2]))
        if made is not None:
            made.parent.mkdir(parents=True, exist_ok=True)
            made.write_text('[Desktop Entry]\n')
            return self.answer(out='installed %s\n' % made)
        if argv[:2] == [scripts + '/run_station.sh', '--check']:
            return self.answer(out=self.check_out)
        if argv[:3] == ['sudo', 'install', '-m']:
            Path(argv[5]).write_text(Path(argv[4]).read_text())
            return self.answer()
        return self.answer(127, err='FakeStation: unexpected %s' % argv)

    def changing(self):
        """Every call that changes something."""
        return [c for c in self.calls
                if c[:3] in (['nmcli', 'connection', 'add'], ['nmcli', 'connection', 'modify'])
                or c[0] == 'sudo' or '--install-launcher' in c or '--install-autostart' in c
                or (c[0] == 'ssh' and 'sudo -n sed' in c[-1])]


def make_home(tmp_path, nss, monkeypatch):
    """Make a station home with its ros.env, a built stand-in repo and a commented GDM file."""
    home = tmp_path / 'home'
    (home / '.config' / 'arm_station').mkdir(parents=True)
    (home / '.config' / 'arm_station' / 'ros.env').write_text(
        'ROS_DOMAIN_ID=16\nARM_PLUG_NODE=2\nMYCOBOT_HOST=192.168.50.2\n')
    repo = tmp_path / 'repo'
    (repo / 'install').mkdir(parents=True)
    (repo / 'install' / 'setup.bash').write_text('')
    (repo / 'scripts').mkdir()
    unit = repo / 'scripts' / 'panel-sender.service'
    unit.write_text('ExecStart=... --wake-mac %s --halt\n' % ENO1_MAC)
    monkeypatch.setattr(nss, 'REPO', repo)
    monkeypatch.setattr(nss, 'PANEL_UNIT_IN_CODE', unit)
    monkeypatch.setenv('USER', 'orbitalreach')
    for name in ('ROS_DOMAIN_ID', 'CAMERA_PI_HOST', 'MYCOBOT_HOST', 'ARM_PLUG_NODE'):
        monkeypatch.delenv(name, raising=False)
    gdm = tmp_path / 'custom.conf'
    gdm.write_text('# GDM configuration storage\n\n[daemon]\n# Uncomment the line below to '
                   'force the login screen to use Xorg\n#WaylandEnable=false\n\n'
                   '# Enabling automatic login\n#  AutomaticLoginEnable = true\n'
                   '#  AutomaticLogin = user1\n\n[security]\n\n[xdmcp]\n')
    return home, repo, gdm


def setup_for(nss, tmp_path, station, gdm, answers, check=False,
              plugs=(('REAL ARM', True), ('CAMERAS', True), ('ROOM LIGHTS', False))):
    """Return a Setup on `station`, answering `answers` in turn."""
    ui = nss.common.Ui(tmp_path / 'run.log', color=False, answers=list(answers),
                       steps=nss.STEPS)
    work = tmp_path / ('work%d' % len(list(tmp_path.glob('work*'))))
    work.mkdir()
    args = argparse.Namespace(check=check, kit=None, gpg_ok=False)
    fakes = [(label, FakePlug(state)) for label, state in plugs]
    return nss.Setup(ui, station, args, station.home, work,
                     plugs=lambda home, env, log: fakes, gdm_conf=gdm)


# --- at the exhibit ---------------------------------------------------------------

def test_a_new_disk_gets_its_ports_its_wake_up_call_icons_and_login(nss, tmp_path,
                                                                    monkeypatch):
    home, repo, gdm = make_home(tmp_path, nss, monkeypatch)
    station = FakeStation(nss, home, repo, macs={'eno1': NEW_MAC, ADAPTER: '00:e0:6c:0a:2c:bd'})
    setup = setup_for(nss, tmp_path, station, gdm, [PANEL_PASSWORD, 'y'])
    assert setup.run() == 0, setup.ui.failures
    router, panel = station.profiles['Wired connection 1'], station.profiles['panel-direct']
    assert router['connection.interface-name'] == ADAPTER
    assert router['ipv4.addresses'] == '192.168.0.220/24,192.168.50.220/24'
    assert (router['ipv4.method'], router['ipv4.never-default']) == ('manual', 'yes')
    assert panel['connection.interface-name'] == 'eno1'
    assert (panel['ipv4.addresses'], panel['ipv4.routes']) == ('192.168.0.221/32',
                                                               '192.168.0.73/32')
    assert panel['802-3-ethernet.wake-on-lan'] == 'magic'
    # The panel now wakes this computer's built-in port, and the code's copy
    # of its service, which still names the old one, is said to be stale.
    assert '--wake-mac %s ' % NEW_MAC in station.panel_unit
    log = (tmp_path / 'run.log').read_text()
    assert 'scripts/panel-sender.service) still names %s' % ENO1_MAC in log
    for path in (home / '.local/share/applications/arm-station.desktop',
                 home / '.local/share/applications/power-switches.desktop',
                 home / '.config/autostart/arm-panel-keeper.desktop'):
        assert path.is_file(), path
    assert nss.autologin_user(gdm.read_text()) == 'orbitalreach'
    assert '[security]' in gdm.read_text()
    assert 'READY: the station computer is set up' in log
    assert PANEL_PASSWORD not in log


def test_a_second_run_changes_nothing(nss, tmp_path, monkeypatch):
    home, repo, gdm = make_home(tmp_path, nss, monkeypatch)
    station = FakeStation(nss, home, repo, macs={'eno1': NEW_MAC, ADAPTER: 'x'})
    assert setup_for(nss, tmp_path, station, gdm, [PANEL_PASSWORD, 'y']).run() == 0
    station.calls.clear()
    again = setup_for(nss, tmp_path, station, gdm, [PANEL_PASSWORD])
    assert again.run() == 0, again.ui.failures
    assert station.changing() == []
    assert again.ui.changes == []


def test_the_station_computer_there_now_passes_its_check(nss, tmp_path, monkeypatch):
    """The OptiPlex's own profiles, as control-panel.md records them, pass as they are."""
    home, repo, gdm = make_home(tmp_path, nss, monkeypatch)
    gdm.write_text('[daemon]\nAutomaticLoginEnable = true\nAutomaticLogin = orbitalreach\n')
    station = FakeStation(nss, home, repo, profiles=station_profiles(), panel='key')
    for path in (home / '.local/share/applications/arm-station.desktop',
                 home / '.local/share/applications/power-switches.desktop',
                 home / '.config/autostart/arm-panel-keeper.desktop'):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('')
    setup = setup_for(nss, tmp_path, station, gdm, [], check=True)
    assert setup.run() == 0, setup.ui.failures
    assert station.changing() == []
    assert setup.ui.warnings == []


def test_check_changes_nothing_and_names_what_is_missing(nss, tmp_path, monkeypatch):
    home, repo, gdm = make_home(tmp_path, nss, monkeypatch)
    before = gdm.read_text()
    station = FakeStation(nss, home, repo, macs={'eno1': NEW_MAC, ADAPTER: 'x'})
    setup = setup_for(nss, tmp_path, station, gdm, [], check=True)
    assert setup.run() == 1
    assert station.changing() == []
    assert gdm.read_text() == before
    text = ' | '.join(setup.ui.failures)
    for words in ('"Wired connection 1"', '"panel-direct" is missing', 'icon is missing',
                  'does not log in by itself'):
        assert words in text, words
    # It asks for no password: a check that cannot log in to the panel says so.
    assert not any('PubkeyAuthentication=no' in c for c in station.calls)


def test_an_old_disk_in_a_new_computer_changes_only_the_wake_up_address(nss, tmp_path,
                                                                        monkeypatch):
    home, repo, gdm = make_home(tmp_path, nss, monkeypatch)
    gdm.write_text('[daemon]\nAutomaticLoginEnable = true\nAutomaticLogin = orbitalreach\n')
    for path in (home / '.local/share/applications/arm-station.desktop',
                 home / '.local/share/applications/power-switches.desktop',
                 home / '.config/autostart/arm-panel-keeper.desktop'):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('')
    station = FakeStation(nss, home, repo, profiles=station_profiles(), panel='key',
                          macs={'eno1': NEW_MAC, ADAPTER: 'x'})
    setup = setup_for(nss, tmp_path, station, gdm, ['y'])
    assert setup.run() == 0, setup.ui.failures
    assert setup.ui.changes == ["The control panel's computer now wakes this one (%s)"
                                % NEW_MAC]


def test_a_new_usb_adapter_moves_the_routers_profile_onto_it(nss, tmp_path, monkeypatch):
    home, repo, gdm = make_home(tmp_path, nss, monkeypatch)
    station = FakeStation(nss, home, repo, profiles=station_profiles(), panel='key',
                          ports=('eno1', 'enx0011223344ff'))
    setup = setup_for(nss, tmp_path, station, gdm, ['y'])
    setup.run()
    assert station.profiles['Wired connection 1']['connection.interface-name'] == \
        'enx0011223344ff'
    assert ['nmcli', 'connection', 'up', 'Wired connection 1'] in station.calls


@pytest.mark.parametrize('ports, words', [
    (('eno1',), 'No USB network adapter is plugged in'),
    (('eno1', ADAPTER, 'enx0011223344ff'), '2 USB network adapters are plugged in')])
def test_the_routers_adapter_must_be_the_only_one(nss, tmp_path, monkeypatch, ports, words):
    home, repo, gdm = make_home(tmp_path, nss, monkeypatch)
    station = FakeStation(nss, home, repo, ports=ports, panel='key')
    setup = setup_for(nss, tmp_path, station, gdm, ['y'])
    assert setup.run() == 1
    assert any(words in f for f in setup.ui.failures)
    modified = [c[3] for c in station.calls if c[:3] == ['nmcli', 'connection', 'modify']]
    assert 'Wired connection 1' not in modified


def test_an_open_station_stops_the_set_up_but_not_the_check(nss, tmp_path, monkeypatch):
    home, repo, gdm = make_home(tmp_path, nss, monkeypatch)
    station = FakeStation(nss, home, repo, running=['arm_power', 'rviz2'])
    setup = setup_for(nss, tmp_path, station, gdm, [])
    assert setup.run() == 1
    assert 'The station is still open (arm_power, rviz2 running)' in setup.ui.failures[0]
    assert station.changing() == []
    check = setup_for(nss, tmp_path, station, gdm, [], check=True)
    check.run()
    assert not any('still open' in f for f in check.ui.failures)


def test_a_panel_that_does_not_answer_is_a_warning(nss, tmp_path, monkeypatch):
    home, repo, gdm = make_home(tmp_path, nss, monkeypatch)
    station = FakeStation(nss, home, repo, panel='off')
    setup = setup_for(nss, tmp_path, station, gdm, [])
    assert setup.run() == 0, setup.ui.failures
    assert any("control panel's computer did not answer" in w for w in setup.ui.warnings)


def test_a_plug_that_does_not_answer_fails_and_its_computer_is_still_tried(nss, tmp_path,
                                                                           monkeypatch):
    home, repo, gdm = make_home(tmp_path, nss, monkeypatch)
    station = FakeStation(nss, home, repo, panel='key')
    setup = setup_for(nss, tmp_path, station, gdm, ['y'],
                      plugs=(('REAL ARM', False), ('CAMERAS', None)))
    assert setup.run() == 1
    assert any('CAMERAS plug: did not answer' in f for f in setup.ui.failures)
    hosts = [c[-2] for c in station.calls if c[0] == 'ssh' and c[-1] == 'true']
    assert 'orbitalreach@192.168.0.246' in hosts
    assert 'er@192.168.50.2' not in hosts      # its plug is off


def test_the_stations_own_check_problems_are_warnings(nss, tmp_path, monkeypatch):
    home, repo, gdm = make_home(tmp_path, nss, monkeypatch)
    out = ('ok: ROS jazzy\n    dds profile     : none (ARM_DDS_PROFILE set, but its address '
           'is not up)\n')
    station = FakeStation(nss, home, repo, panel='key', check_out=out)
    setup = setup_for(nss, tmp_path, station, gdm, ['y'])
    setup.run()
    assert any('its address is not up' in w for w in setup.ui.warnings)


# --- the pieces --------------------------------------------------------------------

@pytest.mark.parametrize('text', [
    '[daemon]\n#  AutomaticLoginEnable = true\n#  AutomaticLogin = user1\n\n[security]\n',
    '[security]\nDisallowTCP = true\n',
    '',
    '[daemon]\nAutomaticLoginEnable = false\nAutomaticLogin = someone\n'])
def test_gdm_autologin_is_set_whatever_the_file_held(nss, text):
    new = nss.gdm_autologin(text, 'orbitalreach')
    assert nss.autologin_user(new) == 'orbitalreach'
    assert new.count('AutomaticLogin =') == 1
    if '[security]' in text:
        assert '[security]' in new


def test_autologin_outside_the_daemon_section_does_not_count(nss):
    assert nss.autologin_user('[security]\nAutomaticLoginEnable = true\n'
                              'AutomaticLogin = orbitalreach\n') == ''


def test_the_panels_service_in_the_code_names_the_station_computer(nss):
    """The wake address is read from the very file the panel's computer runs."""
    text = (WS_ROOT / 'scripts' / 'panel-sender.service').read_text()
    assert nss.wake_mac_in(text) == ENO1_MAC


def test_the_built_in_port_is_never_a_usb_adapter(nss):
    assert nss.built_in_port([(ADAPTER, 'ethernet'), ('enp0s31f6', 'ethernet')]) == \
        'enp0s31f6'
    assert nss.built_in_port([('enp3s0', 'ethernet'), ('eno1', 'ethernet')]) == 'eno1'
    assert nss.built_in_port([(ADAPTER, 'ethernet'), ('wlp2s0', 'wifi')]) is None


def test_the_plugs_are_the_stations_own_three(nss, tmp_path, monkeypatch):
    """station_plugs builds them with the station's own code, in its order."""
    home = tmp_path / 'home'
    (home / '.config' / 'arm_station').mkdir(parents=True)
    (home / '.config' / 'arm_station' / 'lights.toml').write_text(
        'host = "led-strips.local"\nsecrets = "/nowhere/secrets.yaml"\nplug_node = 3\n')
    plugs = nss.station_plugs(home, {'ARM_PLUG_NODE': '2'}, None)
    if plugs is None:      # no chip-tool here: the code's own test says so
        from arm_station.power import switches
        monkeypatch.setattr(switches, 'chip_tool_present', lambda: True)
        plugs = nss.station_plugs(home, {'ARM_PLUG_NODE': '2'}, None)
    assert [(title, plug.node) for title, plug in plugs] == [
        ('REAL ARM', '2'), ('CAMERAS', '1'), ('ROOM LIGHTS', '3')]


# --- the kit -------------------------------------------------------------------------

def stand_in_repo(path):
    """Make a small git repo, as REPO, with the restore script beside it."""
    (path / 'scripts').mkdir(parents=True)
    (path / 'README').write_text('stand-in\n')
    env = dict(os.environ, GIT_AUTHOR_NAME='t', GIT_AUTHOR_EMAIL='t@t',
               GIT_COMMITTER_NAME='t', GIT_COMMITTER_EMAIL='t@t')
    for argv in (['git', 'init', '-q', '-b', 'main'], ['git', 'add', '-A'],
                 ['git', 'commit', '-q', '-m', 'stand-in'],
                 ['git', 'remote', 'add', 'origin', 'git@example.invalid:arm.git']):
        subprocess.run(argv, cwd=path, env=env, check=True)
    return subprocess.run(['git', 'rev-parse', 'HEAD'], cwd=path, capture_output=True,
                          text=True, check=True).stdout.strip()


def station_home(path):
    """Make a station's home: what the kit carries, and what it must leave."""
    files = {
        '.config/arm_station/ros.env': 'ROS_DOMAIN_ID=16\n',
        '.config/arm_station/pin': '1234\n',
        '.config/arm_station/chip-tool-backup/chip_tool_config.ini': 'x',
        '.config/arm_station/ros.env.tmp': 'half written',
        '.config/monitors.xml': '<monitors/>',
        '.local/share/arm_station/missions/m1/mission.json': '{}',
        '.local/share/arm_station/music/song.ogg': 'ogg',
        '.local/share/arm_station/new_arm_setup/2026.log': 'old record',
        '.local/share/arm_station/new_station_setup/2026.log': 'old record',
        'snap/chip-tool/common/chip_tool_config.ini': 'fabric',
        'snap/chip-tool/common/chip_tool_config.alpha.ini': 'fabric',
        'snap/chip-tool/common/paa-root-certs/a.pem': 'cert',
        'snap/chip-tool/common/pair.log': 'log',
        '.ssh/id_ed25519': 'PRIVATE',
        '.ssh/id_ed25519.pub': 'ssh-ed25519 AAAA station',
        '.ssh/known_hosts': '192.168.0.246 ssh-ed25519 AAAA\n',
        '.ssh/agent.sock': 'not a key',
        '.cache/arm_station/speech/x.wav': 'cache',
    }
    for rel, text in files.items():
        (path / rel).parent.mkdir(parents=True, exist_ok=True)
        (path / rel).write_text(text)
    (path / '.ssh').chmod(0o700)
    (path / '.ssh' / 'id_ed25519').chmod(0o600)


KEPT = ['.config/arm_station/chip-tool-backup/chip_tool_config.ini',
        '.config/arm_station/pin', '.config/arm_station/ros.env', '.config/monitors.xml',
        '.local/share/arm_station/missions/m1/mission.json',
        '.local/share/arm_station/music/song.ogg', '.ssh/id_ed25519', '.ssh/id_ed25519.pub',
        '.ssh/known_hosts', 'snap/chip-tool/common/chip_tool_config.alpha.ini',
        'snap/chip-tool/common/chip_tool_config.ini',
        'snap/chip-tool/common/paa-root-certs/a.pem']


def test_the_kit_carries_the_stations_own_files_and_nothing_else(nss, tmp_path):
    station_home(tmp_path)
    assert nss.kit_files(tmp_path) == KEPT


def test_the_kit_carries_the_boards_secrets_which_git_does_not(nss, tmp_path, monkeypatch):
    """firmware/*/secrets.yaml is git-ignored, so only the kit's files can carry it."""
    station_home(tmp_path)
    repo = tmp_path / 'arm_ws'
    for board in ('led_strips', 'remote_power'):
        (repo / 'firmware' / board).mkdir(parents=True)
        (repo / 'firmware' / board / 'secrets.yaml').write_text('wifi_password: "x"\n')
    (repo / 'firmware' / 'led_strips' / 'led-strips.yaml').write_text('esphome:\n')
    monkeypatch.setattr(nss, 'REPO', repo)
    assert nss.kit_files(tmp_path) == sorted(KEPT + [
        'arm_ws/firmware/led_strips/secrets.yaml', 'arm_ws/firmware/remote_power/secrets.yaml'])
    ignored = (WS_ROOT / '.gitignore').read_text()
    assert 'firmware/**/secrets.yaml' in ignored


class KitShell:
    """The real commands, but the station closed and its ports pretend."""

    def __init__(self, nss, running=()):
        self.real = nss.common.Shell()
        self.running = running

    def run(self, argv, stdin=None, env=None, timeout=60):
        if argv[:2] == ['ps', '-C']:
            return subprocess.CompletedProcess(argv, 0, ''.join(n + '\n' for n in self.running),
                                               '')
        if argv[0] == 'nmcli':
            return subprocess.CompletedProcess(argv, 0, 'eno1:ethernet\n', '')
        if argv[0] == 'cat' and str(argv[1]).startswith('/sys/class/net/'):
            return subprocess.CompletedProcess(argv, 0, ENO1_MAC + '\n', '')
        return self.real.run(argv, stdin=stdin, env=env, timeout=timeout)


def make_kit(nss, tmp_path, monkeypatch, answers, running=()):
    """Run make_kit into tmp_path/stick; return (status, ui, commit)."""
    home = tmp_path / 'home'
    station_home(home)
    commit = stand_in_repo(tmp_path / 'repo')
    monkeypatch.setattr(nss, 'REPO', tmp_path / 'repo')
    monkeypatch.setenv('USER', 'orbitalreach')
    stick = tmp_path / 'stick'
    stick.mkdir(exist_ok=True)
    work = tmp_path / 'work'
    work.mkdir(exist_ok=True)
    ui = nss.common.Ui(tmp_path / 'kit.log', color=False, answers=list(answers))
    args = argparse.Namespace(kit=str(stick), check=False, gpg_ok=False)
    status = nss.make_kit(ui, KitShell(nss, running), args, home, work)
    return status, ui, commit


def open_kit(path, passphrase, dest):
    """Unlock a kit with gpg, as the manual's paste does, into dest."""
    gnupg = dest / 'gnupg'
    gnupg.mkdir(mode=0o700, parents=True)
    env = dict(os.environ, GNUPGHOME=str(gnupg))
    done = subprocess.run(['gpg', '--batch', '--no-symkey-cache', '--pinentry-mode', 'loopback',
                           '--passphrase-fd', '0', '--decrypt', '--output',
                           str(dest / 'kit.tar.gz'), str(path)],
                          input=passphrase + '\n', env=env, capture_output=True, text=True)
    subprocess.run(['gpgconf', '--kill', 'gpg-agent'], env=env, capture_output=True)
    return done


def test_a_kit_opens_with_its_passphrase_and_holds_everything(nss, tmp_path, monkeypatch):
    status, ui, commit = make_kit(nss, tmp_path, monkeypatch, [PASSPHRASE, PASSPHRASE])
    assert status == 0, ui.failures
    kits = list((tmp_path / 'stick').glob('station-kit-*.gpg'))
    assert len(kits) == 1, kits
    assert not list((tmp_path / 'stick').glob('*.part'))
    wrong = open_kit(kits[0], 'not the passphrase at all', tmp_path / 'wrong')
    assert wrong.returncode != 0
    done = open_kit(kits[0], PASSPHRASE, tmp_path / 'open')
    assert done.returncode == 0, done.stderr
    with tarfile.open(tmp_path / 'open' / 'kit.tar.gz') as tar:
        names = {m.name: m for m in tar.getmembers() if m.isfile()}
        settings = tar.extractfile('station-kit/settings.env').read().decode()
    assert sorted(n[len('station-kit/home/'):] for n in names
                  if n.startswith('station-kit/home/')) == KEPT
    assert {'station-kit/arm_ws.bundle', 'station-kit/station_restore.sh',
            'station-kit/README.txt'} <= set(names)
    assert names['station-kit/home/.ssh/id_ed25519'].mode & 0o777 == 0o600
    assert names['station-kit/station_restore.sh'].mode & 0o111
    assert 'STATION_COMMIT=%s\n' % commit in settings
    assert 'KIT_USER=orbitalreach\n' in settings
    assert 'OLD_PANEL_PORT_MAC=%s\n' % ENO1_MAC in settings
    # The kit's own record keeps neither the passphrase nor the key.
    log = (tmp_path / 'kit.log').read_text()
    assert PASSPHRASE not in log and 'PRIVATE' not in log


def test_a_kit_with_no_passphrase_typed_gets_one_shown_only_on_the_screen(nss, tmp_path,
                                                                          monkeypatch, capsys):
    status, ui, _ = make_kit(nss, tmp_path, monkeypatch, [''])
    assert status == 0, ui.failures
    shown = re.findall(r'^ {8}([a-z0-9]{4}(?:-[a-z0-9]{4}){4})$', capsys.readouterr().out, re.M)
    assert len(shown) == 1
    assert shown[0] not in (tmp_path / 'kit.log').read_text()
    kit = next((tmp_path / 'stick').glob('station-kit-*.gpg'))
    assert open_kit(kit, shown[0], tmp_path / 'open').returncode == 0


@pytest.mark.parametrize('answers, words', [
    ([PASSPHRASE, PASSPHRASE + 'x'], 'The two passphrases differ'),
    (['short', 'short'], 'shorter than 12 characters')])
def test_a_bad_passphrase_writes_no_kit(nss, tmp_path, monkeypatch, answers, words):
    status, ui, _ = make_kit(nss, tmp_path, monkeypatch, answers)
    assert status == 2
    assert words in ui.failures[0]
    assert list((tmp_path / 'stick').iterdir()) == []


def test_no_kit_while_the_station_is_open(nss, tmp_path, monkeypatch):
    status, ui, _ = make_kit(nss, tmp_path, monkeypatch, [PASSPHRASE, PASSPHRASE],
                             running=['cartesian_teleop'])
    assert status == 2
    assert 'The station is still open' in ui.failures[0]
    assert list((tmp_path / 'stick').iterdir()) == []


def test_the_program_compiles_and_says_how_it_is_used(nss):
    done = subprocess.run([str(SCRIPT), '--help'], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert '--kit' in done.stdout and '--check' in done.stdout
