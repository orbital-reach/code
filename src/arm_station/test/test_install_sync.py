"""install_sync.py: the icon builds the workspace when src/ has changed.

The icon runs install/, which is half live: every Python package is an
egg-link and every CMake package's launch, config and URDF file a symlink,
so an edit reaches it at once and a NEW file, node or package only once its
package is built. A feature that edits a live file to name a new one stopped
the icon that way again and again (the script's docstring lists the times).
run_station.sh now calls install_sync.py before it sources install/.

Every test here builds a throwaway workspace in tmp_path and puts a fake
`colcon` first on PATH, which notes each call and makes the install it
would have made. Nothing here runs the real colcon or touches ~/arm_ws.
"""

import importlib.util
import os
from pathlib import Path
import re
import subprocess
import sys
import time

WS_ROOT = Path(__file__).resolve().parents[3]
SYNC = WS_ROOT / 'scripts' / 'install_sync.py'
LAUNCHER = WS_ROOT / 'scripts' / 'run_station.sh'

FAKE_COLCON = """#!/bin/sh
echo "$PWD $*" >> "$FAKE_COLCON_LOG"
if [ -n "${FAKE_COLCON_SLEEP:-}" ]; then sleep "$FAKE_COLCON_SLEEP"; fi
if [ -n "${FAKE_COLCON_TOUCH:-}" ]; then echo changed >> "$FAKE_COLCON_TOUCH"; fi
if [ -n "${FAKE_COLCON_FAIL:-}" ]; then echo "Failed   <<< pkg_a" >&2; exit 3; fi
mkdir -p install/pkg_a
touch install/setup.bash
"""


def _load():
    spec = importlib.util.spec_from_file_location('install_sync', SYNC)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


sync_module = _load()


def make_ws(tmp_path):
    """A workspace of one package, pkg_a, never built."""
    ws = tmp_path / 'ws'
    pkg = ws / 'src' / 'pkg_a'
    (pkg / 'pkg_a').mkdir(parents=True)
    (pkg / 'package.xml').write_text('<package>\n  <name>pkg_a</name>\n</package>\n')
    (pkg / 'pkg_a' / '__init__.py').write_text('')
    (pkg / 'launch').mkdir()
    (pkg / 'launch' / 'robot.launch.xml').write_text('<launch/>\n')
    return ws


def run_sync(tmp_path, ws, *args, **fake):
    """install_sync.py on ws, with the fake colcon first on PATH."""
    bin_dir = tmp_path / 'bin'
    if not bin_dir.is_dir():
        bin_dir.mkdir()
        colcon = bin_dir / 'colcon'
        colcon.write_text(FAKE_COLCON)
        colcon.chmod(0o755)
    env = {'HOME': str(tmp_path), 'PATH': f'{bin_dir}:/usr/bin:/bin',
           'FAKE_COLCON_LOG': str(tmp_path / 'colcon.log')}
    env.update({f'FAKE_COLCON_{k.upper()}': str(v) for k, v in fake.items()})
    return subprocess.run([sys.executable, str(SYNC), *args, str(ws)], env=env,
                          capture_output=True, text=True, timeout=60)


def builds(tmp_path):
    """The colcon calls so far, one line each: '<cwd> <args>'."""
    log = tmp_path / 'colcon.log'
    return log.read_text().splitlines() if log.is_file() else []


# --- the fingerprint ---------------------------------------------------------

def test_a_new_file_changes_the_fingerprint(tmp_path):
    """THE case: a launch file names a new file, which is not installed."""
    ws = make_ws(tmp_path)
    before = sync_module.fingerprint(ws / 'src')
    (ws / 'src' / 'pkg_a' / 'launch' / 'real_floor.yaml').write_text('a: 1\n')
    assert sync_module.fingerprint(ws / 'src') != before


def test_an_edit_changes_the_fingerprint(tmp_path):
    ws = make_ws(tmp_path)
    before = sync_module.fingerprint(ws / 'src')
    (ws / 'src' / 'pkg_a' / 'package.xml').write_text(
        '<package>\n  <name>pkg_a</name>\n  <depend>x</depend>\n</package>\n')
    assert sync_module.fingerprint(ws / 'src') != before


def test_the_executable_bit_changes_the_fingerprint(tmp_path):
    ws = make_ws(tmp_path)
    before = sync_module.fingerprint(ws / 'src')
    (ws / 'src' / 'pkg_a' / 'launch' / 'robot.launch.xml').chmod(0o755)
    assert sync_module.fingerprint(ws / 'src') != before


def test_a_removed_file_changes_the_fingerprint(tmp_path):
    ws = make_ws(tmp_path)
    before = sync_module.fingerprint(ws / 'src')
    (ws / 'src' / 'pkg_a' / 'launch' / 'robot.launch.xml').unlink()
    assert sync_module.fingerprint(ws / 'src') != before


