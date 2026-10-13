"""The lights node: settings, the brightness curve, what it sends, and recovery.

Nothing here needs the ESP32. The HTTP tests run a local server that checks
digest auth the way ESPHome does, so a wrong password or a missing body
fails here before it fails on the strips. D-030, docs/led-strips/README.md.
"""

from hashlib import md5
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import math
from pathlib import Path
import re
import threading

import pytest
from rclpy.qos import DurabilityPolicy, ReliabilityPolicy

from arm_station.lights import plan
from arm_station.lights.esp32 import Esp32, read_web_password
from arm_station.lights.plan import StripRequest, StripTarget
from arm_station.lights.settings import Curve, LightSettings, load_settings, Strip
from arm_station.lights.sync import Lights

EXAMPLE = Path(__file__).resolve().parents[3] / 'docs' / 'led-strips' / 'lights.example.toml'


def settings(**overrides) -> LightSettings:
    values = dict(host='esp32', secrets=Path('/none'),
                  strips=(Strip('ceiling', 'Ceiling', 1), Strip('floor', 'Floor', 3)),
                  transition_s=1.0)
    values.update(overrides)
    return LightSettings(**values)


def write(tmp_path, text) -> Path:
    path = tmp_path / 'lights.toml'
    path.write_text(text, encoding='utf-8')
    return path


# --- settings ---------------------------------------------------------------

def test_the_example_settings_file_loads_cleanly():
    loaded, problems = load_settings(EXAMPLE)
    assert problems == []
    assert loaded.host == '192.168.0.180'
    assert [(s.id, s.output) for s in loaded.strips] == [('bench_3', 3), ('bench_4', 4)]
    assert loaded.default_color == (255, 255, 255)


def test_a_machine_without_the_file_has_no_lights(tmp_path):
    assert load_settings(tmp_path / 'missing.toml') == (None, [])


def test_a_file_without_a_host_is_no_settings(tmp_path):
    loaded, problems = load_settings(write(tmp_path, 'secrets = "/x"\n'))
    assert loaded is None and problems


def test_bad_strips_are_skipped_and_said(tmp_path):
    text = '''host = "h"
secrets = "/x"
[[strips]]
id = "a"
output = 1
[[strips]]
id = "a"
output = 2
[[strips]]
id = "b"
output = 1
[[strips]]
id = "c"
output = 9
[[strips]]
output = 4
'''
    loaded, problems = load_settings(write(tmp_path, text))
    assert [s.id for s in loaded.strips] == ['a']
    assert len(problems) == 4


def test_a_bad_number_falls_back_and_says_so(tmp_path):
    text = 'host = "h"\nsecrets = "/x"\n[curve]\ngamma = 99\n[default]\nbrightness = "dim"\n'
    loaded, problems = load_settings(write(tmp_path, text))
    assert loaded.curve.gamma == 2.2 and loaded.default_brightness == 0.4
    # Named by section, so whoever edits the file in the enclosure finds them.
    assert 'curve.gamma: 99 is outside 0.5-4.0, using 2.2' in problems
    assert 'default.brightness: not a number, using 0.4' in problems


def test_the_secrets_path_expands_home(tmp_path):
    loaded, _ = load_settings(write(tmp_path, 'host = "h"\nsecrets = "~/s.yaml"\n'))
    assert loaded.secrets == Path.home() / 's.yaml'


# --- the curve and the colour -----------------------------------------------

def test_zero_and_full_brightness():
    assert plan.level(0.0, Curve()) == 0
    assert plan.level(1.0, Curve()) == 255
    assert plan.level(float('nan'), Curve()) == 0


def test_the_faintest_brightness_is_the_minimum_level_never_off():
    assert plan.level(0.01, Curve(min_level=1)) == 1
    assert plan.level(0.0001, Curve(min_level=6)) == 6


def test_the_curve_never_goes_down():
    levels = [plan.level(b / 100, Curve()) for b in range(101)]
    assert levels == sorted(levels)


