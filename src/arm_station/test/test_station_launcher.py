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
import pty
import re
import select
import shutil
import signal
import subprocess
import time

import pytest

WS_ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = WS_ROOT / 'scripts'
LAUNCHER = SCRIPTS / 'run_station.sh'
ARM_STACK = SCRIPTS / 'arm_stack.sh'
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
    # HOME too, not only XDG_DATA_HOME: the installer also copies the icon to
    # $HOME/Desktop, and with the real HOME a run from a worktree pointed the
    # operator's own icon at the worktree (2026-11-30).
    env = dict(BARE_ENV, HOME=str(tmp_path), XDG_DATA_HOME=str(tmp_path))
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
    # HOME too, not only XDG_DATA_HOME: the installer also copies the icon to
    # $HOME/Desktop, and with the real HOME a run from a worktree pointed the
    # operator's own icon at the worktree (2026-11-30).
    env = dict(BARE_ENV, HOME=str(tmp_path), XDG_DATA_HOME=str(tmp_path))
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


def test_the_check_says_whether_install_is_behind_src():
    """And only says it: install_sync.py builds on a start, never on --check."""
    done = run_bare('--check')
    line = re.search(r'^    install         : (.+)$', done.stdout, re.M)
    assert line, done.stdout + done.stderr
    assert line.group(1) == 'up to date with src/' or line.group(1).startswith('build due ('), line


# --- a start that fails keeps its window open --------------------------------
#
# The icon's terminal closes the moment run_station.sh exits (GNOME Terminal's
# "When command exits: close", the default, and orbitalreach-latitude's), so a
# start that failed took its reason with it, and the icon looked as if it did
# nothing. hold_window() keeps the window until Enter.

def on_a_terminal(argv, env, answer_after=1.0, timeout=20):
    """Run argv on a pty, as the icon's terminal does: (exit status, output, held).

    held means it printed the Enter prompt and was still waiting answer_after
    seconds later; it is then sent Enter. `setsid --ctty` as in
    reaps_when_its_terminal_closes below, for the same reason.
    """
    master, slave = pty.openpty()
    proc = subprocess.Popen(['setsid', '--ctty', *argv], env=env,
                            stdin=slave, stdout=slave, stderr=slave)
    os.close(slave)
    out, held = b'', False
    deadline = time.monotonic() + timeout
    try:
        while time.monotonic() < deadline and proc.poll() is None:
            ready, _, _ = select.select([master], [], [], 0.1)
            if ready:
                try:
                    out += os.read(master, 4096)
                except OSError:
                    break
            if b'Press Enter' in out and not held:
                time.sleep(answer_after)
                held = proc.poll() is None
                os.write(master, b'\n')
        proc.wait(timeout=10)
        # What it wrote after the last read, or the not-held checks would
        # pass on output they never saw.
        while select.select([master], [], [], 0.2)[0]:
            try:
                chunk = os.read(master, 4096)
            except OSError:
                break
            if not chunk:
                break
            out += chunk
        return proc.returncode, out.decode(errors='replace'), held
    finally:
        os.close(master)
        if proc.poll() is None:
            proc.kill()
            proc.wait()


NO_ROS = dict(BARE_ENV, ROS_DISTRO_SETUP='/nonexistent/setup.bash')


def test_a_failed_start_holds_its_window_until_enter():
    rc, out, held = on_a_terminal(['bash', str(LAUNCHER)], NO_ROS)
    assert held, out
    assert rc == 1
    assert '/nonexistent/setup.bash not found' in out
    assert 'The station did not start (exit 1)' in out


def test_without_a_terminal_a_failed_start_is_not_held():
    """Tests and scripts have no terminal: they must never wait on Enter."""
    done = subprocess.run(['bash', str(LAUNCHER)], env=NO_ROS, stdin=subprocess.DEVNULL,
                          capture_output=True, text=True, timeout=20)
    assert done.returncode == 1
    assert 'Press Enter' not in done.stderr


def test_the_check_is_never_held():
    rc, out, held = on_a_terminal(['bash', str(LAUNCHER), '--check'], NO_ROS)
    assert rc == 1
    assert not held and 'Press Enter' not in out, out


def cleanup_on_a_terminal(tmp_path, body):
    """run_station.sh's cleanup() with nothing to reap, then body, on a pty."""
    text = LAUNCHER.read_text(encoding='utf-8')
    parts = [re.search(rf'^{name}\(\) \{{$.*?^\}}$', text, re.M | re.S).group(0)
             for name in ('end_splash', 'hold_window', 'cleanup')]
    (tmp_path / 'kill_sim.sh').write_text('#!/bin/sh\n')
    (tmp_path / 'kill_sim.sh').chmod(0o755)
    script = tmp_path / 'session.sh'
    script.write_text('\n'.join([
        'set -eu', f'SCRIPT_DIR="{tmp_path}"', 'CHECK_ONLY=0',
        'stop_stack() { :; }', 'stop_relay() { :; }', *parts,
        re.search(r'^trap cleanup .*$', text, re.M).group(0), body, '']))
    return on_a_terminal(['bash', str(script)], BARE_ENV)


def test_a_station_that_crashes_as_it_opens_holds_its_window(tmp_path):
    rc, out, held = cleanup_on_a_terminal(tmp_path, 'STATION_STARTED=$SECONDS\nexit 1')
    assert held and rc == 1, out


def test_a_long_session_that_ends_badly_closes_as_before(tmp_path):
    """Only a start is held: after a minute, a non-zero end closes the window."""
    rc, out, held = cleanup_on_a_terminal(tmp_path, 'STATION_STARTED=$((SECONDS - 120))\nexit 1')
    assert rc == 1
    assert not held and 'Press Enter' not in out, out


def test_a_clean_close_is_never_held(tmp_path):
    rc, out, held = cleanup_on_a_terminal(tmp_path, 'STATION_STARTED=$SECONDS\nexit 0')
    assert rc == 0
    assert not held and 'Press Enter' not in out, out


# --- the ROS graph the icon joins ------------------------------------------
#
# The domain id lived only in ~/.bashrc, which the icon never reads, so the
# icon's station came up on domain 0 while every terminal on the machine was
# on another graph. Both now read ~/.config/arm_station/ros.env, through
# scripts/station_env.sh.

STATION_ENV = SCRIPTS / 'station_env.sh'


def bare_env_with_home(tmp_path, ros_env=None, **extra):
    """BARE_ENV with HOME in tmp_path, holding this ros.env if one is given."""
    home = tmp_path / 'home'
    config = home / '.config' / 'arm_station'
    config.mkdir(parents=True)
    if ros_env is not None:
        (config / 'ros.env').write_text(ros_env, encoding='utf-8')
    return dict(BARE_ENV, HOME=str(home), **extra)


