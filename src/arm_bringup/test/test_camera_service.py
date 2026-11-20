"""
The camera service: its watchdog policy, and the list it watches.

WHY THIS FILE EXISTS. Autostarting the cameras on the Pi means nobody is
watching the terminal when one fails, and the failure mode measured on that
board is the nastiest kind: gscam does not exit when its camera is missing, and
`ros2 launch` does not exit when one of its nodes dies. A supervisor watching
processes would call that healthy. So camera_watchdog.py watches for frames
instead, and the rule it applies is asymmetric on purpose - which makes it
exactly the kind of thing that needs a test rather than a comment.

It also holds camera_watchdog.py's parse of cameras.yaml against
cameras.launch.py's, the same two-way check test_camera_launch.py makes against
the station registry, so the watchdog can never end up watching for a camera
the launch file does not start (or missing one it does).

Nothing here starts a node, a graph or a camera: verdict() is a pure function
and the parsers are plain functions.
"""
import pathlib

import types

import pytest

HERE = pathlib.Path(__file__).resolve()
SRC = HERE.parents[2]                        # src/
WS = SRC.parent
LAUNCH = SRC / 'arm_bringup' / 'launch' / 'cameras.launch.py'
WATCHDOG = WS / 'scripts' / 'camera_watchdog.py'
RUN_CAMERAS = WS / 'scripts' / 'run_cameras.sh'
REAL_REGISTRY = SRC / 'arm_description' / 'config' / 'cameras' / 'cameras.yaml'

# Plain assertions, never pytest.skip - a wrong parents[N] that skipped would
# stand the whole file down silently. See test_camera_launch.py.
assert LAUNCH.is_file(), f'cameras.launch.py not found at {LAUNCH}'
assert WATCHDOG.is_file(), f'camera_watchdog.py not found at {WATCHDOG}'
assert RUN_CAMERAS.is_file(), f'run_cameras.sh not found at {RUN_CAMERAS}'
assert REAL_REGISTRY.is_file(), f'cameras.yaml not found at {REAL_REGISTRY}'


def _compile(path, name):
    """
    Compile a file from source, every time.

    NOT importlib.util.spec_from_file_location, which consults __pycache__ and
    has already handed this repo a STALE compile of a launch file rewritten
    inside one mtime tick. Reading the text costs nothing.
    """
    module = types.ModuleType(name)
    module.__file__ = str(path)
    code = compile(path.read_text(encoding='utf-8'), str(path), 'exec')
    exec(code, module.__dict__)  # noqa: S102 - our own file, read above
    return module


@pytest.fixture(scope='module')
def watchdog():
    return _compile(WATCHDOG, 'camera_watchdog')


@pytest.fixture(scope='module')
def launch():
    return _compile(LAUNCH, 'cameras_launch')


@pytest.fixture(autouse=True, scope='module')
def _the_first_camera_pi():
    """Run as the first camera Pi, whatever this shell's ros.env says (D-077)."""
    with pytest.MonkeyPatch.context() as patch:
        patch.delenv('ARM_CAMERA_HOST', raising=False)
        yield


# --- the two parsers agree --------------------------------------------------

def test_the_watchdog_and_the_launch_file_read_the_same_host_setting(watchdog, launch):
    assert watchdog.HOST_ENV == launch.HOST_ENV == 'ARM_CAMERA_HOST'
    assert watchdog.HOST_PI == launch.HOST_PI


@pytest.mark.parametrize('host, expected', [
    (None, ['first']), ('pi', ['first']), ('pi3', ['second'])])
def test_watchdog_and_launch_file_agree_on_each_camera_pi(
        watchdog, launch, tmp_path, monkeypatch, host, expected):
    """D-077: on the second Pi too, nothing is watched that is not started."""
    path = tmp_path / 'cameras.yaml'
    path.write_text(
        'cameras:\n'
        '  - id: first\n    source: usb\n    port_path: a\n'
        '  - id: second\n    source: usb\n    host: pi3\n    port_path: b\n'
        '  - id: arm\n    source: usb\n    host: jetson\n    port_path: c\n')
    if host is not None:
        monkeypatch.setenv(launch.HOST_ENV, host)
    started = [camera['id'] for camera in launch.usb_cameras(str(path))]
    assert started == expected
    assert watchdog.usb_camera_ids(str(path)) == started


