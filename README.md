# mr_roboto-capstone-fall26
Repo for the Nickijack Elementary space-themed trailer refurbishment capstone project

## layout

arm_ws/                             \
├── src/                             \
&nbsp;    ├── arm_description/             \
&nbsp;&nbsp;    	├── launch/                  \
&nbsp;&nbsp;&nbsp;		└── display.launch.xml/      \
&nbsp;&nbsp;    	├── urdf/                    \
&nbsp;&nbsp;&nbsp;		├── arm.ros2_control.xacro/  \
&nbsp;&nbsp;&nbsp;		└── arm.urdf.xacro/          \
&nbsp;&nbsp;    	└── rviz/                    \
&nbsp;&nbsp;&nbsp;		└── view_arm.rviz/ \
&nbsp;    ├── arm_bringup/ \
&nbsp;&nbsp;    	└── launch/ \
&nbsp;&nbsp;&nbsp;		└── control.launch.xml/ \
&nbsp;    ├── arm_control/ \
&nbsp;&nbsp;    	└── config/ \
&nbsp;&nbsp;&nbsp;		└── arm_controllers.yaml/ \
&nbsp;    ├── arm_teleop/ \
&nbsp;&nbsp;    	└── arm_teleop/ \
&nbsp;    └── arm_gazebo/ \
 └── scripts/ \
&nbsp;    └── install_deps.sh/ \

*assume all package.xmls and Cmakelist.txt are configured so things currently build properly. \
**i believe all of the above packages have Cmakelists.txt except arm_teleop, which only has package.xml -- if this is important, pls verify with me \