def check_with(env):
    return subprocess.run(['bash', str(LAUNCHER), '--check'], env=env,
                          capture_output=True, text=True, timeout=120)


def sourced(env, then):
    """Source station_env.sh the way ~/.bashrc does, then run `then`."""
    return subprocess.run(['bash', '-c', f'set -eu; . "{STATION_ENV}"; {then}'],
                          env=env, capture_output=True, text=True, timeout=30)


def test_the_icon_gets_this_machines_domain(tmp_path):
    """THE domain test, under env -i: the icon's environment."""
    done = check_with(bare_env_with_home(tmp_path, 'ROS_DOMAIN_ID=73\n'))
    assert done.returncode == 0, done.stderr
    assert re.search(r'^\s*ros domain\s*: 73$', done.stdout, re.M), done.stdout
    assert 'ROS_DOMAIN_ID' not in done.stderr


def test_a_domain_already_in_the_environment_wins(tmp_path):
    """So `ROS_DOMAIN_ID=42 scripts/run_station.sh` means what it says."""
    env = bare_env_with_home(tmp_path, 'ROS_DOMAIN_ID=73\n', ROS_DOMAIN_ID='5')
    done = check_with(env)
    assert re.search(r'^\s*ros domain\s*: 5$', done.stdout, re.M), done.stdout


def test_no_domain_is_a_warning_not_a_failure(tmp_path):
    """A fresh machine has no ros.env. Say so loudly, and still start."""
    done = check_with(bare_env_with_home(tmp_path))
    assert done.returncode == 0, done.stderr
    assert 'no ROS_DOMAIN_ID' in done.stderr
    assert '(missing)' in done.stdout


# --- the kernel's room for the camera Pi's pictures ------------------------
#
# docs/camera-pipeline.md s9, 2026-11-30: the kernel's default 4 MB for
# putting IP fragments back together filled, and the corner cameras reached
# the station at under 1 fps. --check says what the machine has.
# ARM_IPFRAG_FILE stands in for /proc/sys/net/ipv4/ipfrag_high_thresh, so
# both answers are tried on any machine.

IPFRAG_LINE = re.compile(r'^\s*ip fragments\s*: (.*)$', re.M)


def check_with_ipfrag(tmp_path, value):
    """--check, reading `value` as the kernel's ipfrag_high_thresh."""
    proc_file = tmp_path / 'ipfrag_high_thresh'
    proc_file.write_text(f'{value}\n', encoding='utf-8')
    return check_with(bare_env_with_home(tmp_path, ARM_IPFRAG_FILE=str(proc_file)))


def test_the_check_reads_the_kernels_own_fragment_setting():
    """With no stand-in, the value printed is the one /proc holds."""
    real = Path('/proc/sys/net/ipv4/ipfrag_high_thresh').read_text().strip()
    done = run_bare('--check')
    line = IPFRAG_LINE.search(done.stdout)
    assert line, done.stdout
    assert line.group(1).startswith(f'ipfrag_high_thresh {real}'), (real, line.group(1))


def test_room_enough_for_the_camera_fragments_is_reported_plainly(tmp_path):
    done = check_with_ipfrag(tmp_path, 33554432)
    assert done.returncode == 0, done.stderr
    line = IPFRAG_LINE.search(done.stdout)
    assert line, done.stdout
    assert line.group(1) == 'ipfrag_high_thresh 33554432', line.group(1)


def test_the_kernels_default_is_called_too_small_and_still_starts(tmp_path):
    """4194304, the kernel's default, is what filled on 2026-11-30."""
    done = check_with_ipfrag(tmp_path, 4194304)
    assert done.returncode == 0, done.stderr
    line = IPFRAG_LINE.search(done.stdout)
    assert line, done.stdout
    assert line.group(1).startswith('ipfrag_high_thresh 4194304, UNDER the 33554432'), line.group(1)
    assert 'camera-pipeline.md s9' in line.group(1), line.group(1)


def test_an_unreadable_fragment_setting_is_not_a_failure(tmp_path):
    env = bare_env_with_home(tmp_path, ARM_IPFRAG_FILE=str(tmp_path / 'absent'))
    done = check_with(env)
    assert done.returncode == 0, done.stderr
    line = IPFRAG_LINE.search(done.stdout)
    assert line, done.stdout
    assert line.group(1).startswith('unknown'), line.group(1)


def test_sourcing_it_is_silent_and_exports(tmp_path):
    """~/.bashrc sources this, so it must be silent and must export.

    And survive set -eu, which a careful caller may well have on.
    """
    env = bare_env_with_home(tmp_path, 'ROS_DOMAIN_ID=73\n')
    done = sourced(env, """bash -c 'echo "$ROS_DOMAIN_ID"'""")
    assert done.returncode == 0, done.stderr
    assert (done.stdout, done.stderr) == ('73\n', '')


def test_only_well_formed_lines_become_variables(tmp_path):
    """The file is read, never sourced, so no line of it can run."""
    env = bare_env_with_home(tmp_path, (
        '# which graph\n\nROS_DOMAIN_ID=73\n'
        'echo pwned\n1BAD=x\nBAD KEY=x\nLAST=no final newline'))
    lines = sourced(env, 'env').stdout.splitlines()
    assert 'ROS_DOMAIN_ID=73' in lines
    assert 'LAST=no final newline' in lines
    assert 'pwned' not in lines
    assert not [line for line in lines if line.startswith(('1BAD=', 'BAD KEY='))]



# --- the DDS profile that keeps ROS on the wired link ---------------------
#
# A whitelist naming an address the machine does not have kills even local
# discovery, so station_env.sh applies ARM_DDS_PROFILE only while every
# address in it is up. See its header, and docs/camera-pipeline.md.

def dds_profile(path, *addresses):
    listed = ''.join(f'<address>{a}</address>' for a in addresses)
    path.write_text(f'<dds><interfaceWhiteList>{listed}</interfaceWhiteList></dds>',
                    encoding='utf-8')
    return path


def an_address_this_machine_has():
    done = subprocess.run(['hostname', '-I'], capture_output=True, text=True)
    ipv4 = [a for a in done.stdout.split() if '.' in a]
    if not ipv4:
        pytest.skip('this machine has no non-loopback IPv4 address')
    return ipv4[0]


def profile_after_sourcing(env):
    done = sourced(env, 'echo "${FASTRTPS_DEFAULT_PROFILES_FILE:-none}"')
    assert done.returncode == 0, done.stderr
    assert done.stderr == ''
    return done.stdout.strip()


def test_the_profile_applies_while_its_address_is_up(tmp_path):
    profile = dds_profile(tmp_path / 'fastdds.xml', an_address_this_machine_has())
    env = bare_env_with_home(tmp_path, f'ARM_DDS_PROFILE={profile}\n')
    assert profile_after_sourcing(env) == str(profile)


