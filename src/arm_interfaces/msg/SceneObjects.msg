# Every object the station knows the place of (D-053), on /objects.
# Published by whatever knows: arm_gazebo's sim_objects from the twin's truth
# while the screen arm runs a scene, the tag localiser on the real arm. Each
# message is the whole list, so an object missing from it is gone; an empty
# list means nothing known, a quiet topic means no feeder.

std_msgs/Header header       # frame_id base_link
SceneObject[] objects        # by name
