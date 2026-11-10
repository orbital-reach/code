# One tagged object a camera has seen, as the sound node hears it (D-062,
# D-064). Always inside a HeardObjects. The radar and the sound finder draw
# exactly this, so what they show is what the speakers play.

int32 tag                     # its printed tag's number
bool placed                   # whether `position` is known
geometry_msgs/Point position  # its centre in base_link, where last placed
bool scanned                  # its card has been opened since the mission began
bool has_sound                # its object has a sound
float32 volume                # the gain its sound plays at now; 0 silent
float32 clarity               # 0 muffled under static, 1 as recorded
float32 pan                   # -1 the left speaker, 0 both, 1 the right
bool in_view                  # a camera has seen its tag within the last second (2026-11-10)