def test_no_address_no_profile(tmp_path):
    """Cable out: ROS must still work locally, so the profile is left off."""
    profile = dds_profile(tmp_path / 'fastdds.xml', '192.0.2.1')
    env = bare_env_with_home(tmp_path, f'ARM_DDS_PROFILE={profile}\n')
    assert profile_after_sourcing(env) == 'none'


def test_every_address_must_be_up(tmp_path):
    profile = dds_profile(tmp_path / 'fastdds.xml',
                          an_address_this_machine_has(), '192.0.2.1')
    env = bare_env_with_home(tmp_path, f'ARM_DDS_PROFILE={profile}\n')
    assert profile_after_sourcing(env) == 'none'


def test_a_profile_already_in_the_environment_wins(tmp_path):
    profile = dds_profile(tmp_path / 'fastdds.xml', an_address_this_machine_has())
    env = bare_env_with_home(tmp_path, f'ARM_DDS_PROFILE={profile}\n',
                             FASTRTPS_DEFAULT_PROFILES_FILE='/elsewhere.xml')
    assert profile_after_sourcing(env) == '/elsewhere.xml'


def test_the_profile_path_may_start_with_a_tilde(tmp_path):
    env = bare_env_with_home(tmp_path, 'ARM_DDS_PROFILE=~/.config/arm_station/fastdds.xml\n')
    profile = dds_profile(Path(env['HOME']) / '.config' / 'arm_station' / 'fastdds.xml',
                          an_address_this_machine_has())
    assert profile_after_sourcing(env) == str(profile)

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


# --- teardown: nothing outlives the session --------------------------------
#
# The launcher's whole teardown is kill_sim.sh, run from a trap. Both halves
# have failed on the station host: the reaper did not know the station's own
# processes, and closing the terminal window could kill the trap partway
# through, leaving the stack running with nobody left to stop it.

LIB_SIM_PROCS = SCRIPTS / 'lib_sim_procs.sh'

# Stands in for kill_sim.sh, slow enough to be caught mid-run. The real one
# needs ~0.1 s just to reach its first kill, then allows 5 s more.
SLOW_REAPER = '#!/usr/bin/env bash\nsleep 1\ntouch "$(dirname "$0")/reaped"\n'

# Stands in for the GUI, which rclpy makes deaf to SIGINT and SIGTERM. SIGHUP
# still kills it.
GUI_STAND_IN = ("python3 -c 'import signal, time; "
                'signal.signal(signal.SIGINT, signal.SIG_IGN); '
                "signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(60)'")


def reaper_matches():
    """The PIDs kill_sim.sh would reap right now. Lists them; kills nothing."""
    done = subprocess.run(
        ['bash', '-c', f'source "{LIB_SIM_PROCS}"; '
                       'sim_find_procs "$SIM_ALL_EXES" "$SIM_ALL_PY"'],
        capture_output=True, text=True, check=True)
    return {int(pid) for pid in done.stdout.split()}