def test_watchdog_watches_exactly_what_the_launch_file_starts(watchdog, launch):
    """The whole point of the two-way check: no camera in one list only."""
    started = [camera['id'] for camera in launch.usb_cameras(str(REAL_REGISTRY))]
    watched = watchdog.usb_camera_ids(str(REAL_REGISTRY))
    assert watched == started


def test_the_real_registry_has_usb_cameras_to_watch(watchdog):
    """
    A guard against the test above passing by both lists being empty.

    Two empty lists are equal, so without this the agreement test would stay
    green if cameras.yaml lost every usb camera.
    """
    assert watchdog.usb_camera_ids(str(REAL_REGISTRY))


def test_a_usb_camera_without_a_port_path_is_not_watched(watchdog, tmp_path):
    """
    A usb camera with no port_path is not watched.

    cameras.launch.py skips it, so watching for it would report a failure that
    is really a configuration the launch file already declined to act on.
    """
    registry = tmp_path / 'cameras.yaml'
    registry.write_text(
        'cameras:\n'
        '  - {id: good, source: usb, port_path: platform-x-video-index0}\n'
        '  - {id: nameless, source: usb, port_path: ""}\n'
        '  - {id: simulated, source: sim, port_path: ""}\n',
        encoding='utf-8')
    assert watchdog.usb_camera_ids(str(registry)) == ['good']


def test_the_info_topic_follows_the_contract(watchdog):
    """station-contracts.md section 5, and what the station subscribes to."""
    assert watchdog.info_topic('overhead') == '/cameras/overhead/camera_info'


# --- the restart policy -----------------------------------------------------

def test_a_publishing_camera_is_ok(watchdog):
    assert watchdog.verdict(last=100.0, now=101.0, started=0.0,
                            grace_s=45.0, stale_s=8.0) == watchdog.VERDICT_OK


def test_a_silent_camera_inside_its_grace_is_not_yet_a_failure(watchdog):
    """
    Silence inside the grace period is not yet a failure.

    A camera takes about 3 s to reach "Started stream." on this board, and a
    cold boot with two of them is slower. Calling that a failure would restart
    the stack forever, and never get far enough to succeed.
    """
    assert watchdog.verdict(last=None, now=10.0, started=0.0,
                            grace_s=45.0, stale_s=8.0) == watchdog.VERDICT_OK


def test_a_camera_that_never_publishes_is_NEVER_not_DEAD(watchdog):
    """
    The asymmetry, stated as a test.

    NEVER must not be DEAD: main() exits only on DEAD, so classifying a
    never-seen camera as dead would restart the whole stack every few seconds
    and take the WORKING cameras down with it - one dead tile becoming every
    tile flickering, on an exhibit, forever.
    """
    ruling = watchdog.verdict(last=None, now=50.0, started=0.0,
                              grace_s=45.0, stale_s=8.0)
    assert ruling == watchdog.VERDICT_NEVER
    assert ruling != watchdog.VERDICT_DEAD


def test_a_camera_that_stops_publishing_is_DEAD(watchdog):
    """
    A camera that published once and then went silent is DEAD.

    That is a USB reset, a yanked cable or a node that died - the transient
    kind, which a restart usually does fix.
    """
    assert watchdog.verdict(last=100.0, now=109.0, started=0.0,
                            grace_s=45.0, stale_s=8.0) == watchdog.VERDICT_DEAD


def test_stale_is_looser_than_the_station_calls_a_tile_stale(watchdog):
    """
    The watchdog is slower to act than the station's own liveness overlay.

    The station shows STANDBY after 1.5 s; this tears the whole stack down.
    The second is far more disruptive than the first, so it must be slower -
    otherwise every brief hiccup the GUI would ride out becomes a restart.
    """
    assert watchdog.DEFAULT_STALE_S > 1.5


