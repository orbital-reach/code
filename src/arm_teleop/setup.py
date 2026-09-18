from setuptools import find_packages, setup

package_name = 'arm_teleop'

setup(
    name=package_name,
    version='0.0.0',
    packages=find_packages(exclude=['test']),
    data_files=[
        ('share/ament_index/resource_index/packages',
            ['resource/' + package_name]),
        ('share/' + package_name, ['package.xml']),
        ('share/' + package_name + '/launch', ['launch/keyboard_teleop.launch.xml']),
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
            'enclosure_markers = arm_teleop.enclosure_markers:main',
        ],
    },
)