def reaps_when_its_terminal_closes(launcher_text, workdir, gap=0.05):
    """Close a pty on the launcher's own cleanup(), as GNOME Terminal would.

    Runs run_station.sh's cleanup() and trap under a pty, closes the pty the
    way a terminal window closes, and says whether the reaper finished. VTE's
    terminate_child() sends SIGHUP to the process group; then the pty master
    closes and the kernel sends the session leader a second SIGHUP.
    """
    cleanup = re.search(r'^cleanup\(\) \{$.*?^\}$', launcher_text, re.M | re.S)
    trap = re.search(r'^trap cleanup .*$', launcher_text, re.M)
    hold = re.search(r'^hold_window\(\) \{$.*?^\}$', launcher_text, re.M | re.S)
    end_splash = re.search(r'^end_splash\(\) \{$.*?^\}$', launcher_text, re.M | re.S)
    assert cleanup and trap and hold and end_splash, (
        'run_station.sh has lost its cleanup(), its trap, hold_window() or end_splash()')

    reaper = workdir / 'kill_sim.sh'
    reaper.write_text(SLOW_REAPER)
    reaper.chmod(0o755)
    session = workdir / 'session.sh'
    session.write_text('\n'.join([
        '#!/usr/bin/env bash', 'set -eu', f'SCRIPT_DIR="{workdir}"', 'CHECK_ONLY=0',
        end_splash.group(0), hold.group(0), cleanup.group(0), trap.group(0), GUI_STAND_IN,
        '']))
    session.chmod(0o755)

    # `setsid --ctty` makes the pty the new session's controlling terminal, as
    # a terminal emulator does, without a Python-level fork: pytest is
    # multi-threaded by now, and pty.fork() there can deadlock the child.
    master, slave = pty.openpty()
    session_leader = subprocess.Popen(['setsid', '--ctty', str(session)],
                                      stdin=slave, stdout=slave, stderr=slave)
    os.close(slave)
    pid = session_leader.pid
    try:
        time.sleep(1.0)                  # up, and waiting on the "GUI"
        os.killpg(pid, signal.SIGHUP)    # the window's close button...
        time.sleep(gap)
        os.close(master)                 # ...and the tty going with it
        master = None
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if (workdir / 'reaped').exists():
                return True
            time.sleep(0.1)
        return False
    finally:
        if master is not None:
            os.close(master)
        try:
            os.killpg(pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        session_leader.wait()


@pytest.mark.parametrize('executable',
                         ['station', 'station_supervisor', 'camera_pi_power',
                          'arm_power', 'screen_tool', 'lights', 'sound',
                          'panel_speaker'])
def test_the_reaper_knows_the_stations_own_processes(tmp_path, executable):
    """kill_sim.sh has to find these by name, because a PID will not do.

    `ros2 run` starts each node as a CHILD of the PID the launcher holds, and
    the node outlives that wrapper's kill. That is how a station_supervisor
    from one session was still running in the next.
    """
    # Laid out like the real install, so its argv looks like the real node's.
    node_path = (tmp_path / 'install' / 'arm_station' / 'lib' / 'arm_station'
                 / executable)
    node_path.parent.mkdir(parents=True)
    node_path.write_text('import time\ntime.sleep(60)\n')

    node = subprocess.Popen(['python3', str(node_path)])
    try:
        assert node.pid in reaper_matches()
    finally:
        node.kill()
        node.wait()


TWIN_LAUNCH = WS_ROOT / 'src' / 'arm_gazebo' / 'launch' / 'twin.launch.xml'
TWIN_PROGRAMS = re.findall(r'pkg="arm_gazebo" exec="(\w+\.py)"', TWIN_LAUNCH.read_text())


def test_the_twin_starts_the_programs_the_reaper_is_tested_on():
    assert {'twin_follower.py', 'twin_scene.py', 'sim_objects.py',
            'sim_view_objects.py'} <= set(TWIN_PROGRAMS), TWIN_PROGRAMS


@pytest.mark.parametrize('program', TWIN_PROGRAMS)
def test_the_reaper_knows_every_program_of_the_twin(tmp_path, program):
    """
    A station that dies cannot stop its twin, so kill_sim.sh has to.

    On 2026-11-30 the kernel killed an out-of-memory station, and
    twin_scene.py, sim_objects.py and sim_view_objects.py, which the reaper
    did not know, ran on with no parent, to double up with the next twin.
    """
    node_path = tmp_path / 'install' / 'arm_gazebo' / 'lib' / 'arm_gazebo' / program
    node_path.parent.mkdir(parents=True)
    node_path.write_text('import time\ntime.sleep(60)\n')
    node = subprocess.Popen(['python3', str(node_path), '--ros-args', '-r', '__node:=x'])
    try:
        assert node.pid in reaper_matches()
    finally:
        node.kill()
        node.wait()


def test_the_reaper_knows_the_tag_detectors(tmp_path):
    """run_station.sh starts one per camera with `ros2 run` (D-052), the same trap."""
    node_path = tmp_path / 'install' / 'arm_vision' / 'lib' / 'arm_vision' / 'tag_detector'
    node_path.parent.mkdir(parents=True)
    node_path.write_text('import time\ntime.sleep(60)\n')
    node = subprocess.Popen(['python3', str(node_path)])
    try:
        assert node.pid in reaper_matches()
    finally:
        node.kill()
        node.wait()


def test_the_reaper_knows_the_flashlight_driver(tmp_path):
    """run_station.sh starts it with `ros2 run` too (D-056), from arm_hardware."""
    node_path = (tmp_path / 'install' / 'arm_hardware' / 'lib' / 'arm_hardware'
                 / 'flashlight_driver')
    node_path.parent.mkdir(parents=True)
    node_path.write_text('import time\ntime.sleep(60)\n')
    node = subprocess.Popen(['python3', str(node_path)])
    try:
        assert node.pid in reaper_matches()
    finally:
        node.kill()
        node.wait()


def test_the_reaper_knows_the_jetson_cameras(tmp_path):
    """
    run_station.sh starts it with `ros2 run` too (D-071), from arm_hardware.

    Left running after the station closed, it would go on streaming two
    cameras from the arm's Jetson to nobody.
    """
    node_path = (tmp_path / 'install' / 'arm_hardware' / 'lib' / 'arm_hardware'
                 / 'jetson_cameras')
    node_path.parent.mkdir(parents=True)
    node_path.write_text('import time\ntime.sleep(60)\n')
    node = subprocess.Popen(['python3', str(node_path)])
    try:
        assert node.pid in reaper_matches()
    finally:
        node.kill()
        node.wait()


def test_the_station_starts_the_jetson_cameras_with_the_arms_host():
    text = LAUNCHER.read_text()
    assert 'ros2 run arm_hardware jetson_cameras --ros-args' in text
    assert '-p host:="$MYCOBOT_HOST"' in text


def test_the_reaper_knows_the_tag_localiser(tmp_path):
    """run_station.sh starts it with `ros2 run` too (D-053)."""
    node_path = tmp_path / 'install' / 'arm_vision' / 'lib' / 'arm_vision' / 'tag_objects'
    node_path.parent.mkdir(parents=True)
    node_path.write_text('import time\ntime.sleep(60)\n')
    node = subprocess.Popen(['python3', str(node_path)])
    try:
        assert node.pid in reaper_matches()
    finally:
        node.kill()
        node.wait()


def test_the_station_starts_the_tag_localiser_with_the_detectors_cameras():
    text = (SCRIPTS / 'run_station.sh').read_text()
    assert 'ros2 run arm_vision tag_objects --ros-args -p cameras:="$TAG_CAMERAS"' in text


def test_closing_the_terminal_window_still_reaps(tmp_path):
    """THE teardown test. Closing the window is how a session usually ends.

    It sends two SIGHUPs. When the second landed while kill_sim.sh was
    starting, it killed the launcher's shell, whose exit as session leader
    took kill_sim.sh down too, and the stack ran on with nothing left to stop
    it. Seen on the station host 2026-09-28, and reproduced against the real
    script: 50 ms between the two SIGHUPs left the stack running.
    """
    launcher = LAUNCHER.read_text(encoding='utf-8')
    assert reaps_when_its_terminal_closes(launcher, tmp_path), (
        'the reaper was killed before it finished - cleanup() must hold off '
        'INT/TERM/HUP until kill_sim.sh is done')


# --- the real arm ----------------------------------------------------------
#
# ARM_HARDWARE in ros.env picks the arm per machine, like the domain. With
# mycobot, run_station.sh starts the arm's relay over ssh before the stack and
# stops it after. Nothing below reaches the arm: --check only reports it, and
# the addresses are from RFC 5737's unroutable block.

ROBOT_LAUNCH = WS_ROOT / 'src' / 'arm_bringup' / 'launch' / 'robot.launch.xml'


def fake_ssh_env(tmp_path, ros_env, **extra):
    """bare_env_with_home, with an ssh first on PATH that leaves a mark."""
    env = bare_env_with_home(tmp_path, ros_env, **extra)
    bin_dir = tmp_path / 'bin'
    bin_dir.mkdir()
    ssh = bin_dir / 'ssh'
    ssh.write_text(f'#!/bin/sh\ntouch "{tmp_path}/ssh-was-run"\nexit 1\n')
    ssh.chmod(0o755)
    env['PATH'] = f'{bin_dir}:{env["PATH"]}'
    return env


def test_no_arm_line_means_mock(tmp_path):
    """A machine with no ARM_HARDWARE runs the exhibit exactly as before."""
    done = check_with(bare_env_with_home(tmp_path, 'ROS_DOMAIN_ID=73\n'))
    assert done.returncode == 0, done.stderr
    assert re.search(r'^\s*arm\s*: mock$', done.stdout, re.M), done.stdout


def test_the_check_names_the_arm_and_contacts_nothing(tmp_path):
    """--check starts nothing and reaches nothing, the arm included."""
    env = fake_ssh_env(tmp_path, 'ARM_HARDWARE=mycobot\nMYCOBOT_HOST=192.0.2.1\n')
    done = check_with(env)
    assert done.returncode == 0, done.stderr
    assert re.search(r'^\s*arm\s*: mycobot at 192\.0\.2\.1:9000', done.stdout,
                     re.M), done.stdout
    assert not (tmp_path / 'ssh-was-run').exists(), '--check ran ssh'


def test_the_environment_can_leave_the_arm_out_for_a_session(tmp_path):
    """`ARM_HARDWARE=mock scripts/run_station.sh` when the arm is away."""
    env = bare_env_with_home(tmp_path, 'ARM_HARDWARE=mycobot\nMYCOBOT_HOST=192.0.2.1\n',
                             ARM_HARDWARE='mock')
    done = check_with(env)
    assert re.search(r'^\s*arm\s*: mock$', done.stdout, re.M), done.stdout


def test_an_arm_this_script_does_not_know_is_refused(tmp_path):
    """A typo must stop the exhibit, not quietly fall back to mock."""
    done = check_with(bare_env_with_home(tmp_path, 'ARM_HARDWARE=mycobt\n'))
    assert done.returncode != 0
    assert 'not an arm this script knows' in done.stderr


def test_the_real_arm_needs_its_address(tmp_path):
    """Without MYCOBOT_HOST there is nowhere to start the relay."""
    done = check_with(bare_env_with_home(tmp_path, 'ARM_HARDWARE=mycobot\n'))
    assert done.returncode != 0
    assert 'MYCOBOT_HOST' in done.stderr


def test_the_plugin_is_the_one_the_launch_file_recognises():
    """
    One knob selects the backend, and it has to match byte for byte.

    robot.launch.xml derives real_arm by comparing hardware_plugin against
    one literal. A launcher passing anything else would start the mock path
    with the arm's relay running beside it, and nothing would say so.
    """
    launch = ROBOT_LAUNCH.read_text(encoding='utf-8')
    literal = re.search(r'<let name="real_arm"\s+value="\$\(equals \$\(var '
                        r'hardware_plugin\) ([^)]+)\)"', launch).group(1)
    assert f'hardware_plugin:={literal}' in ARM_STACK.read_text(encoding='utf-8')


def test_the_relay_is_stopped_after_the_stack():
    """
    The bridge restores the arm's refresh mode THROUGH the relay on its way
    out, so teardown must stop the stack first and the relay second.
    """
    launcher = LAUNCHER.read_text(encoding='utf-8')
    cleanup = re.search(r'^cleanup\(\) \{$.*?^\}$', launcher, re.M | re.S).group(0)
    # The CALL, not the name: cleanup()'s comments mention kill_sim.sh above
    # it, and matching those let a reversed order pass on 2026-10-01.
    call = '"$SCRIPT_DIR/kill_sim.sh"'
    assert cleanup.count(call) == 1
    assert cleanup.count('\n  stop_stack ') == 1
    assert cleanup.count('\n  stop_relay\n') == 1
    assert (cleanup.index('\n  stop_stack ') < cleanup.index(call)
            < cleanup.index('\n  stop_relay\n'))


@pytest.mark.parametrize('executable', ['mycobot_bridge', 'mycobot_state_bridge'])
def test_the_reaper_knows_the_arm_bridges(tmp_path, executable):
    """
    An orphaned bridge holds the arm's single-client relay.

    On 2026-10-01 one did, and nine launches failed behind it in three
    different-looking ways (docs/mycobot-teleop-investigation.md).
    """
    node_path = (tmp_path / 'install' / 'arm_hardware' / 'lib' / 'arm_hardware'
                 / executable)
    node_path.parent.mkdir(parents=True)
    node_path.write_text('import time\ntime.sleep(60)\n')
    node = subprocess.Popen(['python3', str(node_path)])
    try:
        assert node.pid in reaper_matches()
    finally:
        node.kill()
        node.wait()


# The exhibit has to run with the arm unplugged. start_arm() is lifted out of
# arm_stack.sh, which run_station.sh sources, and run against a fake ssh.

def arm_functions(stack_text):
    """arm_stack.sh's arm start-up, as text that runs on its own."""
    parts = [re.search(r'^arm_state_file\(\) \{.*\}$', stack_text, re.M).group(0),
             re.search(r'^ARM_SSH=\(.*\)$', stack_text, re.M).group(0)]
    for name in ('relay_listening', 'arm_fallback', 'start_arm'):
        parts.append(re.search(rf'^{name}\(\) \{{$.*?^\}}$', stack_text,
                               re.M | re.S).group(0))
    return '\n'.join(parts)


def start_arm_with(tmp_path, fake_ssh):
    """Run start_arm() with this ssh first on PATH."""
    bin_dir = tmp_path / 'bin'
    bin_dir.mkdir()
    ssh = bin_dir / 'ssh'
    ssh.write_text('#!/bin/sh\nfor last; do :; done\n' + fake_ssh)
    ssh.chmod(0o755)
    (tmp_path / 'jetson_relay.py').write_text('')
    script = '\n'.join([
        'set -eu', f'SCRIPT_DIR="{tmp_path}"', 'MYCOBOT_HOST=192.0.2.1',
        'ARM_HARDWARE=mycobot', 'ROBOT_ARGS=(hardware_plugin:=x)',
        arm_functions(ARM_STACK.read_text(encoding='utf-8')),
        'start_arm',
        'echo "RESULT $ARM_HARDWARE ${#ROBOT_ARGS[@]} ${RELAY_PID:-none}"'])
    env = dict(BARE_ENV, PATH=f'{bin_dir}:/usr/bin:/bin', TMPDIR=str(tmp_path))
    return subprocess.run(['bash', '-c', script], env=env,
                          capture_output=True, text=True, timeout=60)


def result(done):
    """(arm, how many robot args, relay pid or 'none') from start_arm_with."""
    line = re.search(r'^RESULT (.*)$', done.stdout, re.M)
    assert line, done.stdout + done.stderr
    arm, nargs, relay = line.group(1).split()
    return arm, int(nargs), relay


def test_an_unplugged_arm_runs_the_station_on_mock(tmp_path):
    """No arm on the network: a warning, mock hardware, and no relay."""
    done = start_arm_with(tmp_path, 'exit 255\n')
    assert done.returncode == 0, done.stderr
    assert result(done) == ('mock', 0, 'none')
    assert "cannot reach the arm's computer" in done.stderr
    assert 'MOCK' in done.stderr


def test_a_relay_that_dies_runs_the_station_on_mock(tmp_path):
    """The arm answers ssh but its relay stops at once: mock, and no relay."""
    done = start_arm_with(tmp_path, (
        'case "$last" in\n'
        '  true) exit 0 ;;\n'
        '  "ss -tlnH"*) exit 1 ;;\n'
        '  *) exit 1 ;;\n'
        'esac\n'))
    assert done.returncode == 0, done.stderr
    assert result(done) == ('mock', 0, 'none')
    assert 'relay stopped at once' in done.stderr


def test_a_relay_already_running_is_used_and_left_alone(tmp_path):
    """Someone started one by hand: use it, and do not own it."""
    done = start_arm_with(tmp_path, 'exit 0\n')
    assert result(done) == ('mycobot', 1, 'none')
    assert 'already running; using it' in done.stdout


def test_a_relay_that_starts_keeps_the_real_arm(tmp_path):
    """The normal case: the relay comes up, and this script owns it."""
    done = start_arm_with(tmp_path, (
        'case "$last" in\n'
        '  true) exit 0 ;;\n'
        '  "ss -tlnH"*) [ -f "$TMPDIR/relay-up" ] ;;\n'
        '  *) touch "$TMPDIR/relay-up"; exec sleep 30 ;;\n'
        'esac\n'))
    arm, nargs, relay = result(done)
    try:
        assert (arm, nargs) == ('mycobot', 1)
        assert relay != 'none', 'the relay it started must be remembered'
        # By a file, not only this shell's variable: arm_power stops and
        # restarts the relay long after the shell that started it moved on.
        assert (tmp_path / 'arm_station_relay.pid').read_text().strip() == relay
    finally:
        if relay != 'none':
            try:
                os.kill(int(relay), signal.SIGKILL)
            except ProcessLookupError:
                pass


# --- arm_stack.sh: the backend swapped under a running station (D-024) -----
#
# Run from a copy beside a FAKE run_robot.sh and an empty station_env.sh, so
# nothing here starts a stack, reads this machine's ros.env, or reaches an
# arm: ssh is a fake too, and the address is RFC 5737's.

def stack_copy(tmp_path, fake_ssh='exit 255\n'):
    """arm_stack.sh in a scripts/ of its own, with fakes beside it."""
    scripts = tmp_path / 'scripts'
    scripts.mkdir()
    shutil.copy(ARM_STACK, scripts / 'arm_stack.sh')
    (scripts / 'station_env.sh').write_text('')
    (scripts / 'jetson_relay.py').write_text('')
    robot = scripts / 'run_robot.sh'
    # Not exec'd into sleep: its command line has to keep saying run_robot.sh,
    # which is how stop_stack knows the recorded PID is still the stack.
    robot.write_text('#!/bin/sh\necho "$RUN_ROBOT_STRAYS $*" > "$TMPDIR/robot-args"\n'
                     'while :; do sleep 0.2; done\n')
    robot.chmod(0o755)
    bin_dir = tmp_path / 'bin'
    bin_dir.mkdir()
    ssh = bin_dir / 'ssh'
    ssh.write_text('#!/bin/sh\nfor last; do :; done\n' + fake_ssh)
    ssh.chmod(0o755)
    state = tmp_path / 'state'
    state.mkdir()
    env = dict(BARE_ENV, PATH=f'{bin_dir}:/usr/bin:/bin', TMPDIR=str(state),
               HOME=str(tmp_path), MYCOBOT_HOST='192.0.2.1')
    return scripts / 'arm_stack.sh', state, env


def run_stack(script, env, *args):
    return subprocess.run(['bash', str(script), *args], env=env,
                          capture_output=True, text=True, timeout=60)


def test_status_is_none_with_nothing_recorded(tmp_path):
    script, _, env = stack_copy(tmp_path)
    done = run_stack(script, env, 'status')
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == 'none'


def test_an_unreachable_arm_falls_back_to_mock_and_says_so_by_exit_code(tmp_path):
    """arm_power must know the arm did not come up: exit 3, and a mock stack."""
    script, state, env = stack_copy(tmp_path)
    done = run_stack(script, env, 'real')
    try:
        assert done.returncode == 3, done.stderr
        assert (state / 'arm_station_stack.mode').read_text().strip() == 'mock'
        assert run_stack(script, env, 'status').stdout.strip() == 'mock'
    finally:
        run_stack(script, env, 'stop')


def test_the_station_starts_its_stack_scoped_and_without_rviz_or_keyboard(tmp_path):
    """RUN_ROBOT_STRAYS=stack, or the twin's Gazebo would block every swap."""
    script, state, env = stack_copy(tmp_path)
    run_stack(script, env, 'mock')
    try:
        for _ in range(40):
            if (state / 'robot-args').exists():
                break
            time.sleep(0.05)
        args = (state / 'robot-args').read_text().split()
        assert args[0] == 'stack'
        assert 'rviz:=false' in args and 'keyboard:=false' in args
    finally:
        run_stack(script, env, 'stop')


def test_stop_ends_the_recorded_stack_and_forgets_it(tmp_path):
    script, state, env = stack_copy(tmp_path)
    run_stack(script, env, 'mock')
    pid = int((state / 'arm_station_stack.pid').read_text())
    os.kill(pid, 0)                                   # running
    done = run_stack(script, env, 'stop')
    assert done.returncode == 0, done.stderr
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)
    assert not (state / 'arm_station_stack.pid').exists()
    assert run_stack(script, env, 'status').stdout.strip() == 'none'


