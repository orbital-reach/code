from glob import glob

from setuptools import find_packages, setup

package_name = 'arm_teleop'

# Globbed rather than listed, because a config file left out of data_files is
# simply absent after `colcon build` with nothing to say so. That exact
# omission shipped once in arm_station (missions_seed/), where it left an
# installed station with an empty mission list while the source tree worked
# perfectly. joy_contract.yaml matters more: arm_station reads it from THIS
# package's share directory, so a missing file breaks a different package.
# test_config_installed.py holds this up.
CONFIG_FILES = sorted(glob('config/*.yaml'))

setup(
    name=package_name,
    version='0.0.0',
    packages=find_packages(exclude=['test']),
    data_files=[
        ('share/ament_index/resource_index/packages',
            ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
        ('share/' + package_name + '/launch', ['launch/keyboard_teleop.launch.xml']),
        ('share/' + package_name + '/config', CONFIG_FILES),
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='bcdav',
    maintainer_email='bdavis382@gatech.edu',
    description='TODO: Package description',
    license='TODO: License declaration',
    tests_require=['pytest'],
    entry_points={
        'console_scripts': [
            'keyboard_teleop = arm_teleop.keyboard_teleop:main',
            'cartesian_teleop = arm_teleop.cartesian_teleop:main',
            'joint_edit_markers = arm_teleop.joint_edit_markers:main',
            'gripper_teleop = arm_teleop.gripper_teleop:main',
            'magnet_teleop = arm_teleop.magnet_teleop:main',
            'lidar_teleop = arm_teleop.lidar_teleop:main',
            'enclosure_markers = arm_teleop.enclosure_markers:main',
            'joint_highlight = arm_teleop.joint_highlight:main',
        ],
    },
)
