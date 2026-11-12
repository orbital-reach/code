# The open mission's simulation scene, as the twin plays it (D-038, D-050).
# arm_gazebo's twin_scene publishes it on /station/sim_scene/state while the
# twin runs: when anything in it moves or changes, and once a second
# besides. Nothing is published while no twin runs, so a quiet topic means
# "no simulation", never "an empty scene".
#
# The lists below are one entry per thing, in the same order: the scene's
# platforms first, then its blocks. Lengths in metres, in base_link (the
# twin's world frame).

std_msgs/Header header
string scene                # the scene file's name; '' = the default world, nothing added
string label                # its own name for itself, e.g. "Block stacking"
uint32 generation           # +1 each time the scene is built, so a reset can be seen

string[] names              # e.g. red_block, pad
string[] kinds              # 'platform' (stays put) or 'block' (can be picked up)
string[] shapes             # 'box' or 'cylinder'
geometry_msgs/Point[] centres
float64[] yaws              # about z, rad
geometry_msgs/Vector3[] sizes   # the bounding box; a cylinder's x and y are its diameter
std_msgs/ColorRGBA[] colors
bool[] visible              # false: the scene draws it only as decoration parts, or not at all
int32[] tags                # its printed tag's number, as the station's objects have
                            # them (D-062): its card and its sound; -1 for none

string held                 # the block between the jaws; '' = none
bool has_goal
bool goal_met               # the goal's tower is built: the twin's green light is on
string goal_platform        # where the goal's tower goes; '' without a goal
uint32 goal_count           # how many blocks high it must be
string[] tower              # the goal's tower as it stands, bottom first

# How the scene looks (D-050): what block code can change.
std_msgs/ColorRGBA sky      # a = 0: no sky, the world's own grey
std_msgs/ColorRGBA ground   # a = 0: no ground sheet
string light                # sim_scenes.LIGHTS: day, sunset, night, dark; or 'colour'
std_msgs/ColorRGBA light_colour   # the colour, when light is 'colour'
bool flashlight             # the gripper's flashlight is on