def test_a_stale_pid_file_never_signals_an_unrelated_process(tmp_path):
    """A recycled PID must not get killed because a file once named it."""
    script, state, env = stack_copy(tmp_path)
    bystander = subprocess.Popen(['sleep', '30'])
    try:
        (state / 'arm_station_stack.pid').write_text(f'{bystander.pid}\n')
        (state / 'arm_station_relay.pid').write_text(f'{bystander.pid}\n')
        done = run_stack(script, env, 'stop')
        assert done.returncode == 0, done.stderr
        assert bystander.poll() is None, 'an unrelated process was signalled'
        assert not (state / 'arm_station_relay.pid').exists()
    finally:
        bystander.kill()
        bystander.wait()


def test_stop_ends_the_recorded_relay(tmp_path):
    script, state, env = stack_copy(tmp_path)
    # Its command line says ssh, as the real relay's session does.
    relay = subprocess.Popen(['python3', '-c', 'import time; time.sleep(30)', 'ssh'])
    try:
        (state / 'arm_station_relay.pid').write_text(f'{relay.pid}\n')
        run_stack(script, env, 'stop')
        assert relay.wait(timeout=10) is not None
    finally:
        if relay.poll() is None:
            relay.kill()
            relay.wait()


def test_every_stop_takes_the_stack_before_the_relay():
    """The bridge restores the arm's refresh mode THROUGH the relay."""
    text = ARM_STACK.read_text(encoding='utf-8')
    main = re.search(r'^arm_stack_main\(\) \{$.*?^\}$', text, re.M | re.S).group(0)
    for branch in ('real)', 'mock)', 'stop)'):
        body = main[main.index(f'    {branch}'):]
        body = body[:body.index(';;')]
        assert body.index('stop_stack') < body.index('stop_relay'), branch


