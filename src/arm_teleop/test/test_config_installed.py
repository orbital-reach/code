# Copyright 2025 bcdav
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""
Every config file in the source tree must reach share/ on install.

A config left out of setup.py's data_files is simply absent after
`colcon build`, and nothing says so: the source tree keeps working, every
test keeps passing, and only a real run from an installed workspace fails.
That omission has already shipped once in this repo.

It matters more for joy_contract.yaml than for most, because arm_station
reads it out of THIS package's share directory. A file missing here breaks a
different package, at runtime, on the Pi.
"""
import pathlib
import runpy
from unittest import mock

import pytest

PACKAGE_ROOT = pathlib.Path(__file__).resolve().parent.parent
SETUP_PY = PACKAGE_ROOT / 'setup.py'
CONFIG_DIR = PACKAGE_ROOT / 'config'


@pytest.fixture(scope='module')
def data_files():
    """Capture what setup.py passes to setuptools, without installing."""
    with mock.patch('setuptools.setup') as fake_setup:
        # setup.py globs relative paths, so it has to run from its own dir.
        with mock.patch('os.getcwd', return_value=str(PACKAGE_ROOT)):
            import os
            previous = os.getcwd()
            os.chdir(PACKAGE_ROOT)
            try:
                runpy.run_path(str(SETUP_PY), run_name='not_main')
            finally:
                os.chdir(previous)
    assert fake_setup.call_count == 1
    return dict(fake_setup.call_args.kwargs['data_files'])


def shipped_configs():
    if not CONFIG_DIR.is_dir():
        return []
    return sorted(p for p in CONFIG_DIR.glob('*.yaml') if p.is_file())


def test_there_are_configs_to_ship():
    """Stops the test below passing because it found nothing."""
    assert shipped_configs(), 'no config/*.yaml found - has the layout moved?'


@pytest.mark.parametrize('config', shipped_configs(), ids=lambda p: p.name)
def test_every_config_is_installed(config, data_files):
    listed = data_files.get('share/arm_teleop/config', [])
    relative = str(config.relative_to(PACKAGE_ROOT))
    assert relative in listed, (
        f'{relative} exists but setup.py does not install it, so '
        f'arm_station would not find it on the Pi')


def test_the_joy_contract_is_installed(data_files):
    """Named on its own: this is the one another package reads."""
    listed = data_files.get('share/arm_teleop/config', [])
    assert any(name.endswith('joy_contract.yaml') for name in listed)
