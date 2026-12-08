"""
scripts/new_board_setup.py, against a pretend station and pretend boards.

The FakeStation answers ps, the groups, the serial ports, and the ESP tools
(plain, or under sh -c, or under sg dialout), and keeps every call; the
lights board's web page is a stand-in for the HTTP check.
"""

import argparse
import importlib.util
from pathlib import Path
import shlex
import subprocess

import pytest

WS_ROOT = Path(__file__).resolve().parents[3]
SCRIPT = WS_ROOT / 'scripts' / 'new_board_setup.py'
PORT = 'pci-0000:00:14.0-usb-0:2:1.0-port0'
WEB_PASSWORD = 'web-secret'


@pytest.fixture(scope='module')
def nbs():
    spec = importlib.util.spec_from_file_location('new_board_setup_t', SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakeStation:
    def __init__(self, running=(), groups='orbitalreach sudo dialout', members='orbitalreach',
                 ports=(PORT,), flashes=True, ip='192.168.0.181', state=True):
        self.running, self.groups, self.members = list(running), groups, members
        self.ports, self.flashes, self.ip, self.state = list(ports), flashes, ip, state
        self.calls = []

    def unwrap(self, argv):
        """Return the tool's own argv, whatever wraps it."""
        if argv[:3] == ['sg', 'dialout', '-c']:
            argv = shlex.split(argv[3])
        if argv[:2] == ['sh', '-c']:
            argv = shlex.split(argv[2].split(' && exec ', 1)[1])
        return argv

    def run(self, argv, stdin=None, env=None, timeout=60):
        argv = [str(a) for a in argv]
        self.calls.append(argv)
        ok = lambda out='', code=0: subprocess.CompletedProcess(argv, code, out, '')  # noqa
        if argv[:2] == ['ps', '-C']:
            return ok(''.join(n + '\n' for n in self.running))
        if argv == ['id', '-nG']:
            return ok(self.groups + '\n')
        if argv == ['getent', 'group', 'dialout']:
            return ok('dialout:x:20:%s\n' % self.members)
        if argv[:3] == ['sudo', 'usermod', '-aG']:
            self.members = argv[4]
            return ok()
        if argv == ['ls', '/dev/serial/by-path']:
            return ok(''.join(p + '\n' for p in self.ports))
        tool = self.unwrap(argv)
        if tool[:3] == ['env', '-u', 'PYTHONPATH']:
            tool = [t for t in tool[3:] if '=' not in t or t.startswith('-')]
        names = [Path(t).name for t in tool]
        if 'esphome' in names and 'run' in tool:
            return ok('INFO Successfully uploaded program.\n', 0 if self.flashes else 1)
        if 'esphome' in names and 'logs' in tool:
            return ok('[I][wifi:617]: WiFi Connected!\n[C][wifi:428]:   IP Address: %s\n'
                      % self.ip if self.ip else '[W][wifi]: no network\n', 124)
        if 'pio' in names:
            return ok('[SUCCESS] Took 41.3 seconds\n', 0 if self.flashes else 1)
        if 'python' in names and '-c' in tool:
            if self.state:
                return ok('LIGHT 0 2841\nMAGNET OFF 2841\nDOOR CLOSED 2842\n')
            return ok('')
        return subprocess.CompletedProcess(argv, 127, '', 'unexpected %s' % argv)

    def tools(self):
        return [c for c in self.calls if c[0] in ('env', 'sh', 'sg')]


def make_home(nbs, tmp_path, monkeypatch, secrets=True, tools=True):
    home = tmp_path / 'home'
    (home / '.config' / 'arm_station').mkdir(parents=True)
    (home / '.config' / 'arm_station' / 'lights.toml').write_text(
        '# the lights\nhost = "192.168.0.180"\nsecrets = "~/arm_ws/x.yaml"\nplug_node = 3\n')
    if tools:
        bin_ = home / '.local' / 'share' / 'esp-tools' / 'venv' / 'bin'
        bin_.mkdir(parents=True)
        for name in ('esphome', 'pio', 'python'):
            (bin_ / name).write_text('')
    repo = tmp_path / 'repo'
    (repo / 'firmware' / 'led_strips').mkdir(parents=True)
    if secrets:
        (repo / 'firmware' / 'led_strips' / 'secrets.yaml').write_text(
            'wifi_ssid: "arm-wireless"\nweb_password: "%s"\n' % WEB_PASSWORD)
    monkeypatch.setattr(nbs, 'REPO', repo)
    monkeypatch.setenv('USER', 'orbitalreach')
    return home


def setup_for(nbs, tmp_path, monkeypatch, answers, check=False, secrets=True, tools=True,
              http=None, **station):
    home = make_home(nbs, tmp_path, monkeypatch, secrets=secrets, tools=tools)
    ui = nbs.common.Ui(tmp_path / 'run.log', color=False, answers=list(answers),
                       steps=nbs.STEPS)
    fake = FakeStation(**station)
    asked = []

    def web(host, password):
        asked.append((host, password))
        return 200 if http is None else http

    setup = nbs.Setup(ui, fake, argparse.Namespace(check=check), home, http=web)
    return setup, fake, asked, home


def test_a_new_lights_board_is_flashed_found_and_given_to_the_station(nbs, tmp_path,
                                                                      monkeypatch):
    setup, fake, asked, home = setup_for(nbs, tmp_path, monkeypatch, ['1', ''])
    assert setup.run() == 0, setup.ui.failures
    flash = fake.unwrap(fake.tools()[0])
    assert flash[:1] == ['env'] and '--no-logs' in flash
    assert flash[flash.index('--device') + 1] == '/dev/serial/by-path/' + PORT
    assert 'firmware/led_strips/led-strips.yaml' in flash
    toml = (home / '.config' / 'arm_station' / 'lights.toml').read_text()
    assert toml == ('# the lights\nhost = "192.168.0.181"\nsecrets = "~/arm_ws/x.yaml"\n'
                    'plug_node = 3\n')
    assert asked == [('192.168.0.181', WEB_PASSWORD)]
    assert WEB_PASSWORD not in (tmp_path / 'run.log').read_text()


def test_a_board_back_at_the_old_address_changes_no_settings(nbs, tmp_path, monkeypatch):
    setup, _, _, home = setup_for(nbs, tmp_path, monkeypatch, ['1', ''], ip='192.168.0.180')
    assert setup.run() == 0, setup.ui.failures
    assert setup.ui.changes == ['Wrote the lights program to the new board']


def test_a_new_flashlight_board_is_flashed_and_answers_its_state(nbs, tmp_path, monkeypatch):
    setup, fake, asked, home = setup_for(nbs, tmp_path, monkeypatch, ['2', ''])
    assert setup.run() == 0, setup.ui.failures
    flash = fake.unwrap(fake.tools()[0])
    assert 'PLATFORMIO_CORE_DIR=%s' % (home / '.local/share/esp-tools/platformio') in flash
    at = flash.index('run')
    assert flash[at:at + 6] == ['run', '-d', 'firmware/flashlight', '-t', 'upload',
                                '--upload-port']
    assert flash[flash.index('--upload-port') + 1] == '/dev/serial/by-path/' + PORT
    assert asked == []
    log = (tmp_path / 'run.log').read_text()
    assert 'LIGHT 0 2841; MAGNET OFF 2841; DOOR CLOSED 2842' in log
    assert 'starts without one' in log


def test_a_flashlight_board_that_does_not_answer_fails(nbs, tmp_path, monkeypatch):
    setup, _, _, _ = setup_for(nbs, tmp_path, monkeypatch, ['2', ''], state=False)
    assert setup.run() == 1
    assert 'did not answer as the flashlight board should' in setup.ui.failures[0]


def test_a_login_older_than_dialout_runs_the_tools_through_sg(nbs, tmp_path, monkeypatch):
    setup, fake, _, _ = setup_for(nbs, tmp_path, monkeypatch, ['2', ''],
                                  groups='orbitalreach sudo')
    assert setup.run() == 0, setup.ui.failures
    assert fake.tools() and all(c[:3] == ['sg', 'dialout', '-c'] for c in fake.tools())
    assert not any(c[0] == 'sudo' for c in fake.calls)


def test_a_user_outside_dialout_is_added_once(nbs, tmp_path, monkeypatch):
    setup, fake, _, _ = setup_for(nbs, tmp_path, monkeypatch, ['2', ''],
                                  groups='orbitalreach sudo', members='')
    assert setup.run() == 0, setup.ui.failures
    assert ['sudo', 'usermod', '-aG', 'dialout', 'orbitalreach'] in fake.calls
    assert all(c[:3] == ['sg', 'dialout', '-c'] for c in fake.tools())


@pytest.mark.parametrize('kwargs, answers, words', [
    ({'running': ['rviz2']}, ['1', ''], 'The station is still open'),
    ({'tools': False}, ['1', ''], 'The board tools are not installed'),
    ({'secrets': False}, ['1', ''], "The lights board's settings"),
    ({'ports': ()}, ['1', ''], 'No board was found on the USB'),
    ({'ports': (PORT, 'other-port0')}, ['1', ''], '2 USB serial devices are plugged in'),
    ({'flashes': False}, ['2', ''], 'Writing its program failed'),
    ({'ip': ''}, ['1', ''], 'The board did not say its address'),
    ({'http': 401}, ['1', ''], 'did not answer at 192.168.0.181 as the station needs (401)')])
def test_what_stops_it(nbs, tmp_path, monkeypatch, kwargs, answers, words):
    setup, _, _, _ = setup_for(nbs, tmp_path, monkeypatch, answers, **kwargs)
    assert setup.run() == 1
    assert words in setup.ui.failures[0], setup.ui.failures


def test_check_logs_in_where_the_station_looks(nbs, tmp_path, monkeypatch):
    setup, fake, asked, _ = setup_for(nbs, tmp_path, monkeypatch, [], check=True)
    assert setup.run() == 0, setup.ui.failures
    assert asked == [('192.168.0.180', WEB_PASSWORD)]
    assert fake.tools() == []


def test_ip_from_log_takes_the_last_address(nbs):
    assert nbs.ip_from_log('IP Address: 10.0.0.2\n...\n  IP Address: 192.168.0.181\n') == \
        '192.168.0.181'
    assert nbs.ip_from_log('no address here') == ''


def test_set_host_changes_only_the_host_line(nbs):
    text = '# host = "commented"\nhost = "192.168.0.180"\n[curve]\nhost = "not this"\n'
    assert nbs.set_host(text, '10.1.1.1') == \
        '# host = "commented"\nhost = "10.1.1.1"\n[curve]\nhost = "not this"\n'
    assert nbs.set_host('plug_node = 3\n', '10.1.1.1') == 'host = "10.1.1.1"\nplug_node = 3\n'


def test_http_ok_says_why_when_nothing_answers(nbs):
    assert isinstance(nbs.http_ok('127.0.0.1:9', 'x', timeout=2), str)


def test_the_state_query_compiles_and_asks_only_state(nbs):
    compile(nbs.STATE_QUERY, 'state_query', 'exec')
    assert "port.write(b'STATE\\n')" in nbs.STATE_QUERY