def test_the_stack_scope_ignores_the_twin_but_not_a_second_stack():
    """The twin is gzserver + ros_gz_bridge; a real second stack has these."""
    lib = SCRIPTS / 'lib_sim_procs.sh'
    probe = ('source "$1"; for x in ros_gz_sim/gzserver ros_gz_bridge/bridge_node '
             'robot_state_publisher/robot_state_publisher '
             'controller_manager/ros2_control_node; do '
             '[[ $x =~ $STACK_PUBLISHER_EXES ]] && echo "$x yes" || echo "$x no"; done')
    done = subprocess.run(['bash', '-c', probe, 'probe', str(lib)],
                          capture_output=True, text=True, timeout=30)
    seen = dict(line.split() for line in done.stdout.splitlines())
    assert seen == {'ros_gz_sim/gzserver': 'no', 'ros_gz_bridge/bridge_node': 'no',
                    'robot_state_publisher/robot_state_publisher': 'yes',
                    'controller_manager/ros2_control_node': 'yes'}
    robot = (SCRIPTS / 'run_robot.sh').read_text(encoding='utf-8')
    assert '"$STACK_PUBLISHER_EXES" "$STACK_PUBLISHER_PY"' in robot


# --- arm_power: TURN ARM ON / OFF, only where it applies -------------------

