# One printed tag seen in one picture (D-042, docs/fiducial-tags.md).
# Always inside a TagDetections, whose header says which camera and when.

int32 id                # the tag's number in its family (36h11: 0-586).
                        # What it is on is in arm_vision's config/tags.yaml

# Its four corners in the picture, in pixels, in the order the tag was
# printed: top-left, top-right, bottom-right, bottom-left. The first one is
# the tag's "up", whichever way it is turned in the picture.
float32[4] corners_x
float32[4] corners_y
float32 side_px         # mean edge of the black square in the picture: the
                        # number that says whether a tag is big enough to read

float32 size_m          # the black square's printed edge, from tags.yaml;
                        # 0 for a tag the catalog does not list

# Where the tag is, in the camera's optical frame (header.frame_id): +z out
# of the lens, +x right, +y down. The tag's own frame is +x to its right,
# +y to its top, +z out of its face, origin at its centre. Only with
# has_pose: the camera_info must carry a calibration and the tag a size.
bool has_pose
geometry_msgs/Pose pose
float32 reproj_px       # how far the corners land from where that pose puts
                        # them, RMS pixels; a large one is a pose not to trust
float32 ambiguity       # the pose's corner error over the other pose a flat
                        # square can have: 0 is one clear answer, near 1 is a
                        # coin toss between two TILTS. Above 0.3, take the
                        # tag's tilt from what it lies on, not from this; its
                        # position and its turn in its own plane hold up
                        # better (docs/fiducial-tags.md s4, measured)
