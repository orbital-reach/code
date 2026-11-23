"""
Station Lite packaged: lite/packaging's spec builds a folder that runs with no Python of its own.

The selftest (station_lite/app.py, STATION_LITE_SELFTEST) is what a person
runs on a Windows laptop (docs/station-lite.md s7, step 4): Lite starts, Q is
held for a second as a child would, and one line says how it went. It is
run here from source every time, and, when STATION_LITE_PYINSTALLER names a
PyInstaller (built in a venv of its own: the spec says which), from the
package the spec builds, in a scratch folder:

    STATION_LITE_PYINSTALLER=<venv>/bin/pyinstaller python3 -m pytest lite/tests/test_package.py

What the package must show: that it is the package running (`frozen`),
with Lite's stand-ins and no ROS, that the key flew the arm, that every
file of lite/data went in, and that what the spec leaves out (OpenCV,
Gazebo's transport) is not there.
"""

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

LITE = Path(__file__).resolve().parents[1]
SPEC = LITE / 'packaging' / 'station_lite.spec'
PYINSTALLER = os.environ.get('STATION_LITE_PYINSTALLER')
MARK = 'STATION_LITE_SELFTEST '
LEFT_OUT = ('cv2', 'opencv', 'libgz', 'gz/transport', '_rclpy_pybind11', 'librcl.')


def selftest(command, home: Path) -> dict:
    """Run `command` with the selftest on, in a home of its own; its one line, read."""
    lite_home = home / 'lite'
    lite_home.mkdir(parents=True)
    env = {'HOME': str(home), 'PATH': '/usr/bin:/bin', 'QT_QPA_PLATFORM': 'offscreen',
           'STATION_LITE_HOME': str(lite_home), 'SDL_AUDIODRIVER': 'dummy',
           'STATION_LITE_SELFTEST': '30'}
    done = subprocess.run(command, capture_output=True, stdin=subprocess.DEVNULL, text=True,
                          timeout=90, env=env)
    lines = [ln for ln in done.stdout.splitlines() if ln.startswith(MARK)]
    assert done.returncode == 0 and len(lines) == 1, (done.returncode, done.stdout[-2000:],
                                                      done.stderr[-3000:])
    return json.loads(lines[0][len(MARK):])


def flew(report: dict) -> None:
    assert report['ready'] and report['key'] == 'q' and report['active'], report
    assert report['mode'] == 'HEAD', report
    assert report['moved_rad'] > 0.05, report
    assert report['joints'] == 12 and len(report['twin_cameras']) == 6, report
    assert report['utf8_mode'] == 1, report


def test_the_selftest_flies_the_arm_from_source(tmp_path):
    report = selftest([sys.executable, str(LITE / 'run_lite.py')], tmp_path / 'home')
    flew(report)
    assert report['frozen'] is False
    assert os.path.join('lite', 'standins') in report['rclpy']


def test_with_no_stdout_or_stderr_the_log_and_the_line_go_to_lites_folder(tmp_path):
    """As the windowed package has them on Windows: both None (app.keep_a_log)."""
    home = tmp_path / 'home'
    lite_home = home / 'lite'
    env = {'HOME': str(home), 'PATH': '/usr/bin:/bin', 'QT_QPA_PLATFORM': 'offscreen',
           'STATION_LITE_HOME': str(lite_home), 'SDL_AUDIODRIVER': 'dummy',
           'STATION_LITE_SELFTEST': '30'}
    windowed = ('import runpy, sys; sys.stdout = sys.stderr = None; '
                f'sys.argv = [{str(LITE / "run_lite.py")!r}]; '
                'runpy.run_path(sys.argv[0], run_name="__main__")')
    done = subprocess.run([sys.executable, '-c', windowed], capture_output=True,
                          stdin=subprocess.DEVNULL, text=True, timeout=90, env=env)
    assert done.returncode == 0, done.stderr[-3000:]
    assert done.stdout == '', done.stdout[-2000:]
    flew(json.loads((lite_home / 'selftest.json').read_text(encoding='utf-8')))
    log = (lite_home / 'lite.log').read_text(encoding='utf-8')
    assert '[INFO]' in log and MARK in log, log[-2000:]


@pytest.fixture(scope='module')
def package(tmp_path_factory):
    if not PYINSTALLER:
        pytest.skip('STATION_LITE_PYINSTALLER names no PyInstaller')
    if not sys.platform.startswith('linux'):
        pytest.skip('the selftest runs the package as Linux names it')
    out = tmp_path_factory.mktemp('package')
    done = subprocess.run(
        [PYINSTALLER, '--noconfirm', '--log-level', 'WARN', '--workpath', str(out / 'build'),
         '--distpath', str(out / 'dist'), str(SPEC)],
        capture_output=True, text=True, timeout=600,
        env={'HOME': os.environ.get('HOME', str(out)), 'PATH': '/usr/bin:/bin'})
    assert done.returncode == 0, done.stderr[-3000:]
    folder = out / 'dist' / 'StationLite'
    return folder, selftest([str(folder / 'StationLite')], out / 'home')


def test_the_package_flies_the_arm_on_its_own_stand_ins(package):
    folder, report = package
    flew(report)
    assert report['frozen'] is True
    for module in ('rclpy', 'PyKDL'):
        assert Path(report[module]).is_relative_to(folder), (module, report[module])


def test_the_package_carries_all_of_lites_data(package):
    folder, _ = package
    data = LITE / 'data'
    wanted = {p.relative_to(data) for p in data.rglob('*') if p.is_file()}
    carried = {p.relative_to(folder / '_internal' / 'data')
               for p in (folder / '_internal' / 'data').rglob('*') if p.is_file()}
    assert wanted and not wanted - carried, sorted(wanted - carried)[:10]


def test_the_package_leaves_out_opencv_gazebo_and_ros(package):
    folder, report = package
    found = [str(p.relative_to(folder)) for p in folder.rglob('*')
             if any(part in str(p.relative_to(folder)) for part in LEFT_OUT)]
    assert found == [], found[:10]
    # The one thing OpenCV did for Lite: SAVE TAG AS says so, in the station's words.
    assert 'cv2' in report['save_tag'], report['save_tag']