def test_the_check_names_the_arms_plug(tmp_path):
    env = fake_ssh_env(tmp_path, 'ARM_HARDWARE=mycobot\nMYCOBOT_HOST=192.0.2.1\n'
                                 'ARM_PLUG_NODE=2\n')
    done = check_with(env)
    assert done.returncode == 0, done.stderr
    assert re.search(r'^\s*arm power\s*: Matter plug node 2', done.stdout, re.M), done.stdout
    assert not (tmp_path / 'ssh-was-run').exists(), '--check ran ssh'


def test_the_check_says_when_there_is_no_plug(tmp_path):
    env = fake_ssh_env(tmp_path, 'ARM_HARDWARE=mycobot\nMYCOBOT_HOST=192.0.2.1\n')
    done = check_with(env)
    assert re.search(r'^\s*arm power\s*: none', done.stdout, re.M), done.stdout


def test_arm_power_starts_only_for_a_configured_arm_with_a_plug():
    """ARM_CONFIGURED, not ARM_HARDWARE: an arm off at launch falls back to mock,
    and must still be possible to turn on."""
    launcher = LAUNCHER.read_text(encoding='utf-8')
    start = launcher.index('ros2 run arm_station arm_power')
    guard = launcher.rfind('\nif ', 0, start)
    condition = launcher[guard:launcher.index('\n', guard + 1)]
    assert '"$ARM_CONFIGURED" = mycobot' in condition
    assert '"${ARM_PLUG_NODE:-}"' in condition
    call = launcher[start:launcher.index('&\n', start)]
    for param in ('plug_node:="$ARM_PLUG_NODE"', 'arm_host:="$MYCOBOT_HOST"',
                  'arm_stack:="$SCRIPT_DIR/arm_stack.sh"'):
        assert param in call, param


# --- the camera Pi comes back on with the icon (D-025) ---------------------

def test_the_icon_switches_the_camera_pi_on_if_shut_down_left_it_off():
    """SHUT DOWN leaves the camera Pi's plug off; opening the station is what
    turns it back on. Only the launcher asks: the node's default is off."""
    launcher = LAUNCHER.read_text(encoding='utf-8')
    start = launcher.index('ros2 run arm_station camera_pi_power')
    call = launcher[start:launcher.index('&\n', start)]
    assert 'wake_on_start:=true' in call


# --- the icon switches the arm and the cameras on as it is clicked (D-026) ---

def test_the_power_nodes_start_before_the_arm_and_the_stack():
    """Not once the GUI is up: the arm takes about two minutes from its plug."""
    launcher = LAUNCHER.read_text(encoding='utf-8')
    relay = launcher.index('\n  start_arm\n')
    stack = launcher.index('\n  start_stack\n')
    for node in ('camera_pi_power', 'arm_power'):
        at = launcher.index(f'ros2 run arm_station {node}')
        assert at < relay and at < stack, f'{node} starts after the arm or the stack'
        assert launcher.index('trap cleanup EXIT') < at, f'{node} starts before cleanup is set'


def test_the_icon_asks_arm_power_to_switch_the_arm_on():
    """Only the launcher asks: the node's default is off."""
    launcher = LAUNCHER.read_text(encoding='utf-8')
    start = launcher.index('ros2 run arm_station arm_power')
    call = launcher[start:launcher.index('&\n', start)]
    assert 'power_on_start:=true' in call


def test_pi_wake_takes_the_stations_chip_tool_lock():
    """Same file as the nodes, and never inherited by chip-tool (flock -o)."""
    from arm_station.power import plug
    script = (SCRIPTS / 'pi_wake.sh').read_text(encoding='utf-8')
    assert 'lock="$HOME/' + str(plug.CHIP_TOOL_LOCK.relative_to(Path.home())) + '"' in script
    calls = re.findall(r'^[^#\n]*"\$chip_tool" onoff', script, re.M)
    assert len(calls) == 2
    assert all('flock -o "$lock" "$chip_tool"' in call for call in calls), calls


# --- what is on the real arm's flange (docs/gripper-handoff.md) ---------------

def test_the_end_effector_defaults_to_a_bare_flange(tmp_path):
    env = fake_ssh_env(tmp_path, 'ARM_HARDWARE=mycobot\nMYCOBOT_HOST=192.0.2.1\n')
    done = check_with(env)
    assert done.returncode == 0, done.stderr
    assert re.search(r'^\s*end effector\s*: none ', done.stdout, re.M), done.stdout


def test_the_end_effector_comes_from_ros_env(tmp_path):
    """The description must match the arm, so the machine's file says what is fitted."""
    env = fake_ssh_env(tmp_path, 'ARM_HARDWARE=mycobot\nMYCOBOT_HOST=192.0.2.1\n'
                                 'ARM_END_EFFECTOR=flexible_gripper\n')
    done = check_with(env)
    assert done.returncode == 0, done.stderr
    assert re.search(r'^\s*end effector\s*: flexible_gripper ', done.stdout, re.M), done.stdout


def test_an_end_effector_the_real_arm_does_not_know_stops_the_launch(tmp_path):
    env = fake_ssh_env(tmp_path, 'ARM_HARDWARE=mycobot\nMYCOBOT_HOST=192.0.2.1\n'
                                 'ARM_END_EFFECTOR=parallel_gripper\n')
    done = check_with(env)
    assert done.returncode != 0
    assert 'ARM_END_EFFECTOR=parallel_gripper' in done.stderr


def test_arm_power_is_told_what_is_on_the_flange():
    """It picks the park pose it judges 'parked' by, as teleop does."""
    launcher = LAUNCHER.read_text(encoding='utf-8')
    start = launcher.index('ros2 run arm_station arm_power')
    call = launcher[start:launcher.index('&\n', start)]
    assert 'end_effector:="$ARM_END_EFFECTOR"' in call


# --- the tool the station chose (D-031) ------------------------------------

def _save_tool(env, value):
    """Write the station's saved tool choice, as arm_power does."""
    (Path(env['HOME']) / '.config' / 'arm_station' / 'tool').write_text(
        value + '\n', encoding='utf-8')


