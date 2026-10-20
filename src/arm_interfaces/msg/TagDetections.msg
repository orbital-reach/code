# Every printed tag found in one picture (D-042, docs/fiducial-tags.md).
# arm_vision's tag_detector publishes one per picture it looks at on
# /cameras/<id>/tags, EMPTY when none are in view, so a quiet topic means the
# detector has stopped, never "nothing there".

std_msgs/Header header  # the picture's own stamp and frame (<id>_optical_frame)
uint32 width            # the picture's size, pixels
uint32 height
float32 detect_ms       # how long finding and locating took on this picture

TagDetection[] tags     # by id, smallest first