def test_grace_outlasts_a_cold_start(watchdog):
    assert watchdog.DEFAULT_GRACE_S >= 30.0


def _ruling_on(watchdog, last, exit_on_never):
    """Run Watchdog.check on a stand-in, without a ROS graph."""
    import time

    class Logger:
        def info(self, _text):
            pass

        error = info

    now = time.monotonic()
    stand_in = types.SimpleNamespace(
        _grace_s=45.0, _stale_s=8.0, _started=now - 60.0,
        _last={'overhead': last}, _nagged={'overhead': 0.0},
        _exit_on_never=exit_on_never, dead=None,
        get_logger=Logger)
    keep_going = watchdog.Watchdog.check(stand_in)
    return keep_going, stand_in.dead


def test_watching_all_cameras_a_never_seen_one_does_not_exit(watchdog):
    """The asymmetry still holds when one watchdog watches every camera."""
    assert _ruling_on(watchdog, None, exit_on_never=False) == (True, None)


def test_watching_one_camera_a_never_seen_one_exits(watchdog):
    """
    With --camera, a camera that never publishes is retried too.

    The asymmetry protected the working cameras from a restart. Since
    2026-10-28 each camera has its own launch and watchdog, so an exit here
    retries that camera alone and there is nothing else to protect.
    """
    assert _ruling_on(watchdog, None, exit_on_never=True) == (False, 'overhead')


def test_watching_one_camera_a_stopped_one_exits(watchdog):
    import time
    stopped = time.monotonic() - 20.0
    assert _ruling_on(watchdog, stopped, exit_on_never=True) == (False, 'overhead')


# --- one camera per launch --------------------------------------------------

def test_the_launch_file_can_start_one_camera_alone(launch):
    cameras = launch.usb_cameras(str(REAL_REGISTRY))
    first = cameras[0]['id']
    assert [c['id'] for c in launch.only_camera(cameras, first)] == [first]


def test_an_unknown_camera_starts_nothing_rather_than_everything(launch):
    """A typo must not fall back to every camera, which is the old behaviour."""
    cameras = launch.usb_cameras(str(REAL_REGISTRY))
    assert launch.only_camera(cameras, 'no_such_camera') == []


def test_the_launch_file_declares_the_camera_argument(launch):
    names = [getattr(entity, 'name', None)
             for entity in launch.generate_launch_description().entities]
    assert 'camera' in names


def test_the_xml_wrapper_passes_the_camera_through():
    """run_cameras.sh calls camera.launch.xml, so the argument must reach the .py."""
    import xml.dom.minidom
    wrapper = SRC / 'arm_bringup' / 'launch' / 'camera.launch.xml'
    dom = xml.dom.minidom.parse(str(wrapper))
    declared = [a.getAttribute('name') for a in dom.getElementsByTagName('arg')
                if a.hasAttribute('default')]
    forwarded = [a.getAttribute('name') for a in dom.getElementsByTagName('arg')
                 if a.getAttribute('value') == '$(var camera)']
    assert 'camera' in declared
    assert forwarded == ['camera']


# --- the wrapper script -----------------------------------------------------

def test_run_cameras_waits_for_the_address_before_sourcing_station_env():
    """
    The address wait comes before station_env.sh is sourced.

    The order matters and the failure is invisible: station_env.sh applies the
    Fast DDS profile only if the wired address is up AT THE MOMENT IT IS
    SOURCED, and a node keeps whatever it started with. Sourced first, the
    profile is silently skipped and the video also goes over Wi-Fi, which is
    an error nowhere.
    """
    text = RUN_CAMERAS.read_text(encoding='utf-8')
    wait = text.index('\nwait_for_addresses\n')
    source = text.index('. "$STATION_ENV"')
    assert wait < source


def test_run_cameras_restarts_always_not_on_failure():
    """
    The unit restarts always, not only on failure.

    gscam can exit 0 having stopped producing frames, and the watchdog's own
    clean stop is a deliberate exit - so on-failure would leave the exhibit
    dark in exactly the cases this is here to cover.
    """
    text = RUN_CAMERAS.read_text(encoding='utf-8')
    assert 'Restart=always' in text
    assert 'Restart=on-failure' not in text


