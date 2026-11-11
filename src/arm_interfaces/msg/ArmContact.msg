# The arm pushing on something, as its hardware layer sees it (D-036).
# mycobot_bridge publishes it on /arm/contact, transient-local, depth 1:
# NONE once detection is running, then once per change of level. Nothing
# else publishes it, so on mock hardware and in Gazebo it stays silent.
# docs/mycobot-hardware.md section 14 has how it is decided.

string level            # NONE; CONTACT, a notice while the arm keeps going;
                        # or HARD, on which teleop stops until STOP is pressed
string joint            # the joint whose readings decided it; empty with NONE
string why              # current, gap, or current+gap, from the servo bus;
                        # rest, from the rest check (D-066); empty with NONE
float64 current         # that joint's current then, in the servo's own units
float64 gap             # the arm's goal minus where that joint was, rad

# With HARD: where the arm was, by joint name, for teleop to command so the
# servos stop pushing. Joints the servo bus cannot read (the myCobot's 4
# and 5) carry their last command; a rest check's HARD carries all six as
# read. Empty with NONE and CONTACT.
string[] hold_name
float64[] hold_position
