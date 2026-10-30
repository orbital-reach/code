# What things a camera's picture shows, and where in it (D-053, stage 3), on
# /cameras/<id>/objects beside the camera's own topics. For the simulation's
# views, arm_gazebo's sim_view_objects works it out from the twin's truth, as
# tag_detector's /cameras/<id>/tags does for a real camera's printed tags.
# Nothing in front of something else is hidden: an outline is drawn whether
# or not the arm is in the way. Empty when nothing is in view.

std_msgs/Header header     # the camera's optical frame
uint32 width               # the picture's size, pixels
uint32 height
ObjectInView[] objects
