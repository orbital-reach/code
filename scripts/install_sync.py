#!/usr/bin/env python3
"""Build the workspace when src/ has changed since this script last built it.

The desktop icon runs whatever is under install/, and that is half live.
Since the whole-workspace builds of 2026-11-09 every Python package is an
egg-link to src/, and every launch, config, URDF and mesh file of the CMake
packages is a symlink to its file in src/. So an EDIT to an existing file
reaches the icon the moment it is merged, with no build at all. A NEW file,
a new node, a new package or a new dependency reaches it only when the
package that owns it is built. A feature usually brings both at once: an
edit to a live file that names something new. Until someone built the right
package by hand, the icon ran the one half without the other:

- 2026-09-30: robot.launch.xml started `joint_highlight` before arm_teleop
  was built, and the stack aborted (`not found on the libexec directory`)
- 2026-10-13 and 2026-10-29: a xacro included a new file not yet installed,
  and every expansion of the description failed, for about a minute each
- 2026-10-24: `--packages-select arm_station` failed for want of a new
  package it depended on, arm_interfaces
- 2026-11-30: the real arm's end meshes and enclosure_real_floor.yaml,
  named by the URDF and by robot.launch.xml, reached orbitalreach-latitude
  by `git pull` at 18:02:21 and its install/ at 18:08:28, when a session
  built arm_description. A missing params file is only a WARNING to launch
  (`Parameter file path is not a file`), and the node starts without it,
  so on a machine flying the real arm teleop would have had the
  simulation's floor_z, 0.000 for 0.070. That laptop has no real arm; the
  station host, where the roadmap says both were committed, was not read

So run_station.sh calls this before it sources install/. It takes a
fingerprint of every file under src/ (its path, its executable bit and its
contents) and compares it with the one saved by the last build this script
ran. When they differ it builds every package, because a
`--packages-select` that missed the package holding the new file was the
other half of the trap, and each in the mode it is installed in. A build
with nothing to do takes about 7 s here (measured 2026-11-30, 10 packages),
and nothing is built while src/ is unchanged.

The mode is the package's own, not the workspace's. On the station host
(orbitalreach-OptiPlex-5060, read 2026-11-30) the five Python packages and
arm_interfaces are installed as copies and the four CMake description and
launch packages as symlinks, and the first version of this script, which
ran `colcon build --symlink-install` over everything, failed there at once:

  failed to create symbolic link '/home/orbitalreach/arm_ws/build/arm_interfaces/ament_cmake_python/arm_interfaces/arm_interfaces' because existing path cannot be removed: Is a directory

and the failed configure left `AMENT_CMAKE_SYMLINK_INSTALL:BOOL=1` in
arm_interfaces' CMake cache, so a plain `colcon build` of it by hand then
failed the same way (colcon passes that flag only to turn it on). So a
package whose installed package.xml is a symlink is built with
--symlink-install, one whose package.xml is a plain file without it and
with the flag set OFF, and one not yet installed with --symlink-install.
One colcon call per run of packages in one mode, in an order that builds
each package's dependencies before it. A workspace with no copies in it
gets the single `colcon build --symlink-install` of before.

A build run by hand does not update the saved fingerprint, so the next start
after one builds again, which costs a few seconds.

Why this and not a git hook, a smaller build or a build at every start:
station-decisions.md D-081. The evidence: station-gui-testing.md s4, "Why
a new feature stopped the icon".

Usage:
  install_sync.py WS_ROOT           build if src/ changed (run_station.sh)
  install_sync.py --check WS_ROOT   say whether a build is due; build nothing

Exit status: 0 when install/ is up to date (or --check ran), 1 when the
build failed, 2 for a bad argument.
"""

import argparse
import fcntl
import hashlib
import os
from pathlib import Path
import re
import subprocess
import sys
import time

# Written by the tools, never read by a build: a change to these must not
# cost the operator a build.
SKIP_DIRS = {'__pycache__', '.pytest_cache', '.mypy_cache', '.ruff_cache'}
SKIP_DIR_SUFFIXES = ('.egg-info',)
SKIP_FILE_SUFFIXES = ('.pyc', '.pyo')

