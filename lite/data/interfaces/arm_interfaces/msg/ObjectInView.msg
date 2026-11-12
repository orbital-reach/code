# One thing in one camera's picture (D-053, stage 3). Always inside an
# ObjectsInView, whose header says which camera.

string name         # its SceneObject.name on /objects
string kind         # 'object' or 'place', as there
float32[] xs        # its outline in the picture, pixels: the corners of its
float32[] ys        # box as the camera sees them, in order round (a convex hull)
float32 distance    # from the lens to its centre, metres