def test_what_the_tools_write_does_not_change_the_fingerprint(tmp_path):
    """Running the tests must not cost the operator a build."""
    ws = make_ws(tmp_path)
    before = sync_module.fingerprint(ws / 'src')
    pkg = ws / 'src' / 'pkg_a'
    for folder in ('pkg_a/__pycache__', '.pytest_cache/v', 'pkg_a.egg-info'):
        (pkg / folder).mkdir(parents=True)
        (pkg / folder / 'f').write_text('x')
    (pkg / 'pkg_a' / 'stray.pyc').write_bytes(b'\0')
    assert sync_module.fingerprint(ws / 'src') == before


# --- building ------------------------------------------------------------------

def test_the_first_start_builds_the_whole_workspace_in_symlink_mode(tmp_path):
    """Every package, no --packages-select: picking one missed the new file."""
    ws = make_ws(tmp_path)
    done = run_sync(tmp_path, ws)
    assert done.returncode == 0, done.stderr
    assert builds(tmp_path) == [f'{ws} build --symlink-install']
    assert 'building the workspace first' in done.stdout


def test_an_unchanged_src_builds_nothing(tmp_path):
    ws = make_ws(tmp_path)
    run_sync(tmp_path, ws)
    done = run_sync(tmp_path, ws)
    assert done.returncode == 0, done.stderr
    assert len(builds(tmp_path)) == 1
    assert done.stdout == ''


def test_a_new_file_is_built_before_the_station_starts(tmp_path):
    ws = make_ws(tmp_path)
    run_sync(tmp_path, ws)
    (ws / 'src' / 'pkg_a' / 'launch' / 'real_floor.yaml').write_text('a: 1\n')
    done = run_sync(tmp_path, ws)
    assert done.returncode == 0, done.stderr
    assert len(builds(tmp_path)) == 2
    assert 'src/ has changed since the station last built it' in done.stdout


def test_a_failed_build_is_said_and_tried_again_next_start(tmp_path):
    ws = make_ws(tmp_path)
    done = run_sync(tmp_path, ws, fail=1)
    assert done.returncode == 1
    assert 'the build FAILED (exit 3)' in done.stderr
    assert not (ws / sync_module.STAMP).exists()
    done = run_sync(tmp_path, ws)
    assert done.returncode == 0, done.stderr
    assert len(builds(tmp_path)) == 2


def test_a_package_missing_from_install_is_built_though_src_is_unchanged(tmp_path):
    """A stamp says what was built, not what is still there."""
    ws = make_ws(tmp_path)
    run_sync(tmp_path, ws)
    (ws / 'install' / 'pkg_a').rmdir()
    done = run_sync(tmp_path, ws)
    assert 'not installed: pkg_a' in done.stdout
    assert len(builds(tmp_path)) == 2


def test_a_file_changed_during_the_build_is_built_by_the_next_start(tmp_path):
    """The fingerprint saved is the one taken BEFORE the build."""
    ws = make_ws(tmp_path)
    touched = ws / 'src' / 'pkg_a' / 'pkg_a' / '__init__.py'
    run_sync(tmp_path, ws, touch=touched)
    done = run_sync(tmp_path, ws)
    assert len(builds(tmp_path)) == 2, done.stdout


def test_two_starts_at_once_build_once(tmp_path):
    """A double click: the second waits on the lock, then finds nothing to do."""
    ws = make_ws(tmp_path)
    run_sync(tmp_path, ws, sleep=0)       # makes bin/, then forget that build
    (tmp_path / 'colcon.log').unlink()
    (ws / 'src' / 'pkg_a' / 'launch' / 'real_floor.yaml').write_text('a: 1\n')
    env = {'HOME': str(tmp_path), 'PATH': f'{tmp_path / "bin"}:/usr/bin:/bin',
           'FAKE_COLCON_LOG': str(tmp_path / 'colcon.log'), 'FAKE_COLCON_SLEEP': '2'}
    procs = [subprocess.Popen([sys.executable, str(SYNC), str(ws)], env=env,
                              stdout=subprocess.PIPE, text=True)]
    time.sleep(0.5)
    procs.append(subprocess.Popen([sys.executable, str(SYNC), str(ws)], env=env,
                                  stdout=subprocess.PIPE, text=True))
    outs = [p.communicate(timeout=30)[0] for p in procs]
    assert [p.returncode for p in procs] == [0, 0]
    assert len(builds(tmp_path)) == 1
    assert 'waiting for another build' in outs[1]


def test_check_says_a_build_is_due_and_builds_nothing(tmp_path):
    ws = make_ws(tmp_path)
    done = run_sync(tmp_path, ws, '--check')
    assert done.returncode == 0
    assert done.stdout.startswith('build due (')
    assert builds(tmp_path) == []
    run_sync(tmp_path, ws)
    done = run_sync(tmp_path, ws, '--check')
    assert done.stdout.strip() == 'up to date with src/'


def test_the_stamp_is_not_under_install():
    """Nothing the station writes goes under install/ (station-contracts.md)."""
    assert sync_module.STAMP.parts[0] == 'build'
    assert sync_module.LOCK.parts[0] == 'build'


