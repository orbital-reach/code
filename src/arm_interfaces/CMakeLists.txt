cmake_minimum_required(VERSION 3.8)
project(arm_interfaces)

find_package(ament_cmake REQUIRED)
find_package(rosidl_default_generators REQUIRED)
find_package(geometry_msgs REQUIRED)
find_package(std_msgs REQUIRED)
find_package(builtin_interfaces REQUIRED)

rosidl_generate_interfaces(${PROJECT_NAME}
  "msg/Blink.msg"
  "msg/StripLight.msg"
  "msg/LightScene.msg"
  "msg/ArmContact.msg"
  "msg/TagDetection.msg"
  "msg/TagDetections.msg"
  "msg/SceneState.msg"
  "msg/ScenePart.msg"
  "msg/SceneLook.msg"
  "msg/SceneObject.msg"
  "msg/SceneObjects.msg"
  "msg/AssistWaypoint.msg"
  "msg/AssistPlan.msg"
  "msg/AssistState.msg"
  "msg/ObjectInView.msg"
  "msg/ObjectsInView.msg"
  "msg/HeardObject.msg"
  "msg/HeardObjects.msg"
  "msg/Vibration.msg"
  "msg/ImuSamples.msg"
  "msg/PanelLights.msg"
  "msg/MissionClock.msg"
  "srv/SimEdit.srv"
  DEPENDENCIES builtin_interfaces geometry_msgs std_msgs
)

ament_export_dependencies(rosidl_default_runtime)
ament_package()
