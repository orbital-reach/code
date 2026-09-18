from setuptools import find_packages, setup

package_name = 'arm_station'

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
        package_name: ['resources/theme/*.qss'],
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
        ],
    },
)
