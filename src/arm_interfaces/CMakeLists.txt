cmake_minimum_required(VERSION 3.8)
project(arm_interfaces)

find_package(ament_cmake REQUIRED)
find_package(rosidl_default_generators REQUIRED)

rosidl_generate_interfaces(${PROJECT_NAME}
  "msg/Blink.msg"
  "msg/StripLight.msg"
  "msg/LightScene.msg"
  "msg/ArmContact.msg"
)

ament_export_dependencies(rosidl_default_runtime)
ament_package()