# --- run_station.sh calls it -----------------------------------------------------

def _statement(text, pattern):
    """Where the one line matching pattern starts: the statement, not a comment."""
    found = [m.start() for m in re.finditer(pattern, text, re.M)]
    assert len(found) == 1, (pattern, found)
    return found[0]


def test_the_icon_syncs_after_sourcing_ros_and_before_sourcing_install():
    text = LAUNCHER.read_text(encoding='utf-8')
    ros = _statement(text, r'^source "\$ROS_DISTRO_SETUP"$')
    sync = _statement(text, r'^  python3 "\$SCRIPT_DIR/install_sync\.py" "\$WS_ROOT" \|\| true$')
    install = _statement(text, r'^source "\$WS_ROOT/install/setup\.bash"$')
    assert ros < sync < install


def test_the_check_never_builds():
    """--check starts nothing; the build sits under `if CHECK_ONLY is 0`."""
    text = LAUNCHER.read_text(encoding='utf-8')
    sync = _statement(text, r'^  python3 "\$SCRIPT_DIR/install_sync\.py" "\$WS_ROOT" \|\| true$')
    guard = text.rfind('\nif ', 0, sync)
    assert text[guard:sync].startswith('\nif [ "$CHECK_ONLY" -eq 0 ]; then\n'), text[guard:sync]


def test_the_sync_script_is_executable():
    assert os.access(SYNC, os.X_OK)


# --- each package in its own install mode ---------------------------------------

def add_package(ws, name, deps=(), installed=None):
    """A package under src/, installed as 'copy', 'symlink' or not at all."""
    pkg = ws / 'src' / name
    pkg.mkdir(parents=True)
    lines = ''.join(f'  <depend>{d}</depend>\n' for d in deps)
    xml = pkg / 'package.xml'
    xml.write_text(f'<package>\n  <name>{name}</name>\n{lines}</package>\n')
    if installed:
        share = ws / 'install' / name / 'share' / name
        share.mkdir(parents=True)
        if installed == 'symlink':
            (share / 'package.xml').symlink_to(xml)
        else:
            (share / 'package.xml').write_text(xml.read_text())
        (ws / 'install' / 'setup.bash').touch()
    return pkg


COPY = '--cmake-args -DAMENT_CMAKE_SYMLINK_INSTALL=OFF'


def test_each_package_is_built_in_the_mode_it_is_installed_in(tmp_path):
    """The station host's shape: copies between symlinked CMake packages.

    Its first version built everything with --symlink-install, and
    arm_interfaces, installed as a copy, failed: `failed to create
    symbolic link ... existing path cannot be removed: Is a directory`.
    The copies are built with symlinks OFF, since a failed symlink
    configure leaves it on in the CMake cache. Three calls, not four:
    starting from the copies would split them around desc.
    """
    ws = tmp_path / 'ws'
    add_package(ws, 'desc', installed='symlink')
    add_package(ws, 'iface', installed='copy')
    add_package(ws, 'teleop', ['desc', 'iface', 'rclpy'], installed='copy')
    add_package(ws, 'bringup', ['teleop'], installed='symlink')
    done = run_sync(tmp_path, ws)
    assert done.returncode == 0, done.stderr
    assert builds(tmp_path) == [
        f'{ws} build --symlink-install --packages-select desc',
        f'{ws} build --packages-select iface teleop {COPY}',
        f'{ws} build --symlink-install --packages-select bringup',
    ]


def test_a_package_not_yet_installed_is_built_with_symlinks(tmp_path):
    ws = tmp_path / 'ws'
    add_package(ws, 'iface', installed='copy')
    add_package(ws, 'newpkg', ['iface'])
    done = run_sync(tmp_path, ws)
    assert done.returncode == 0, done.stderr
    assert builds(tmp_path) == [
        f'{ws} build --packages-select iface {COPY}',
        f'{ws} build --symlink-install --packages-select newpkg',
    ]


def test_a_workspace_of_symlinks_is_one_whole_build(tmp_path):
    ws = tmp_path / 'ws'
    add_package(ws, 'desc', installed='symlink')
    add_package(ws, 'teleop', ['desc'], installed='symlink')
    done = run_sync(tmp_path, ws)
    assert done.returncode == 0, done.stderr
    assert builds(tmp_path) == [f'{ws} build --symlink-install']


def test_a_failed_call_stops_the_calls_after_it(tmp_path):
    ws = tmp_path / 'ws'
    add_package(ws, 'desc', installed='symlink')
    add_package(ws, 'iface', ['desc'], installed='copy')
    done = run_sync(tmp_path, ws, fail=1)
    assert done.returncode == 1
    assert 'the build FAILED (exit 3)' in done.stderr
    assert builds(tmp_path) == [f'{ws} build --symlink-install --packages-select desc']
    assert not (ws / sync_module.STAMP).exists()
