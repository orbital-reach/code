"""What `colcon build` actually installs.

Every other test in this suite runs from the source tree, where the seed
missions and the theme are present whether or not `setup.py` would carry them
into `install/`. That gap shipped a real bug: `package_data` named
`resources/` but not `missions_seed/`, so an installed station found no seed
directory, copied out no missions, and every child saw an empty mission list.
`test_mission_store.py` could not catch it - it compares what was copied
against `SEED_DIR`, and when the directory is missing both sides are empty and
the assertion passes.

So this file asserts on `setup.py` itself, the way
`arm_gazebo/test/test_enclosure_consistency.py` asserts on config files rather
than trusting them.
"""

from pathlib import Path
import runpy
from unittest import mock

import pytest

PACKAGE_ROOT = Path(__file__).resolve().parent.parent
SETUP_PY = PACKAGE_ROOT / 'setup.py'
SOURCE = PACKAGE_ROOT / 'arm_station'

# Directories whose contents are data, not importable modules, and which
# therefore reach an install only through package_data.
DATA_DIRS = ('resources', 'missions_seed', 'objects_seed')


@pytest.fixture(scope='module')
def setup_kwargs():
    """Everything setup.py passes to setuptools.setup(), without installing."""
    with mock.patch('setuptools.setup') as fake_setup:
        runpy.run_path(str(SETUP_PY), run_name='not_main')
    assert fake_setup.call_count == 1, 'setup.py should call setup() exactly once'
    return fake_setup.call_args.kwargs


def shipped_data_files():
    """Every data file in the source tree that an install has to carry."""
    found = []
    for folder in DATA_DIRS:
        found += [path.relative_to(SOURCE)
                  for path in sorted((SOURCE / folder).rglob('*'))
                  if path.is_file()
                  and '__pycache__' not in path.parts
                  and not path.name.startswith('.')]
    return found


def test_there_are_data_files_to_ship():
    """Guards the two tests below from passing because they found nothing."""
    assert shipped_data_files(), 'no data files found - has the layout moved?'


@pytest.mark.parametrize('relative', shipped_data_files(), ids=str)
def test_every_data_file_is_declared(setup_kwargs, relative):
    declared = set(setup_kwargs['package_data']['arm_station'])
    assert str(relative) in declared, (
        f'{relative} is in the source tree but package_data does not name it, '
        f'so colcon build will not install it')


def test_no_declared_file_is_missing(setup_kwargs):
    """The other direction: package_data must not name files that are gone."""
    missing = [name for name in setup_kwargs['package_data']['arm_station']
               if not (SOURCE / name).is_file()]
    assert missing == [], f'package_data names files that do not exist: {missing}'


def test_the_seed_missions_are_declared(setup_kwargs):
    """Named on its own because this is the case that actually broke."""
    declared = set(setup_kwargs['package_data']['arm_station'])
    seeds = {name for name in declared if name.startswith('missions_seed/')}
    assert any(name.endswith('/mission.json') for name in seeds), (
        'package_data carries no mission.json, so an installed station would '
        'start with an empty mission list')


def test_the_supervisor_entry_point_exists(setup_kwargs):
    scripts = setup_kwargs['entry_points']['console_scripts']
    assert any(s.startswith('station_supervisor =') for s in scripts)
    assert any(s.startswith('station =') for s in scripts)
