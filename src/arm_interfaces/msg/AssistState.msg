# How an assisted plan stands (D-053), from cartesian_teleop, latched, on
# /arm_teleop/assist/state whenever any of it changes.

std_msgs/Header header
bool active          # the arm is in ASSIST: the stick moves it along the leg
bool paused          # a plan is held but the operator has the arm (manual)
int32 target         # index in the plan of the waypoint the leg goes to; -1 none
string phase         # 'idle' (no plan), 'planning', 'travelling' (on the leg),
                     # 'arrived' (waiting for the confirm), 'blocked' (no leg to
                     # the target), 'done' (every waypoint reached); and for a
                     # thing only a fixed camera has seen (D-075), 'looking'
                     # (going to look, or looking) and 'not_found' (not where
                     # the arm looked: LOOK AROUND, or FLY IT YOURSELF)
float32 progress     # 0 at the leg's start, 1 at the waypoint
string message       # one line for the operator

# One entry per waypoint of the plan, in its order.
uint32[] ids
string[] status      # 'pending', 'current', 'reached' or 'unreachable'
string[] reasons     # why it is unreachable, else ''

string held          # what the plan picked up and has not put down; '' none