def test_the_default_dim_white_is_near_the_firmware_power_up_white():
    # The firmware comes up at DMX 38 (strip.yaml); the station's default
    # should not jump far from it when it takes over.
    assert abs(plan.level(settings().default_brightness, Curve()) - 38) <= 6


def test_a_colour_is_sent_as_a_mix_with_the_brightest_channel_full():
    assert plan.led_color((255, 255, 255), 2.2) == (255, 255, 255)
    assert plan.led_color((0, 64, 0), 2.2) == (0, 255, 0)


def test_screen_orange_is_converted_to_light_not_sent_as_typed():
    r, g, b = plan.led_color((255, 128, 0), 2.2)
    assert r == 255 and b == 0 and 50 <= g <= 60   # a quarter, not half
    assert plan.led_color((255, 128, 0), 1.0) == (255, 128, 0)


def test_blink_interval_never_goes_under_half_a_second():
    assert plan.blink_interval(0.2) == plan.MIN_BLINK_INTERVAL_S == 0.5
    assert plan.blink_interval(-3) == 0.5
    assert plan.blink_interval(60) == 10.0
    assert plan.blink_interval(float('nan')) == 1.0
    assert plan.blink_interval('fast') == 1.0


# --- scene to targets --------------------------------------------------------

def test_every_configured_strip_gets_a_target_and_unnamed_ones_are_off():
    targets, problems = plan.targets([StripRequest('floor', (255, 0, 0), 1.0)], settings())
    assert problems == []
    assert targets == [StripTarget(1, on=False),
                       StripTarget(3, on=True, rgb=(255, 0, 0), level=255)]


def test_a_strip_this_machine_does_not_have_is_ignored_and_said():
    targets, problems = plan.targets([StripRequest('door_wall', (255, 0, 0), 1.0)],
                                     settings())
    assert all(not t.on for t in targets)
    assert problems == ['no strip "door_wall" here; ignored']


def test_black_or_zero_brightness_is_off():
    targets, _ = plan.targets([StripRequest('ceiling', (0, 0, 0), 1.0),
                               StripRequest('floor', (255, 255, 255), 0.0)], settings())
    assert [t.on for t in targets] == [False, False]


def test_a_too_fast_blink_in_a_scene_is_slowed_to_the_floor():
    targets, _ = plan.targets(
        [StripRequest('ceiling', (255, 0, 0), 1.0, blink=True, interval_s=0.1)], settings())
    assert targets[0].blink and targets[0].interval_s == 0.5


# --- targets to HTTP calls ---------------------------------------------------

def test_first_contact_sends_everything_blink_settings_before_blink():
    target = StripTarget(3, on=True, rgb=(255, 0, 0), level=200, blink=True,
                         interval_s=1.5, fade=True)
    assert plan.calls(target, None, 1.0) == [
        'number/Strip%203%20blink%20interval/set?value=1.5',
        'switch/Strip%203%20blink%20fade/turn_on',
        'light/Strip%203/turn_on?effect=None&r=255&g=0&b=0&brightness=200&transition=1',
        'switch/Strip%203%20blink/turn_on',
    ]


def test_nothing_is_sent_when_nothing_changed():
    target = StripTarget(3, on=True, rgb=(255, 0, 0), level=200)
    assert plan.calls(target, plan.sent_after(target, None), 1.0) == []


def test_a_colour_change_is_one_call():
    before = plan.sent_after(StripTarget(3, on=True, rgb=(255, 0, 0), level=200), None)
    after = StripTarget(3, on=True, rgb=(0, 0, 255), level=200)
    assert plan.calls(after, before, 0.5) == [
        'light/Strip%203/turn_on?effect=None&r=0&g=0&b=255&brightness=200&transition=0.5']


