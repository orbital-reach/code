# One thing the arm may pick up, or put something on (D-053). Always inside a
# SceneObjects, whose header says the frame (base_link) and when.
#
# The same shape whoever filled it: the simulation's own truth (the twin,
# source 'sim') or a camera that saw its printed tag (source = the camera's
# id). The assisted planner reads only this, so it cannot tell which, and
# moving from the sim to the real arm changes the feeder, not the planner.

string name                  # stable while it exists: the sim's thing name, or 'tag_<n>'
int32 tag_id                 # its printed tag's number; -1 for none (a sim block)
string source                # 'sim', or the id of the camera that last placed it
string kind                  # 'object' (can be picked up) or 'place' (things go on it)

# Where it is: the centre of its bounding box, and its axes, in the
# SceneObjects header's frame. size is that box's sides along those axes.
geometry_msgs/Pose pose
geometry_msgs/Vector3 size

string shape                 # 'box', 'cylinder' (diameter = size.x, length = size.z) or 'mesh'
string mesh                  # a file:// STL or OBJ when shape is 'mesh', else ''
float64 mesh_scale           # multiply the mesh's own units by this for metres (mm: 0.001)
geometry_msgs/Point mesh_centre  # the mesh's bounding-box centre in its own units, so it
                                 # can be drawn centred on pose

std_msgs/ColorRGBA color     # how to draw it; a = 0: the drawer chooses

bool held                    # it is between the jaws now
builtin_interfaces/Time seen # when its pose was last measured (the sim: now)
float32 error_m              # how far off its position may be, metres; 0 for the sim's truth
