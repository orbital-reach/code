# The waypoints of an assisted plan, in the order they are to be visited
# (D-053). The station sends the whole list, latched, on
# /arm_teleop/assist/plan whenever it changes; an empty list is no plan.
# cartesian_teleop owns the motion along it.

std_msgs/Header header
AssistWaypoint[] waypoints
