# One waypoint of an assisted plan (D-053, docs/assisted-mode.md s3).

uint32 id          # the station's own number for it, stable while it exists,
                   # so its status follows it when the list is reordered. Never
                   # given to another waypoint: a reused id inherits "reached"
string object      # the SceneObject.name it is at (/objects)
string action      # 'move_to' (hover above it), 'pick_up' (down to it; the
                   # confirm closes the jaws) or 'put_down' (onto it; the
                   # confirm opens them)