def test_turning_a_blinking_strip_off_stops_the_blink_and_keeps_its_settings():
    before = plan.sent_after(StripTarget(3, True, (255, 0, 0), 200, True, 2.0, True), None)
    off = StripTarget(3, on=False)
    assert plan.calls(off, before, 1.0) == ['light/Strip%203/turn_off?transition=1',
                                            'switch/Strip%203%20blink/turn_off']
    assert plan.calls(off, plan.sent_after(off, before), 1.0) == []


# --- keeping the strips in step ----------------------------------------------

class FakeEsp32:
    """Answers like the firmware: an uptime, and POSTs that are taken or not."""

    def __init__(self):
        self.up = 100.0
        self.answering = True
        self.refuse = set()
        self.refuse_once = set()
        self.posts = []

    def uptime(self):
        return self.up if self.answering else None

    def post(self, path):
        if not self.answering or path in self.refuse:
            return False
        if path in self.refuse_once:
            self.refuse_once.discard(path)
            return False
        self.posts.append(path)
        return True


@pytest.fixture
def esp32():
    return FakeEsp32()


@pytest.fixture
def lights(esp32):
    return Lights(settings(), esp32)


def red_floor():
    return [StripRequest('floor', (255, 0, 0), 1.0)]


def test_nothing_is_sent_until_a_scene_is_asked_for(lights, esp32):
    assert lights.step() == plan.ONLINE
    assert esp32.posts == []


def test_a_scene_goes_once_then_nothing_more(lights, esp32):
    lights.want(red_floor())
    assert lights.step() == plan.ONLINE
    first = list(esp32.posts)
    assert any('light/Strip%203/turn_on' in p for p in first)
    assert any('light/Strip%201/turn_off' in p for p in first)
    lights.step()
    assert esp32.posts == first


def test_a_restart_sends_the_whole_scene_again(lights, esp32):
    lights.want(red_floor())
    lights.step()
    sent = len(esp32.posts)
    esp32.up = 3.0   # it restarted, and is back at its power-up white
    lights.step()
    assert len(esp32.posts) == 2 * sent


def test_an_esp32_that_stops_answering_is_offline_and_healed_when_back(lights, esp32):
    lights.want(red_floor())
    lights.step()
    sent = len(esp32.posts)
    esp32.answering = False
    assert lights.step() == plan.ONLINE    # one miss is not gone
    assert lights.step() == plan.OFFLINE   # two in a row is
    esp32.answering = True
    assert lights.step() == plan.ONLINE
    assert len(esp32.posts) == 2 * sent   # nothing was assumed to have survived


def test_one_missed_check_changes_nothing(lights, esp32):
    lights.want(red_floor())
    lights.step()
    sent = len(esp32.posts)
    esp32.answering = False
    assert lights.step() == plan.ONLINE
    esp32.answering = True
    assert lights.step() == plan.ONLINE
    assert len(esp32.posts) == sent   # nothing resent: it never restarted


def test_after_its_plug_is_switched_a_missed_reply_is_offline_not_a_blip(lights, esp32):
    lights.want(red_floor())
    lights.step()
    sent = len(esp32.posts)
    lights.forget()                 # the node switched the plug
    esp32.answering = False         # the ESP32 is booting
    assert lights.step() == plan.OFFLINE
    esp32.answering = True
    assert lights.step() == plan.ONLINE
    assert len(esp32.posts) == 2 * sent   # everything again


def test_a_call_refused_once_is_retried_at_once(lights, esp32):
    lights.want(red_floor())
    esp32.refuse_once = {'switch/Strip%203%20blink/turn_off'}
    assert lights.step() == plan.ONLINE
    assert 'switch/Strip%203%20blink/turn_off' in esp32.posts


def test_a_refused_call_is_offline_and_tried_again_in_full(lights, esp32):
    lights.want(red_floor())
    refused = 'switch/Strip%203%20blink/turn_off'
    esp32.refuse = {refused}
    assert lights.step() == plan.OFFLINE
    esp32.refuse = set()
    assert lights.step() == plan.ONLINE
    assert refused in esp32.posts


