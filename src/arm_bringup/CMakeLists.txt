cmake_minimum_required(VERSION 3.8)
project(arm_bringup)

if(CMAKE_COMPILER_IS_GNUCXX OR CMAKE_CXX_COMPILER_ID MATCHES "Clang")
  add_compile_options(-Wall -Wextra -Wpedantic)
endif()

# find dependencies
find_package(ament_cmake REQUIRED)
# uncomment the following section in order to fill in
# further dependencies manually.
# find_package(<dependency> REQUIRED)

if(BUILD_TESTING)
  find_package(ament_lint_auto REQUIRED)
  # the following line skips the linter which checks for copyrights
  # comment the line when a copyright and license is added to all source files
  set(ament_cmake_copyright_FOUND TRUE)
  # the following line skips cpplint (only works in a git repo)
  # comment the line when this package is in a git repo and when
  # a copyright and license is added to all source files
  set(ament_cmake_cpplint_FOUND TRUE)
  ament_lint_auto_find_test_dependencies()

  # cameras.launch.py parses cameras.yaml rather than importing arm_station's
  # registry (Qt on the capture Pi to read a YAML file). This holds the two
  # parsers against each other, and is the first test in this repo to assert
  # on any launch file's camera content at all.
  find_package(ament_cmake_pytest REQUIRED)
  ament_add_pytest_test(test_camera_launch test/test_camera_launch.py)

  # The cameras autostart on the Pi, so nobody is watching the terminal when
  # one fails - and gscam does not exit when its camera is missing. This pins
  # the watchdog's asymmetric restart policy and holds its camera list against
  # cameras.launch.py's.
  ament_add_pytest_test(test_camera_service test/test_camera_service.py)
  # control.launch.xml's spawners run again when they fail (2026-12-02):
  # the wrapper's rules, and that every spawner in the stack uses it.
  ament_add_pytest_test(test_spawner_retry test/test_spawner_retry.py)
endif()

# config/ holds ros2_controllers.yaml, the single source of truth for the
# controller set. It lived in arm_moveit_config, which meant every runtime
# path depended on that package - and so on all of MoveIt - for one file.
install(DIRECTORY launch config DESTINATION share/${PROJECT_NAME})
# control.launch.xml's spawners run through this (2026-12-02).
install(PROGRAMS scripts/spawner_retry.py DESTINATION lib/${PROJECT_NAME})

ament_package()
