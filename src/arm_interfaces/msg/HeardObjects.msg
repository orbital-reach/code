# Every tagged object a camera has seen since the mission began, and how
# each one sounds now (D-062, D-064), on /station/sound/heard, five times a
# second from the sound node. Seen is kept once seen; an empty list means
# nothing seen yet.

std_msgs/Header header        # frame_id base_link
HeardObject[] objects         # by tag, smallest first
float32 static_volume         # the static's gain now ('static' is a C keyword)
bool muted                    # Options has muted the objects' sounds
int32 card                    # the tag whose card is open; -1 for none

# The arm, as the pans were worked out from it: the way it faces over the
# table (the tcp's bearing from base_link's +x, rad) and its tool point.
bool facing_known
float32 facing
bool tool_known
geometry_msgs/Point tool      # the tcp, base_link