def test_the_stations_saved_tool_wins_over_ros_env(tmp_path):
    """Picked in the station, it holds across a restart of the icon."""
    env = fake_ssh_env(tmp_path, 'ARM_HARDWARE=mycobot\nMYCOBOT_HOST=192.0.2.1\n'
                                 'ARM_END_EFFECTOR=flexible_gripper\n')
    _save_tool(env, 'lidar')
    done = check_with(env)
    assert done.returncode == 0, done.stderr
    assert re.search(r'^\s*end effector\s*: lidar ', done.stdout, re.M), done.stdout


def test_a_saved_tool_the_station_does_not_know_is_ignored(tmp_path):
    env = fake_ssh_env(tmp_path, 'ARM_HARDWARE=mycobot\nMYCOBOT_HOST=192.0.2.1\n'
                                 'ARM_END_EFFECTOR=flexible_gripper\n')
    _save_tool(env, 'chainsaw')
    done = check_with(env)
    assert done.returncode == 0, done.stderr
    assert re.search(r'^\s*end effector\s*: flexible_gripper ', done.stdout, re.M)


def test_a_tool_set_by_the_caller_wins_over_the_saved_one(tmp_path):
    """arm_power, mid-switch, sets ARM_END_EFFECTOR itself."""
    env = bare_env_with_home(tmp_path, 'ROS_DOMAIN_ID=73\n', ARM_END_EFFECTOR='none')
    _save_tool(env, 'lidar')
    done = sourced(env, 'echo "tool=$ARM_END_EFFECTOR"')
    assert done.returncode == 0, done.stderr
    assert 'tool=none' in done.stdout


def _robot_args(hardware, tool=None):
    """Source arm_stack.sh, run select_arm, return the args it settled on."""
    tool_line = f'ARM_END_EFFECTOR={tool}; ' if tool is not None else ''
    script = (f'. "{SCRIPTS / "arm_stack.sh"}"; ARM_HARDWARE={hardware}; '
              f'MYCOBOT_HOST=192.0.2.1; {tool_line}select_arm; '
              'printf "%s\\n" ${ROBOT_ARGS[@]+"${ROBOT_ARGS[@]}"}')
    # BARE_ENV: a shell that sourced station_env.sh would hand its own
    # ARM_END_EFFECTOR down, and 'told nothing' would be a lie.
    done = subprocess.run(['bash', '-c', script], capture_output=True, text=True,
                          timeout=30, env=dict(BARE_ENV))
    assert done.returncode == 0, done.stderr
    return done.stdout.split()


@pytest.mark.parametrize('hardware', ['mycobot', 'mock'])
def test_the_lidar_tool_is_no_gripper_plus_the_lidar_mount(hardware):
    args = _robot_args(hardware, 'lidar')
    assert {'end_effector:=none', 'lidar_mount:=rplidar_c1', 'camera_mount:=none'} <= set(args)


@pytest.mark.parametrize('hardware', ['mycobot', 'mock'])
def test_the_gripper_tool_is_the_gripper_and_no_lidar(hardware):
    args = _robot_args(hardware, 'flexible_gripper')
    assert 'end_effector:=flexible_gripper' in args
    assert not [a for a in args if a.startswith('lidar_mount')]


def test_a_screen_arm_told_nothing_keeps_its_defaults():
    """A development machine with no tool set runs the mock stack as before."""
    assert _robot_args('mock') == []


def test_the_stations_screen_arm_has_the_real_arms_poses():
    """GO HOME and GO TO REST POSE on it go where the real arm's would
    (2026-11-02); robot.launch.xml keeps its store read only (D-035)."""
    args = _robot_args('mock', 'flexible_gripper')
    assert 'real_arm_poses:=true' in args
    stores = [a for a in args if a.startswith('park_store:=')]
    assert len(stores) == 1 and stores[0].endswith('/arm_station/rest_poses.yaml')


# --- the station opens on the arm on the screen (D-039) ---------------------
#
# The launch-time choice of arm, lifted out of run_station.sh and run with
# select_arm and start_arm standing in: what it would start, without
# starting anything.

def launch_choice(configured, plug_node):
    """(the ARM_HARDWARE the stack starts with, what was called)."""
    text = LAUNCHER.read_text(encoding='utf-8')
    # The same `if` line also opens arm_power's start, which must never run
    # here: the block wanted is the one whose first line sets mock.
    block = re.search(r'^if \[ "\$ARM_CONFIGURED" = mycobot \] && '
                      r'\[ -n "\$\{ARM_PLUG_NODE:-\}" \]; then\n'
                      r'  ARM_HARDWARE=mock\n.*?^fi$',
                      text, re.M | re.S)
    assert block, 'the launch-time arm choice is not in run_station.sh'
    assert 'ros2' not in block.group(0) and 'start_stack' not in block.group(0)
    script = '\n'.join([
        'set -eu', 'CALLED=',
        'select_arm() { CALLED="$CALLED select_arm:$ARM_HARDWARE"; }',
        'start_arm() { CALLED="$CALLED start_arm"; }',
        'WITH_STACK=1', f'ARM_CONFIGURED={configured}',
        f'ARM_HARDWARE={configured}', f'ARM_PLUG_NODE={plug_node}',
        block.group(0),
        'echo "RESULT $ARM_HARDWARE$CALLED"'])
    done = subprocess.run(['bash', '-c', script], env=BARE_ENV,
                          capture_output=True, text=True, timeout=30)
    line = re.search(r'^RESULT (.*)$', done.stdout, re.M)
    assert line, done.stdout + done.stderr
    arm, *called = line.group(1).split()
    return arm, called


def test_with_its_plug_the_real_arm_is_not_connected_at_launch():
    """The user: "if i want to control the real arm, i will press the button
    myself." SWITCH TO REAL ARM is arm_power's, and arm_power runs where the
    plug is named."""
    assert launch_choice('mycobot', '2') == ('mock', ['select_arm:mock'])


def test_without_a_plug_the_real_arm_is_still_connected_at_launch():
    """No arm_power, no SWITCH TO REAL ARM: launch is the only way to it."""
    assert launch_choice('mycobot', '') == ('mycobot', ['start_arm'])


def test_a_mock_machine_is_left_as_it_was():
    assert launch_choice('mock', '') == ('mock', [])


def test_arm_power_is_started_wherever_the_launch_skips_the_real_arm():
    """The two conditions must stay the same, or a station could open with
    no real arm and no button to reach it."""
    text = LAUNCHER.read_text(encoding='utf-8')
    condition = 'if [ "$ARM_CONFIGURED" = mycobot ] && [ -n "${ARM_PLUG_NODE:-}" ]; then'
    blocks = text.split(condition)
    assert len(blocks) == 3, len(blocks) - 1
    assert 'ros2 run arm_station arm_power' in blocks[1].split('\nfi\n')[0]
    assert 'ARM_HARDWARE=mock' in blocks[2].split('\nfi\n')[0]
