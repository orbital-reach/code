# How the twin's world looks, beyond the things SceneState lists (D-050):
# what block code's stage draws so that it matches the SIMULATION views.
# arm_gazebo's twin_scene publishes it latched on /station/sim_scene/look
# whenever any of it changes: a background, the grid, the walls, a thing
# added or recoloured, another mission. Nothing while no twin runs.
#
# Every scenery, sky, ground and grid model is a group, placed at its xyz
# and turned by its yaw; each thing's decoration parts ride with the thing,
# from where SceneState says it is.

std_msgs/Header header
string background            # the last background asked for; '' = the mission's own
bool walls                   # the enclosure's walls are drawn in the twin
string[] groups              # e.g. sky, ground, scenery, grid
geometry_msgs/Point[] group_xyz
float64[] group_yaws
ScenePart[] parts
