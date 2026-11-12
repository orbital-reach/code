# One shape the twin draws and nothing touches (D-050): a part of the
# scenery, the sky, the ground, the floor grid, or of a thing's decoration.
# As arm_gazebo's sim_scenes.Part, which is what the twin turns into SDF.

string owner                 # SceneLook.groups' name, or a thing's (SceneState.names)
string shape                 # 'box', 'cylinder' or 'sphere'
geometry_msgs/Vector3 size   # a box's sides; a cylinder's diameter (x) and length (z);
                             # a sphere's diameter (x). Gazebo reads no more than that.
geometry_msgs/Point xyz      # in its owner's frame: a group's xyz and yaw, a thing's centre and yaw
geometry_msgs/Vector3 rpy    # roll, pitch, yaw: SDF's, fixed axes
std_msgs/ColorRGBA rgba
bool glow                    # lit by itself, as the twin's emissive parts are
