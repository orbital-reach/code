"""
scripts/new_plug_setup.py, against a pretend chip-tool.

The FakeStation answers ps, the Bluetooth folder and every chip-tool run (all
under flock), and records them; the plugs are stand-ins with the station's
own MatterPlug's node, endpoint and is_on. One test builds the plugs with the
station's real code, to hold the titles and nodes this program relies on.
"""

import argparse
import importlib.util
from pathlib import Path
import subprocess

import pytest

WS_ROOT = Path(__file__).resolve().parents[3]
SCRIPT = WS_ROOT / 'scripts' / 'new_plug_setup.py'
SSID = 'arm-wireless'
WIFI_PASSWORD = 'wifi-secret-123'
CODE = '3497-011-2332'


@pytest.fixture(scope='module')
def nps():
    spec = importlib.util.spec_from_file_location('new_plug_setup_t', SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FakePlug:
    def __init__(self, node, state=True):
        self.node, self.endpoint, self.state = str(node), '1', state

    def is_on(self, tries=1):
        return self.state


class FakeStation:
    def __init__(self, running=(), bluetooth=('hci0',), pairs=True, writes=True, echo=''):
        self.echo = echo
        self.running = list(running)
        self.bluetooth = list(bluetooth)
        self.pairs = pairs
        self.writes = writes
        self.calls = []

    def run(self, argv, stdin=None, env=None, timeout=60):
        argv = [str(a) for a in argv]
        self.calls.append(argv)
        ok = lambda out='': subprocess.CompletedProcess(argv, 0, out, '')  # noqa: E731
        if argv[:2] == ['ps', '-C']:
            return ok(''.join(n + '\n' for n in self.running))
        if argv == ['ls', '/sys/class/bluetooth']:
            return ok(''.join(n + '\n' for n in self.bluetooth))
        if argv[0] == 'flock' and argv[2] == '/snap/bin/chip-tool':
            args = argv[3:]
            if args[:2] == ['pairing', 'code-wifi']:
                if self.pairs:
                    return ok('\x1b[0;32m[1700000000.1] CHIP:TOO: Device commissioning '
                              'completed with success\x1b[0m\n')
                return ok(self.echo + 'CHIP:TOO: Run command failure: CHIP Error '
                          '0x00000032: Timeout\n')
            if args[:3] == ['onoff', 'write', 'start-up-on-off']:
                return ok('CHIP:DMG: status = 0x00 (SUCCESS),\n' if self.writes else
                          'CHIP:DMG: status = 0x01 (FAILURE)\n')
        return subprocess.CompletedProcess(argv, 127, '', 'unexpected %s' % argv)

    def chip_runs(self):
        return [c[3:] for c in self.calls if c[0] == 'flock']


def make_home(tmp_path, secrets=True, certs=True):
    home = tmp_path / 'home'
    config = home / '.config' / 'arm_station'
    config.mkdir(parents=True)
    (config / 'ros.env').write_text('ROS_DOMAIN_ID=16\nARM_PLUG_NODE=2\n')
    path = tmp_path / 'secrets.yaml'
    if secrets:
        path.write_text('wifi_ssid: "%s"\nwifi_password: "%s"\nweb_password: "w"\n'
                        % (SSID, WIFI_PASSWORD))
    (config / 'lights.toml').write_text('host = "192.168.0.180"\nsecrets = "%s"\n'
                                        'plug_node = 3\n' % path)
    if certs:
        (home / 'snap' / 'chip-tool' / 'common' / 'paa-root-certs').mkdir(parents=True)
        (home / 'snap' / 'chip-tool' / 'common' / 'paa-root-certs' / 'a.der').write_text('x')
    return home


def setup_for(nps, tmp_path, answers, check=False, plugs='three', monkeypatch=None,
              **station):
    home = make_home(tmp_path, **{k: station.pop(k) for k in ('secrets', 'certs')
                                  if k in station})
    if monkeypatch is not None:   # no repo copies of secrets.yaml in these tests
        monkeypatch.setattr(nps, 'REPO', tmp_path / 'no-repo')
    found = {'three': [('REAL ARM', FakePlug(2)), ('CAMERAS', FakePlug(1)),
                       ('ROOM LIGHTS', FakePlug(3, False))],
             'none': None}[plugs] if isinstance(plugs, str) else plugs
    ui = nps.common.Ui(tmp_path / 'run.log', color=False, answers=list(answers),
                       steps=nps.STEPS)
    fake = FakeStation(**station)
    setup = nps.Setup(ui, fake, argparse.Namespace(check=check), home,
                      plugs=lambda home, env, log: found)
    return setup, fake


def test_a_new_arm_plug_is_paired_under_the_old_node_and_stays_off_after_a_cut(nps, tmp_path):
    setup, fake = setup_for(nps, tmp_path, ['1', CODE])
    assert setup.run() == 0, setup.ui.failures
    pairing, write = fake.chip_runs()
    certs = str(tmp_path / 'home' / 'snap' / 'chip-tool' / 'common' / 'paa-root-certs')
    assert pairing == ['pairing', 'code-wifi', '2', SSID, WIFI_PASSWORD, '34970112332',
                       '--paa-trust-store-path', certs]
    assert write == ['onoff', 'write', 'start-up-on-off', '0', '2', '1']
    lock = str(tmp_path / 'home' / '.cache' / 'arm_station' / 'chip-tool.lock')
    assert all(c[:2] == ['flock', lock] for c in fake.calls if c[0] == 'flock')
    log = (tmp_path / 'run.log').read_text()
    assert WIFI_PASSWORD not in log
    assert 'Make a new station kit now' in log
    assert setup.ui.changes == ['The new REAL ARM plug is paired, as Matter node 2',
                                'After a power cut, the REAL ARM plug stays OFF']


def test_the_cameras_plug_comes_back_on_after_a_cut(nps, tmp_path):
    setup, fake = setup_for(nps, tmp_path, ['2', '34970112332'])
    assert setup.run() == 0, setup.ui.failures
    assert fake.chip_runs()[1] == ['onoff', 'write', 'start-up-on-off', '1', '1', '1']


def test_a_failed_pairing_stops_before_the_start_up_setting(nps, tmp_path):
    setup, fake = setup_for(nps, tmp_path, ['3', CODE], pairs=False)
    assert setup.run() == 1
    assert 'The plug did not pair' in setup.ui.failures[0]
    assert 'Timeout' in setup.ui.failures[0]
    assert len(fake.chip_runs()) == 1


def test_the_wifi_password_is_masked_even_if_chip_tool_prints_it(nps, tmp_path):
    echo = 'CHIP:DL: credentials %s / %s\n' % (SSID, WIFI_PASSWORD)
    setup, _ = setup_for(nps, tmp_path, ['1', CODE], pairs=False, echo=echo)
    assert setup.run() == 1
    assert WIFI_PASSWORD not in (tmp_path / 'run.log').read_text()
    assert WIFI_PASSWORD not in ' '.join(setup.ui.failures)


def test_without_the_boards_secrets_it_asks_for_the_wifi(nps, tmp_path, monkeypatch):
    setup, fake = setup_for(nps, tmp_path, ['my-wifi', 'typed-pw', '1', CODE],
                            secrets=False, monkeypatch=monkeypatch)
    assert setup.run() == 0, setup.ui.failures
    assert fake.chip_runs()[0][3:5] == ['my-wifi', 'typed-pw']
    assert 'typed-pw' not in (tmp_path / 'run.log').read_text()


@pytest.mark.parametrize('kwargs, words', [
    ({'running': ['arm_power']}, 'The station is still open'),
    ({'bluetooth': ()}, 'no Bluetooth'),
    ({'certs': False}, 'The certificates pairing needs are missing'),
    ({'plugs': 'none'}, 'chip-tool, which pairs and switches the plugs, is not installed')])
def test_what_it_cannot_do_without_stops_it_before_any_chip_tool(nps, tmp_path, kwargs, words):
    setup, fake = setup_for(nps, tmp_path, ['1', CODE], **kwargs)
    assert setup.run() == 1
    assert words in setup.ui.failures[0]
    assert fake.chip_runs() == []


def test_a_wrong_code_is_asked_again_then_refused(nps, tmp_path):
    setup, fake = setup_for(nps, tmp_path, ['1', '123', 'abc', '45'])
    assert setup.run() == 1
    assert setup.ui.failures == ['No pairing code was given.']
    assert fake.chip_runs() == []


def test_check_reads_every_plug_and_pairs_nothing(nps, tmp_path):
    plugs = [('REAL ARM', FakePlug(2)), ('CAMERAS', FakePlug(1, None))]
    setup, fake = setup_for(nps, tmp_path, [], check=True, plugs=plugs, bluetooth=())
    assert setup.run() == 1
    assert setup.ui.failures == ['CAMERAS plug: did not answer. Check it is plugged in. If it '
                                 'is new, run this again to pair it.']
    assert fake.chip_runs() == []


@pytest.mark.parametrize('text, digits', [
    ('3497-011-2332', '34970112332'), ('MT: 34970112332', '34970112332'),
    ('1234', ''), ('123456789012345678901', '123456789012345678901')])
def test_code_digits(nps, text, digits):
    assert nps.code_digits(text) == digits


def test_read_secrets_takes_quoted_and_bare_values(nps, tmp_path):
    path = tmp_path / 's.yaml'
    path.write_text('# a comment\nwifi_ssid: arm-wireless\nwifi_password: "p: w#d"\n'
                    "ota_password: 'x'\nempty:\n")
    assert nps.read_secrets(path) == {'wifi_ssid': 'arm-wireless', 'wifi_password': 'p: w#d',
                                      'ota_password': 'x', 'empty': ''}


def test_the_lock_and_the_titles_are_the_stations_own(nps, tmp_path, monkeypatch):
    """The lock is plug.py's, and START_UP and POWERS name the station's own plugs."""
    src = str(WS_ROOT / 'src' / 'arm_station')
    monkeypatch.syspath_prepend(src)
    from arm_station.power import plug, switches
    assert plug.CHIP_TOOL_LOCK == Path.home() / nps.LOCK
    assert plug.CHIP_TOOL == nps.CHIP_TOOL
    monkeypatch.setattr(switches, 'chip_tool_present', lambda: True)
    home = make_home(tmp_path)
    found = nps.station.station_plugs(home, {'ARM_PLUG_NODE': '2'}, None)
    titles = [title for title, _ in found]
    assert titles == ['REAL ARM', 'CAMERAS', 'ROOM LIGHTS']
    assert set(nps.POWERS) == set(titles) and set(nps.START_UP) <= set(titles)
