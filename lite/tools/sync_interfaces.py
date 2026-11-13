#!/usr/bin/env python3
"""
Copy into Station Lite the message definitions the station's code imports.

Lite builds its message classes from .msg files (station_lite/ros/messages.py),
and a school laptop has no ROS to read them from, so they are kept in
lite/data/interfaces. This finds every `from <package>.msg import <Name>` in
the code Lite loads, adds each message those are made of, and copies the
files: ours from src/arm_interfaces (all of them), ROS's from its share
folder. It also writes the small packages in lite/standins that give the
classes their ROS names.

    python3 lite/tools/sync_interfaces.py            # copy and write
    python3 lite/tools/sync_interfaces.py --check    # say what is out of date

Needs no ROS sourced, only its files on disk, so the station host.
"""

import argparse
from pathlib import Path
import re
import sys

WORKSPACE = Path(__file__).resolve().parents[2]
LITE = WORKSPACE / 'lite'
sys.path.insert(0, str(LITE))

from station_lite.ros import messages  # noqa: E402

ROS_SHARE = Path('/opt/ros/jazzy/share')
OUT = LITE / 'data' / 'interfaces'
STANDINS = LITE / 'standins'

# The code Lite loads, or is tested with. Not the hardware packages.
SCANNED = ('src/arm_station', 'src/arm_teleop', 'src/arm_gazebo/scripts', 'lite')
# Ours, whole: a message nobody imports yet is still part of the contract.
WHOLE = ('arm_interfaces',)
# Named by tf2_ros's stand-in, which the scan cannot see being used; and
# Float64, the one plain float64 the comparison with ROS asks about.
ALWAYS = (('tf2_msgs', 'TFMessage'), ('builtin_interfaces', 'Time'),
          ('builtin_interfaces', 'Duration'), ('std_msgs', 'Float64'))

_IMPORT = re.compile(r'^\s*from\s+(\w+)\.msg\s+import\s+(\([^)]*\)|[^\n]+)', re.M)

SHIM = '''"""
{package}'s messages for Station Lite, built from lite/data/interfaces. D-069.

Written by lite/tools/sync_interfaces.py; do not edit.
"""

from station_lite.ros.messages import export

export(__name__, globals())
'''
PACKAGE_INIT = '"""{package}, as Station Lite stands in for it. D-069."""\n'


def source_of(package: str, name: str) -> Path:
    """Return where a message's definition is kept: ours first, then ROS's."""
    for root in (WORKSPACE / 'src', ROS_SHARE):
        path = root / package / 'msg' / f'{name}.msg'
        if path.is_file():
            return path
    raise FileNotFoundError(f'{package}/msg/{name}.msg is neither in src/ nor in {ROS_SHARE}')


def imported():
    """Find every (package, name) the scanned code imports, and one place it does."""
    found = {}
    for folder in SCANNED:
        for path in sorted((WORKSPACE / folder).rglob('*.py')):
            if '__pycache__' in path.parts:
                continue
            for package, listed in _IMPORT.findall(path.read_text(encoding='utf-8')):
                for part in re.sub(r'#[^\n]*', '', listed.strip('()')).split(','):
                    name = part.strip().split(' as ')[0].strip()
                    if name:
                        found.setdefault((package, name), path.relative_to(WORKSPACE))
    return found


def wanted():
    """Return {(package, name): source path}: the imports, and all they are made of."""
    todo = dict(imported())
    for package in WHOLE:
        for path in sorted((WORKSPACE / 'src' / package / 'msg').glob('*.msg')):
            todo.setdefault((package, path.stem), 'all of ' + package)
    for key in ALWAYS:
        todo.setdefault(key, "tf2_ros's stand-in")
    out = {}
    while todo:
        (package, name), where = todo.popitem()
        try:
            path = source_of(package, name)
        except FileNotFoundError as error:
            raise SystemExit(f'{error} (imported by {where})') from error
        out[(package, name)] = path
        fields, _constants = messages.parse(path.read_text(encoding='utf-8'), package)
        for field in fields:
            if field.nested and (field.package, field.base) not in out:
                todo.setdefault((field.package, field.base), f'{package}/{name}')
    return out


def files(sources):
    """Return {path under lite/: text} for everything this tool keeps."""
    out = {}
    for (package, name), path in sources.items():
        out[OUT / package / 'msg' / f'{name}.msg'] = path.read_text(encoding='utf-8')
    for package in sorted({package for package, _name in sources}):
        out[STANDINS / package / '__init__.py'] = PACKAGE_INIT.format(package=package)
        out[STANDINS / package / 'msg' / '__init__.py'] = SHIM.format(package=package)
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--check', action='store_true',
                        help='write nothing; exit 1 if anything is missing or out of date')
    args = parser.parse_args()
    keep = files(wanted())
    extra = [path for path in sorted(OUT.rglob('*.msg')) if path not in keep]
    stale = [path for path, text in keep.items()
             if not path.is_file() or path.read_text(encoding='utf-8') != text]
    for path in stale:
        print(f'{path.relative_to(WORKSPACE)}: {"OUT OF DATE" if args.check else "written"}')
        if not args.check:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(keep[path], encoding='utf-8')
    for path in extra:
        print(f'{path.relative_to(WORKSPACE)}: {"NOT NEEDED" if args.check else "removed"}')
        if not args.check:
            path.unlink()
    packages = sorted({path.parts[-3] for path in keep if path.suffix == '.msg'})
    count = sum(1 for path in keep if path.suffix == '.msg')
    print(f'{count} messages in {len(packages)} packages: {", ".join(packages)}')
    return 1 if args.check and (stale or extra) else 0


if __name__ == '__main__':
    sys.exit(main())
