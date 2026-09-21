"""The desktop launcher, and the environment it has to build for itself.

`station-contracts.md` section 7 names this file as what holds the launcher
up: the `.desktop` `Exec` path must exist.

The reason it needs a test at all is worth stating plainly. **A desktop icon
does not read `~/.bashrc`.** Nothing is sourced for it - no `ROS_DISTRO`, no
`AMENT_PREFIX_PATH`, no workspace overlay - so `run_station.sh` has to
establish all of that itself, from absolute paths. Run from a developer's
terminal it will always appear to work, because the shell has already done
the job for it. That is precisely how this bug class shipped here once:
`bootstrap.sh` ran rosdep before sourcing ROS, and the dev box's `~/.bashrc`
hid it until the first real Pi.

So the important test below runs the script under `env -i`, with nothing but
`HOME` and a minimal `PATH` - which is as close to the icon's environment as
a test can get.
"""

import os
from pathlib import Path
import re
import shutil
import subprocess

import pytest

WS_ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = WS_ROOT / 'scripts'
LAUNCHER = SCRIPTS / 'run_station.sh'
TEMPLATE = SCRIPTS / 'arm-station.desktop.in'

# As close to a desktop icon's environment as a test can get: no ROS_DISTRO,
# no AMENT_PREFIX_PATH, no PYTHONPATH, no shell rc files.
BARE_ENV = {'HOME': os.environ.get('HOME', '/root'), 'PATH': '/usr/bin:/bin'}


def run_bare(*args, timeout=120):
    return subprocess.run(
        ['bash', str(LAUNCHER), *args],
        env=BARE_ENV, capture_output=True, text=True, timeout=timeout)


# --- the files ship --------------------------------------------------------

def test_the_launcher_script_ships():
    assert LAUNCHER.is_file()
    assert os.access(LAUNCHER, os.X_OK), 'run_station.sh is not executable'


def test_the_desktop_template_ships():
    assert TEMPLATE.is_file()


