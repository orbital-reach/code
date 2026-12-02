from pathlib import Path

from setuptools import find_packages, setup

package_name = 'arm_station'

HERE = Path(__file__).parent


def package_files(*folders):
    """Every shipped file under `folders`, relative to the package directory.

    Walked rather than spelled out as globs, because a glob only matches the
    depth it was written for. That exact omission shipped once: package_data
    named `resources/` but not `missions_seed/`, so an installed station found
    no seed directory, copied out no missions, and every child got an empty
    mission list. Tests did not catch it - they run from the source tree,
    where the seeds are present whether or not the install would have them.
    `test_packaging.py` now holds this up.
    """
    root = HERE / package_name
    paths = []
    for folder in folders:
        paths += [str(path.relative_to(root))
                  for path in sorted((root / folder).rglob('*'))
                  if path.is_file()
                  and '__pycache__' not in path.parts
                  and not path.name.startswith('.')]
    return paths


setup(
    name=package_name,
    version='0.0.0',
    packages=find_packages(exclude=['test']),
    data_files=[
        ('share/ament_index/resource_index/packages',
            ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
    ],
    package_data={
        package_name: package_files('resources', 'missions_seed', 'objects_seed'),
    },
    include_package_data=True,
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='bcdav',
    maintainer_email='bdavis382@gatech.edu',
    description='Operator station GUI: camera views, missions and student-readable status.',
    license='TODO: License declaration',
    tests_require=['pytest'],
    entry_points={
        'console_scripts': [
            'station = arm_station.station_app:main',
            'station_supervisor = arm_station.health.supervisor:main',
            'camera_pi_power = arm_station.power.camera_pi_power:main',
            'arm_power = arm_station.power.arm_power:main',
            'screen_tool = arm_station.power.screen_tool:main',
            'lights = arm_station.lights.node:main',
            'sound = arm_station.sound.node:main',
            'object_radar = arm_station.radar.node:main',
            'shake_view = arm_station.shake.node:main',
            'panel_driver = arm_station.panel.node:main',
            'panel_keeper = arm_station.panel.node:keeper_main',
            'panel_speaker = arm_station.panel.speaker:main',
            'block_bridge = arm_station.blocks.node:main',
            'lander = arm_station.lander.app:main',
            'power_switches = arm_station.power.switches_app:main',
        ],
    },
)