def test_only_the_latest_scene_is_sent(lights, esp32):
    lights.want(red_floor())
    lights.want([StripRequest('floor', (0, 0, 255), 1.0)])
    lights.step()
    assert not any('r=255&g=0&b=0' in p for p in esp32.posts)
    assert any('r=0&g=0&b=255' in p for p in esp32.posts)


# --- the HTTP client, against a server that checks digest auth ---------------

REALM = 'esphome'
NONCE = 'abc123'
PASSWORD = 'right horse battery'


def _hash(text):
    return md5(text.encode()).hexdigest()


class _Handler(BaseHTTPRequestHandler):
    posts = []

    def log_message(self, *args):
        pass

    def _authorized(self):
        header = self.headers.get('Authorization', '')
        if not header.startswith('Digest '):
            return False
        f = {k: a or b for k, a, b in re.findall(r'(\w+)=(?:"([^"]*)"|([^,\s]*))', header[7:])}
        ha1 = _hash(f'admin:{REALM}:{PASSWORD}')
        ha2 = _hash(f'{self.command}:{f.get("uri")}')
        want = _hash(f'{ha1}:{f.get("nonce")}:{f.get("nc")}:{f.get("cnonce")}:'
                     f'{f.get("qop")}:{ha2}')
        return f.get('nonce') == NONCE and f.get('response') == want

    def _reply(self, code, body=b''):
        self.send_response(code)
        if code == 401:
            self.send_header('WWW-Authenticate', f'Digest realm="{REALM}", qop="auth", '
                                                  f'nonce="{NONCE}", algorithm=MD5')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self._authorized():
            return self._reply(401)
        if self.path == '/sensor/Uptime':
            return self._reply(200, json.dumps({'id': 'sensor/Uptime', 'value': 42.5}).encode())
        self._reply(404)

    def do_POST(self):
        if 'Content-Length' not in self.headers:
            return self._reply(411)   # what ESPHome does with a bare POST
        if not self._authorized():
            return self._reply(401)
        type(self).posts.append(self.path)
        self._reply(200)