def test_the_launcher_is_valid_shell():
    done = subprocess.run(['bash', '-n', str(LAUNCHER)],
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stderr


# --- the .desktop template -------------------------------------------------

@pytest.fixture(scope='module')
def template():
    return TEMPLATE.read_text(encoding='utf-8')


def test_the_template_is_a_desktop_entry(template):
    assert template.lstrip().startswith('[Desktop Entry]')
    for key in ('Type=', 'Name=', 'Exec='):
        assert re.search(rf'^{key}', template, re.M), key


def test_the_exec_line_points_at_the_launcher(template):
    """The contract's own assertion: the Exec path must exist."""
    exec_line = re.search(r'^Exec=(.+)$', template, re.M).group(1)
    assert '@WS_ROOT@' in exec_line, 'the template must be substituted, not hardcoded'
    resolved = Path(exec_line.replace('@WS_ROOT@', str(WS_ROOT)))
    assert resolved.is_file(), f'{resolved} does not exist'
    assert os.access(resolved, os.X_OK)


def test_the_exec_path_is_absolute_once_substituted(template):
    """A .desktop has no working directory; a relative Exec does nothing."""
    exec_line = re.search(r'^Exec=(.+)$', template, re.M).group(1)
    assert Path(exec_line.replace('@WS_ROOT@', str(WS_ROOT))).is_absolute()


def test_it_opens_a_terminal(template):
    """An exhibit that fails needs to say why to whoever is standing there."""
    assert re.search(r'^Terminal=true', template, re.M)


def test_only_one_main_category(template):
    """Two main categories put the app in the menu twice."""
    line = re.search(r'^Categories=(.+)$', template, re.M).group(1)
    main = {'AudioVideo', 'Audio', 'Video', 'Development', 'Education',
            'Game', 'Graphics', 'Network', 'Office', 'Science', 'Settings',
            'System', 'Utility'}
    assert len(set(line.split(';')) & main) == 1, line


# --- installing it ---------------------------------------------------------

def test_installing_writes_a_substituted_file(tmp_path):
    env = dict(BARE_ENV, XDG_DATA_HOME=str(tmp_path))
    done = subprocess.run(['bash', str(LAUNCHER), '--install-launcher'],
                          env=env, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr

    written = tmp_path / 'applications' / 'arm-station.desktop'
    assert written.is_file(), done.stdout + done.stderr
    body = written.read_text(encoding='utf-8')
    assert '@WS_ROOT@' not in body, 'the placeholder was never substituted'

    exec_line = re.search(r'^Exec=(.+)$', body, re.M).group(1)
    assert Path(exec_line).is_file()


@pytest.mark.skipif(shutil.which('desktop-file-validate') is None,
                    reason='desktop-file-validate is not installed')
def test_the_installed_file_passes_the_freedesktop_validator(tmp_path):
    env = dict(BARE_ENV, XDG_DATA_HOME=str(tmp_path))
    subprocess.run(['bash', str(LAUNCHER), '--install-launcher'],
                   env=env, capture_output=True, timeout=120, check=True)
    written = tmp_path / 'applications' / 'arm-station.desktop'
    done = subprocess.run(['desktop-file-validate', str(written)],
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr


# --- the environment the icon does NOT provide ----------------------------

def test_the_launcher_builds_its_own_environment_from_nothing():
    """THE test in this file. `env -i` is the icon's environment.

    If this passes only when run from a normal terminal, it is testing the
    developer's shell rather than the launcher.
    """
    done = run_bare('--check')
    assert done.returncode == 0, (
        f'--check failed under a stripped environment:\n'
        f'stdout: {done.stdout}\nstderr: {done.stderr}')
    assert 'both sourced' in done.stdout


def test_the_check_finds_ros_without_any_help():
    done = run_bare('--check')
    assert '/opt/ros/' in done.stdout, done.stdout


def test_the_check_finds_this_workspaces_overlay():
    """Sourcing ROS alone is not enough - the overlay carries arm_station."""
    done = run_bare('--check')
    assert 'MISSING' not in done.stdout, done.stdout
    assert 'arm_station' in done.stdout


def test_a_missing_display_is_a_warning_not_a_failure():
    """Over SSH there is no display, and --check must still be usable."""
    done = run_bare('--check')
    assert done.returncode == 0
    assert 'WAYLAND_DISPLAY' in done.stderr or 'display' in done.stdout


def test_an_unknown_argument_is_refused():
    done = run_bare('--frobnicate')
    assert done.returncode != 0


def test_help_works_with_nothing_sourced():
    done = run_bare('--help')
    assert done.returncode == 0
    assert 'run_station.sh' in done.stdout


# --- the icon an operator actually clicks ---------------------------------

def test_installing_also_puts_an_icon_on_the_desktop(tmp_path):
    """The menu entry is what a search finds; this is what is just there.

    Runs with HOME pointed at a temp directory, so it exercises the real
    code path without touching the developer's actual desktop.
    """
    home = tmp_path / 'home'
    (home / 'Desktop').mkdir(parents=True)
    env = dict(BARE_ENV, HOME=str(home))

    done = subprocess.run(['bash', str(LAUNCHER), '--install-launcher'],
                          env=env, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr

    icon = home / 'Desktop' / 'arm-station.desktop'
    assert icon.is_file(), done.stdout + done.stderr
    assert os.access(icon, os.X_OK), 'GNOME will not run a non-executable launcher'
    assert '@WS_ROOT@' not in icon.read_text(encoding='utf-8')


def test_no_desktop_folder_is_not_a_failure(tmp_path):
    """A headless Pi has no ~/Desktop. The menu entry still installs."""
    home = tmp_path / 'home'
    home.mkdir()
    env = dict(BARE_ENV, HOME=str(home))

    done = subprocess.run(['bash', str(LAUNCHER), '--install-launcher'],
                          env=env, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    assert (home / '.local' / 'share' / 'applications'
            / 'arm-station.desktop').is_file()


def test_the_desktop_icon_and_the_menu_entry_are_the_same_file(tmp_path):
    home = tmp_path / 'home'
    (home / 'Desktop').mkdir(parents=True)
    env = dict(BARE_ENV, HOME=str(home))
    subprocess.run(['bash', str(LAUNCHER), '--install-launcher'],
                   env=env, capture_output=True, timeout=120, check=True)

    menu = (home / '.local' / 'share' / 'applications' / 'arm-station.desktop')
    icon = home / 'Desktop' / 'arm-station.desktop'
    assert menu.read_text(encoding='utf-8') == icon.read_text(encoding='utf-8')


# --- the icon, checked with the renderer that actually draws it -----------

ICON = SCRIPTS / 'arm-station.svg'


def test_the_icon_ships():
    assert ICON.is_file()


def test_the_template_points_at_the_drawn_icon(template):
    icon_line = re.search(r'^Icon=(.+)$', template, re.M).group(1)
    assert '@WS_ROOT@' in icon_line, 'a theme name can silently fall back to a generic icon'
    assert Path(icon_line.replace('@WS_ROOT@', str(WS_ROOT))).is_file()


def test_gdk_pixbuf_can_actually_draw_the_icon():
    """THE icon test. GNOME draws icons with gdk-pixbuf, not with Qt.

    This shipped broken once: the SVG had a long rationale comment above the
    `<svg>` tag, which pushed the tag past gdk-pixbuf's format-SNIFFING
    window. The file was well-formed XML, librsvg was installed, and QtSvg
    rendered it perfectly - while the desktop showed a blank page icon and
    said only "Couldn't recognize the image file format".

    So this asserts with gdk-pixbuf specifically. Checking with Qt is what
    hid the bug in the first place.
    """
    gi = pytest.importorskip('gi')
    gi.require_version('GdkPixbuf', '2.0')
    from gi.repository import GdkPixbuf

    for size in (256, 48, 24):
        pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_size(str(ICON), size, size)
        assert pixbuf.get_width() == size, f'{size}px failed'


def test_the_svg_tag_is_near_the_top_of_the_file():
    """The root cause, asserted directly so the reason survives.

    A comment block above `<svg>` is the easy way to reintroduce this, and
    the symptom (a blank page icon) points nowhere near the cause.
    """
    head = ICON.read_bytes()[:256]
    assert b'<svg' in head, (
        '<svg must appear in the first 256 bytes - gdk-pixbuf sniffs the '
        'file header to choose a loader')
