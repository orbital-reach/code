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


# --- the two parsers agree --------------------------------------------------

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