def test_the_unit_never_gives_up_restarting():
    """
    The unit never gives up restarting.

    Systemd's default is 5 starts in 10 s and then a PERMANENT stop. Here that
    would mean an exhibit which stays dark until a person happens to notice.
    """
    assert 'StartLimitIntervalSec=0' in RUN_CAMERAS.read_text(encoding='utf-8')


def test_the_unit_grants_the_video_group():
    """
    The service must not depend on who is sitting at the screen.

    /dev/video* is root:video 0660 and on a desktop install nobody is in the
    video group - access comes from an ACL systemd-logind grants to the active
    local seat, which at a login prompt is the user `gdm`. A service starting
    at boot is then denied, and gscam reports only that it could not
    initialize its stream. Measured on the Pi 2026-09-29.
    """
    assert 'SupplementaryGroups=video' in RUN_CAMERAS.read_text(encoding='utf-8')


def test_run_cameras_runs_one_launch_and_one_watchdog_per_camera():
    """
    Each camera has its own launch and watchdog, so one stopping stops only it.

    The old script ran every camera in one launch and exited when any one
    stopped, so switching one camera off at the hub blacked out every tile
    (2026-10-28).
    """
    text = RUN_CAMERAS.read_text(encoding='utf-8')
    assert 'camera.launch.xml source:=usb camera:="$id"' in text
    assert '"$WATCHDOG" --camera "$id"' in text
    assert 'camera_loop "$id" "$device" < /dev/null &' in text


def test_run_cameras_does_not_wait_for_every_camera_before_starting_any():
    """A camera missing at start used to hold every other camera back."""
    text = RUN_CAMERAS.read_text(encoding='utf-8')
    assert 'wait_for_devices' not in text
    assert 'missing after' not in text


def test_run_cameras_stops_a_camera_by_its_process_group():
    """
    SIGTERM to a backgrounded `ros2 launch` ends it without stopping its node.

    mycobot-teleop-investigation.md lesson 33. Signalling the launch alone
    leaves the old gscam holding the camera when the next round starts it.
    Rehearsed 2026-10-28 with a stand-in launch: a copy signalling the PID
    instead of the group left the old driver running.
    """
    text = RUN_CAMERAS.read_text(encoding='utf-8')
    assert 'set -m' in text
    assert 'kill -TERM -- "-$launch_pid"' in text
    assert 'kill -KILL -- "-$launch_pid"' in text


def test_run_cameras_takes_the_picture_size_from_ros_env():
    """
    The size is per-machine config, so trying another is a ros.env edit.

    Unset, the launch default applies. Both must be whole numbers, or neither
    is passed: a half-set or mistyped size must not reach the driver's caps.
    """
    text = RUN_CAMERAS.read_text(encoding='utf-8')
    assert 'image_width:=$ARM_CAMERA_WIDTH image_height:=$ARM_CAMERA_HEIGHT' in text
    assert '=~ ^[1-9][0-9]*$' in text
    assert 'camera:="$id" $SIZE_ARGS' in text


def test_the_watchdog_keeps_its_own_signal_handlers():
    """
    rclpy's handlers would shut the context down under spin_once.

    That raised ExternalShutdownException into the journal at every stop of
    the service, and exited 1 for a deliberate stop (2026-10-28, measured on
    the OptiPlex against the previous version).
    """
    assert 'signal_handler_options=SignalHandlerOptions.NO' in \
        WATCHDOG.read_text(encoding='utf-8')


def test_run_cameras_checks_the_devices_are_openable_not_merely_present():
    """
    Present and openable are different, and gscam's error does not say which.

    The same path works by hand from a logged-in session and fails from a
    service, so the check has to be for readability rather than existence.
    """
    text = RUN_CAMERAS.read_text(encoding='utf-8')
    assert '-r "$device"' in text
    assert '-w "$device"' in text
    assert 'usermod -aG video' in text