# Under build/, not install/: nothing the station writes goes under install/
# (station-contracts.md). The lock is held across the compare, the build and
# the save, so two clicks of the icon build once between them.
STAMP = Path('build') / 'station_install.stamp'
LOCK = Path('build') / 'station_install.lock'

BUILD = ['colcon', 'build', '--symlink-install']
COPY_BUILD = ['colcon', 'build']
# Only colcon's symlink mode passes this flag, and only to turn it on.
COPY_CMAKE_ARGS = ['--cmake-args', '-DAMENT_CMAKE_SYMLINK_INSTALL=OFF']

DEPEND_TAGS = ('depend', 'build_depend', 'buildtool_depend', 'exec_depend',
               'build_export_depend', 'test_depend')


def fingerprint(src):
    """One hash of every file under src/: path, executable bit, contents."""
    digest = hashlib.sha256()
    for root, dirs, files in os.walk(src):
        dirs[:] = sorted(d for d in dirs
                         if d not in SKIP_DIRS
                         and not d.endswith(SKIP_DIR_SUFFIXES))
        for name in sorted(files):
            if name.endswith(SKIP_FILE_SUFFIXES):
                continue
            path = Path(root, name)
            rel = path.relative_to(src).as_posix()
            if path.is_symlink():
                what = 'link ' + os.readlink(path)
            else:
                body = hashlib.sha256(path.read_bytes()).hexdigest()
                mode = 'x' if path.stat().st_mode & 0o111 else '-'
                what = f'{mode} {body}'
            digest.update(f'{rel}\0{what}\n'.encode())
        # A link to a directory is listed in dirs, and os.walk does not go
        # into it: record where it points, so a new one is seen.
        for name in dirs:
            path = Path(root, name)
            if path.is_symlink():
                rel = path.relative_to(src).as_posix()
                digest.update(f'{rel}\0dirlink {os.readlink(path)}\n'.encode())
    return digest.hexdigest()


def packages(src):
    """{name: the names it depends on} for every package.xml under src/."""
    found = {}
    for xml in sorted(src.rglob('package.xml')):
        if any(part in SKIP_DIRS for part in xml.parts):
            continue
        text = xml.read_text(encoding='utf-8', errors='replace')
        name = re.search(r'<name>\s*([^<\s]+)\s*</name>', text)
        if name:
            tags = '|'.join(DEPEND_TAGS)
            found[name.group(1)] = set(re.findall(
                rf'<(?:{tags})(?:\s[^>]*)?>\s*([^<\s]+)\s*</', text))
    return found


def package_names(src):
    """The name in every package.xml under src/."""
    return list(packages(src))


def install_mode(ws, name):
    """'symlink' or 'copy', from how install/ holds its package.xml.

    Both colcon modes install package.xml to share/<name>/: a symlink
    to src/ in symlink mode, a plain copy otherwise. None when the
    package has not been installed.
    """
    xml = ws / 'install' / name / 'share' / name / 'package.xml'
    if xml.is_symlink():
        return 'symlink'
    if xml.is_file():
        return 'copy'
    return None


def _runs(deps, modes, first):
    """Runs of (mode, names) in dependency order, starting with `first`.

    Builds every package of one mode that is ready before switching, so
    the runs, and the colcon calls, are as few as this greedy order gets.
    """
    done, runs, mode = set(), [], first
    while len(done) < len(deps):
        ready = [n for n in sorted(deps)
                 if n not in done and deps[n] <= done and modes[n] == mode]
        if ready:
            if runs and runs[-1][0] == mode:
                runs[-1][1].extend(ready)
            else:
                runs.append((mode, ready))
            done.update(ready)
            continue
        other = 'copy' if mode == 'symlink' else 'symlink'
        if not any(n not in done and deps[n] <= done and modes[n] == other
                   for n in deps):
            # A cycle: colcon would refuse it too. Build what is left in
            # one call per mode and let colcon say what is wrong.
            for m in ('symlink', 'copy'):
                left = sorted(n for n in deps if n not in done and modes[n] == m)
                if left:
                    runs.append((m, left))
            break
        mode = other
    return runs


