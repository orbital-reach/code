from glob import glob

from setuptools import find_packages, setup

package_name = 'arm_vision'

# Globbed, not listed. A launch file left out of data_files is simply absent
# after `colcon build` with nothing to say so - arm_teleop's setup.py carries
# the case where that shipped.
LAUNCH_FILES = sorted(glob('launch/*.launch.xml'))
CONFIG_FILES = sorted(glob('config/*.yaml'))

setup(
    name=package_name,
    version='0.0.0',
    packages=find_packages(exclude=['test']),
    data_files=[
        ('share/ament_index/resource_index/packages',
            ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
        ('share/' + package_name + '/launch', LAUNCH_FILES),
        ('share/' + package_name + '/config', CONFIG_FILES),
    ],
    install_requires=['setuptools'],
    zip_safe=True,
    maintainer='bcdav',
    maintainer_email='bdavis382@gatech.edu',
    description='Finds the printed tags in camera pictures (D-042).',
    license='TODO: License declaration',
    tests_require=['pytest'],
    entry_points={
        'console_scripts': [
            'tag_detector = arm_vision.tag_detector:main',
            'tag_objects = arm_vision.tag_objects:main',
            'make_tag_sheet = arm_vision.tag_sheet:main',
        ],
    },
)