@pytest.fixture
def server():
    _Handler.posts = []
    httpd = HTTPServer(('127.0.0.1', 0), _Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f'127.0.0.1:{httpd.server_address[1]}'
    httpd.shutdown()
    httpd.server_close()


def test_a_post_with_the_right_password_is_taken(server):
    assert Esp32(server, PASSWORD).post('light/Strip%203/turn_off')
    assert _Handler.posts == ['/light/Strip%203/turn_off']


def test_a_wrong_password_is_refused_not_raised(server):
    assert not Esp32(server, 'wrong').post('light/Strip%203/turn_off')
    assert _Handler.posts == []


def test_the_uptime_is_read(server):
    assert Esp32(server, PASSWORD).uptime() == 42.5


def test_an_esp32_that_is_not_there_is_none_not_an_exception():
    closed = HTTPServer(('127.0.0.1', 0), _Handler)
    port = closed.server_address[1]
    closed.server_close()
    esp32 = Esp32(f'127.0.0.1:{port}', PASSWORD, timeout_s=1.0)
    assert esp32.uptime() is None and not esp32.post('x')


@pytest.mark.parametrize('text, expected', [
    ('web_password: "abc def"\n', 'abc def'),
    ("web_password: 'q'\nota_password: x\n", 'q'),
    ('web_password: plain\n', 'plain'),
    ('ota_password: x\n', None),
    (': : :\n', None),
])
def test_the_web_password_is_read_from_esphome_secrets(tmp_path, text, expected):
    path = tmp_path / 'secrets.yaml'
    path.write_text(text, encoding='utf-8')
    assert read_web_password(path) == expected


def test_no_secrets_file_is_no_password(tmp_path):
    assert read_web_password(tmp_path / 'missing.yaml') is None


# --- the ROS side --------------------------------------------------------------

def test_the_scene_topic_is_latched_because_a_scene_is_state():
    from arm_station.lights.node import LATCHED
    assert LATCHED.durability == DurabilityPolicy.TRANSIENT_LOCAL
    assert LATCHED.reliability == ReliabilityPolicy.RELIABLE


def test_a_scene_message_becomes_requests():
    from arm_interfaces.msg import Blink, LightScene, StripLight
    from arm_station.lights.node import requests_from
    msg = LightScene(strips=[StripLight(strip='floor', red=255, green=10, blue=0,
                                        brightness=0.5,
                                        blink=Blink(enabled=True, interval_s=2.0, fade=True))])
    (request,) = requests_from(msg)
    assert request == StripRequest('floor', (255, 10, 0), 0.5, True, 2.0, True)
    assert math.isclose(request.brightness, 0.5)


def test_the_lights_entry_point_exists():
    text = (Path(__file__).resolve().parents[1] / 'setup.py').read_text(encoding='utf-8')
    assert "'lights = arm_station.lights.node:main'" in text


# --- the plug ------------------------------------------------------------------

from arm_station.lights.power import LightsPower, SWITCH_TRIES  # noqa: E402


class FakePlug:
    def __init__(self, on=False, readable=True, switch_works=True):
        self.on = on
        self.readable = readable
        self.switch_works = switch_works
        self.switches = []

    def is_on(self):
        return self.on if self.readable else None

    def switch(self, on):
        self.switches.append(on)
        if self.switch_works:
            self.on = on
        return self.switch_works


def power(plug):
    reports = []
    return LightsPower(plug, reports.append, log=lambda text: None), reports


def test_the_plug_is_in_the_settings_file(tmp_path):
    loaded, problems = load_settings(write(tmp_path, 'host = "h"\nsecrets = "/x"\nplug_node = 3\n'))
    assert loaded.plug_node == 3
    loaded, problems = load_settings(write(tmp_path, 'host = "h"\nsecrets = "/x"\nplug_node = "three"\n'))
    assert loaded.plug_node is None and any('plug_node' in p for p in problems)
    assert load_settings(EXAMPLE)[0].plug_node == 3


def test_at_start_a_plug_that_is_off_is_switched_on():
    plug = FakePlug(on=False)
    lights, reports = power(plug)
    assert lights.turn_on(only_if_off=True)
    assert plug.switches == [True] and reports == [plan.POWERING_ON]


def test_at_start_a_plug_that_is_on_is_left_alone():
    plug = FakePlug(on=True)
    lights, _ = power(plug)
    assert lights.turn_on(only_if_off=True) and plug.switches == []


def test_at_start_a_plug_that_cannot_be_read_is_not_switched():
    plug = FakePlug(readable=False)
    lights, _ = power(plug)
    assert not lights.turn_on(only_if_off=True) and plug.switches == []


def test_off_reports_working_then_off_as_shut_down_needs():
    plug = FakePlug(on=True)
    lights, reports = power(plug)
    assert lights.turn_off()
    assert reports == [plan.POWERING_OFF, plan.OFF] and lights.off


def test_a_plug_that_will_not_switch_off_is_tried_then_failed():
    plug = FakePlug(on=True, switch_works=False)
    lights, reports = power(plug)
    assert not lights.turn_off()
    assert plug.switches == [False] * SWITCH_TRIES
    assert reports == [plan.POWERING_OFF, plan.FAILED_OFF] and not lights.off


def test_on_after_off_drives_the_lights_again():
    plug = FakePlug(on=True)
    lights, _ = power(plug)
    lights.turn_off()
    assert lights.turn_on() and not lights.off


def test_the_power_request_is_never_latched():
    from arm_station.lights.node import REQUEST
    assert REQUEST.durability != DurabilityPolicy.TRANSIENT_LOCAL
