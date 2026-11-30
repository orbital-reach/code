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
  # Every object in scene_objects.yaml can be reached and gripped.
  ament_add_pytest_test(test_scene_objects test/test_scene_objects.py)

  # The enclosure cameras only work if cameras.yaml, arm.urdf.xacro and
  # sim.launch.xml all agree about them, and all three failures look like a
  # tile stuck on STANDBY. This holds them together.
  ament_add_pytest_test(test_sim_cameras test/test_sim_cameras.py)
  # A mission's scene in the twin (D-038): the rules, the jaws against the
  # URDF, and every scene file against what the arm can reach.
  ament_add_pytest_test(test_sim_scenes test/test_sim_scenes.py)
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
# enclosure.yaml moved to arm_description: it describes a physical box the
# real arm also stands in, and the teleop guard needs it on hardware where
# this package is not installed at all. Resolved through the ament index so
# this does not depend on the source layout.
find_package(arm_description REQUIRED)
# arm_description_DIR is <prefix>/share/arm_description/cmake, so ../config
# is the installed config dir.
set(ENCLOSURE_YAML ${arm_description_DIR}/../config/enclosure.yaml)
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
# The twin's world: the walled one without gravity or contact reports, and
# with a 10 ms step. Derived from the file above rather than from the xacro, so
# the twin's walls are the sim's walls by construction. scripts/twin_description.py
# says why each change; twin.launch.xml uses it.
set(WORLD_TWIN_SDF ${CMAKE_CURRENT_BINARY_DIR}/arm_world_twin.sdf)
set(TWIN_TOOL ${CMAKE_CURRENT_SOURCE_DIR}/scripts/twin_description.py)
add_custom_command(
  OUTPUT ${WORLD_TWIN_SDF}
  COMMAND python3 ${TWIN_TOOL} world --from ${WORLD_SDF} -o ${WORLD_TWIN_SDF}
  DEPENDS ${WORLD_SDF} ${TWIN_TOOL}
  COMMENT "Deriving arm_world_twin.sdf from arm_world.sdf"
  VERBATIM)
add_custom_target(arm_world ALL DEPENDS ${WORLD_SDF} ${WORLD_OPEN_SDF} ${WORLD_TWIN_SDF})
install(FILES ${WORLD_SDF} ${WORLD_OPEN_SDF} ${WORLD_TWIN_SDF}
        DESTINATION share/${PROJECT_NAME}/worlds)

# The graspable objects on the enclosure floor. A separate model file rather
# than more of the world, so sim.launch.xml can spawn them or not
# (objects:=false) without doubling the number of prebuilt worlds.
set(SCENE_XACRO ${CMAKE_CURRENT_SOURCE_DIR}/models/scene_objects.sdf.xacro)
set(SCENE_YAML ${CMAKE_CURRENT_SOURCE_DIR}/config/scene_objects.yaml)
set(SCENE_SDF ${CMAKE_CURRENT_BINARY_DIR}/scene_objects.sdf)
add_custom_command(
  OUTPUT ${SCENE_SDF}
  COMMAND xacro ${SCENE_XACRO} scene_config:=${SCENE_YAML}
          enclosure_config:=${ENCLOSURE_YAML} -o ${SCENE_SDF}
  DEPENDS ${SCENE_XACRO} ${SCENE_YAML} ${ENCLOSURE_YAML}
  COMMENT "Expanding scene_objects.sdf.xacro -> scene_objects.sdf"
  VERBATIM)
add_custom_target(scene_objects ALL DEPENDS ${SCENE_SDF})
install(FILES ${SCENE_SDF} DESTINATION share/${PROJECT_NAME}/models)

install(DIRECTORY worlds launch config DESTINATION share/${PROJECT_NAME})

# enclosure_markers moved to arm_teleop (it has no Gazebo dependency and the
# real arm wants its walls drawn too). scene_object_markers stays: it needs the
# gz pose bridge and has no hardware analogue.
# sim_scenes.py is imported by twin_scene.py as a sibling, as twin_description
# is by twin_follower, so it goes in the same place. Scene files are under
# config/sim_scenes/, installed with config/ above.
install(PROGRAMS
  scripts/backdrops.py
  scripts/scene_object_markers.py
  scripts/sim_scenes.py
  scripts/sim_objects.py
  scripts/sim_view_objects.py
  scripts/twin_description.py
  scripts/twin_follower.py
  scripts/twin_scene.py
  DESTINATION lib/${PROJECT_NAME})

ament_package()
