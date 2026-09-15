cmake_minimum_required(VERSION 3.8)
project(arm_gazebo)

if(CMAKE_COMPILER_IS_GNUCXX OR CMAKE_CXX_COMPILER_ID MATCHES "Clang")
  add_compile_options(-Wall -Wextra -Wpedantic)
endif()

find_package(ament_cmake REQUIRED)

if(BUILD_TESTING)
  find_package(ament_lint_auto REQUIRED)
  set(ament_cmake_copyright_FOUND TRUE)
  set(ament_cmake_cpplint_FOUND TRUE)
  ament_lint_auto_find_test_dependencies()

  # Asserts the derived teleop bounds in enclosure.yaml stay in sync with the
  # interior box the Gazebo walls are generated from.
  find_package(ament_cmake_pytest REQUIRED)
  ament_add_pytest_test(test_enclosure_consistency test/test_enclosure_consistency.py)
endif()

# Expand the world at BUILD time rather than in the launch file.
#
# The obvious approach - xacro in a $(command ...) piped into gz_server's
# world_sdf_string - does not work: XML launch tries to YAML-parse parameter
# values, and an SDF document is not valid YAML ("Unable to parse the value of
# parameter world_sdf_string as yaml"). Expanding here also means the world is
# a real artifact you can open and validate with `gz sdf -k`.
find_package(xacro REQUIRED)
set(WORLD_XACRO ${CMAKE_CURRENT_SOURCE_DIR}/worlds/arm_world.sdf.xacro)
set(ENCLOSURE_YAML ${CMAKE_CURRENT_SOURCE_DIR}/config/enclosure.yaml)
set(WORLD_SDF ${CMAKE_CURRENT_BINARY_DIR}/arm_world.sdf)
add_custom_command(
  OUTPUT ${WORLD_SDF}
  COMMAND xacro ${WORLD_XACRO} enclosure_config:=${ENCLOSURE_YAML} -o ${WORLD_SDF}
  DEPENDS ${WORLD_XACRO} ${ENCLOSURE_YAML}
  COMMENT "Expanding arm_world.sdf.xacro -> arm_world.sdf"
  VERBATIM)
# The same world with no enclosure. The walls are real collision geometry, so
# switching the teleop guard off at runtime cannot get the arm past them -
# reaching further needs a world that does not contain them. Built here rather
# than expanded at launch for the same reason the walled one is: XML launch
# cannot pass an SDF document as a parameter value.
set(WORLD_OPEN_SDF ${CMAKE_CURRENT_BINARY_DIR}/arm_world_open.sdf)
add_custom_command(
  OUTPUT ${WORLD_OPEN_SDF}
  COMMAND xacro ${WORLD_XACRO} enclosure_config:=${ENCLOSURE_YAML} walls:=false
          -o ${WORLD_OPEN_SDF}
  DEPENDS ${WORLD_XACRO} ${ENCLOSURE_YAML}
  COMMENT "Expanding arm_world.sdf.xacro -> arm_world_open.sdf (no walls)"
  VERBATIM)
add_custom_target(arm_world ALL DEPENDS ${WORLD_SDF} ${WORLD_OPEN_SDF})
install(FILES ${WORLD_SDF} ${WORLD_OPEN_SDF}
        DESTINATION share/${PROJECT_NAME}/worlds)

install(DIRECTORY worlds launch config DESTINATION share/${PROJECT_NAME})

install(PROGRAMS
  scripts/enclosure_markers.py
  DESTINATION lib/${PROJECT_NAME})

ament_package()