def build_plan(ws):
    """The colcon calls that build every package in its own mode."""
    pkgs = packages(ws / 'src')
    modes = {n: install_mode(ws, n) or 'symlink' for n in pkgs}
    if 'copy' not in modes.values():
        return [list(BUILD)]
    # Only the workspace's own packages order the build.
    deps = {n: d & set(pkgs) - {n} for n, d in pkgs.items()}
    runs = min((_runs(deps, modes, m) for m in ('symlink', 'copy')), key=len)
    plan = []
    for mode, names in runs:
        if mode == 'copy':
            plan.append(COPY_BUILD + ['--packages-select', *names]
                        + COPY_CMAKE_ARGS)
        else:
            plan.append(BUILD + ['--packages-select', *names])
    return plan


def reasons_to_build(ws, current):
    """Why install/ is behind src/, or an empty list when it is not."""
    reasons = []
    if not (ws / 'install' / 'setup.bash').is_file():
        reasons.append('install/ has never been built')
    else:
        missing = [n for n in package_names(ws / 'src')
                   if not (ws / 'install' / n).is_dir()]
        if missing:
            reasons.append('not installed: ' + ', '.join(missing))
    stamp = ws / STAMP
    saved = stamp.read_text().split('\n', 1)[0] if stamp.is_file() else ''
    if not saved:
        reasons.append('no build has been recorded by the station')
    elif saved != current:
        reasons.append('src/ has changed since the station last built it')
    return reasons


def check(ws):
    reasons = reasons_to_build(ws, fingerprint(ws / 'src'))
    if reasons:
        print(f'build due ({"; ".join(reasons)}): the next start builds first')
    else:
        print('up to date with src/')
    return 0


def sync(ws):
    (ws / 'build').mkdir(exist_ok=True)
    with open(ws / LOCK, 'w') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print('waiting for another build of this workspace to finish...',
                  flush=True)
            fcntl.flock(lock, fcntl.LOCK_EX)
        # Taken before the build, so a file changed while it runs is built
        # by the next start rather than recorded as built now.
        current = fingerprint(ws / 'src')
        reasons = reasons_to_build(ws, current)
        if not reasons:
            return 0
        print(f'building the workspace first: {"; ".join(reasons)}.',
              flush=True)
        print('  (from a few seconds to about a minute)', flush=True)
        started = time.monotonic()
        for call in build_plan(ws):
            try:
                done = subprocess.run(call, cwd=ws, stdin=subprocess.DEVNULL)
            except FileNotFoundError:
                print('error: colcon is not installed, so install/ cannot be '
                      'brought up to date.', file=sys.stderr)
                return 1
            if done.returncode != 0:
                break
        took = time.monotonic() - started
        if done.returncode != 0:
            print(f'error: the build FAILED (exit {done.returncode}) after '
                  f'{took:.0f} s. The station starts with what was built '
                  f'before, and the next start tries again. colcon\'s log: '
                  f'{ws / "log" / "latest_build"}', file=sys.stderr)
            return 1
        stamp = ws / STAMP
        tmp = stamp.with_name(stamp.name + '.tmp')
        tmp.write_text(f'{current}\nbuilt {time.strftime("%Y-%m-%d %H:%M:%S")}'
                       f' in {took:.0f} s\n')
        os.replace(tmp, stamp)
        print(f'built in {took:.0f} s.', flush=True)
        return 0


def main(argv=None):
    parser = argparse.ArgumentParser(
        description='Build the workspace when src/ has changed since the '
                    'station last built it.')
    parser.add_argument('ws_root', type=Path)
    parser.add_argument('--check', action='store_true',
                        help='say whether a build is due; build nothing')
    args = parser.parse_args(argv)
    ws = args.ws_root.resolve()
    if not (ws / 'src').is_dir():
        parser.error(f'{ws} has no src/')
    return check(ws) if args.check else sync(ws)


if __name__ == '__main__':
    sys.exit(main())
