"""The objects assisted mode knows about, drawn in the ARM VIEW (D-053).

/objects (`arm_interfaces/SceneObjects`) says where each thing the arm may
pick up, or put something on, is: from the twin's own truth on the screen
arm, from the cameras' tags on the real one. The bridge turns each message
into markers here and publishes them on OBJECTS_MARKERS_TOPIC, which
station_arm.rviz draws: a box or a cylinder of the thing's size, or its
STL/OBJ when a teacher gave one (objects/shape.py), and its name above it.

**What is shown is what /objects said last, and only while it is still
saying it.** Each message is the whole list, so a marker array starts with
DELETEALL; and when /objects falls silent for QUIET_S the markers are
cleared, so a stopped feeder does not leave things floating where they were.

Colours: the object's own; a held one is outlined green; a measured one (a
tag, error_m > 0) is drawn a little see-through, since its place is a
measurement and not the truth.

**PATH's waypoints are drawn too** (D-053, stage 3): a disc over each one's
thing in its purpose's colour, its number on it, stacked when a thing has
more than one.
"""

from geometry_msgs.msg import Point, Pose, Vector3
from std_msgs.msg import ColorRGBA
from visualization_msgs.msg import Marker, MarkerArray

OBJECTS_TOPIC = '/objects'
OBJECTS_MARKERS_TOPIC = '/station/objects/markers'
QUIET_S = 2.0
LABEL_HEIGHT = 0.018
# A text marker's space width, in scale.x. Left at 0, RViz keeps the one it
# set when it first drew the marker, as wide as a letter A 1 m tall, so a
# label's words land far apart and mostly off the view (station-gui-testing.md
# s4). 0.4 of the letter height was chosen by eye in the ARM VIEW, 2026-11-11.
LABEL_SPACE = 0.4 * LABEL_HEIGHT
LABEL_GAP = 0.02
OBJECT_COLOUR = ColorRGBA(r=0.95, g=0.55, b=0.15, a=1.0)
PLACE_COLOUR = ColorRGBA(r=0.55, g=0.6, b=0.7, a=0.6)
HELD_COLOUR = ColorRGBA(r=0.29, g=0.87, b=0.5, a=1.0)
LABEL_COLOUR = ColorRGBA(r=0.89, g=0.91, b=0.94, a=1.0)
MEASURED_ALPHA = 0.7


def _rotate(q, v):
    """Rotate vector v by unit quaternion q (geometry_msgs)."""
    x, y, z, w = q.x, q.y, q.z, q.w
    # v' = v + 2w(u x v) + 2 u x (u x v), u = (x, y, z)
    cx, cy, cz = y * v[2] - z * v[1], z * v[0] - x * v[2], x * v[1] - y * v[0]
    ccx, ccy, ccz = y * cz - z * cy, z * cx - x * cz, x * cy - y * cx
    return (v[0] + 2 * (w * cx + ccx), v[1] + 2 * (w * cy + ccy), v[2] + 2 * (w * cz + ccz))


def _colour(obj):
    c = obj.color if obj.color.a > 0 else (OBJECT_COLOUR if obj.kind == 'object' else PLACE_COLOUR)
    c = ColorRGBA(r=c.r, g=c.g, b=c.b, a=c.a)
    if obj.error_m > 0:
        c.a = min(c.a, MEASURED_ALPHA)
    return c


def object_markers(objects):
    """The MarkerArray drawing one SceneObjects message."""
    out = MarkerArray()
    clear = Marker()
    clear.action = Marker.DELETEALL
    out.markers.append(clear)
    for n, obj in enumerate(objects.objects):
        body = Marker()
        body.header = objects.header
        body.ns = 'objects'
        body.id = n
        body.action = Marker.ADD
        body.pose = Pose(position=Point(x=obj.pose.position.x, y=obj.pose.position.y,
                                        z=obj.pose.position.z),
                         orientation=obj.pose.orientation)
        body.color = HELD_COLOUR if obj.held else _colour(obj)
        if obj.shape == 'mesh' and obj.mesh:
            body.type = Marker.MESH_RESOURCE
            body.mesh_resource = obj.mesh
            s = obj.mesh_scale or 1.0
            body.scale = Vector3(x=s, y=s, z=s)
            # The mesh's own origin is wherever its CAD program put it: move it
            # so the mesh's box centre lands on the object's centre.
            off = _rotate(obj.pose.orientation,
                          (-obj.mesh_centre.x * s, -obj.mesh_centre.y * s, -obj.mesh_centre.z * s))
            body.pose.position.x += off[0]
            body.pose.position.y += off[1]
            body.pose.position.z += off[2]
        else:
            body.type = Marker.CYLINDER if obj.shape == 'cylinder' else Marker.CUBE
            body.scale = Vector3(x=max(obj.size.x, 1e-3), y=max(obj.size.y, 1e-3),
                                 z=max(obj.size.z, 1e-3))
        out.markers.append(body)

        label = Marker()
        label.header = objects.header
        label.ns = 'object_labels'
        label.id = n
        label.action = Marker.ADD
        label.type = Marker.TEXT_VIEW_FACING
        label.text = obj.name.replace('_', ' ')
        label.pose.position.x = obj.pose.position.x
        label.pose.position.y = obj.pose.position.y
        label.pose.position.z = obj.pose.position.z + obj.size.z / 2.0 + LABEL_GAP
        label.pose.orientation.w = 1.0
        label.scale.x = LABEL_SPACE
        label.scale.z = LABEL_HEIGHT
        label.color = LABEL_COLOUR
        out.markers.append(label)
    return out


# PATH's waypoints over their things (D-053), the station's purpose colours.
WAYPOINT_COLOURS = {'move_to': ColorRGBA(r=0.22, g=0.74, b=0.97, a=1.0),
                    'pick_up': ColorRGBA(r=0.98, g=0.75, b=0.14, a=1.0),
                    'put_down': ColorRGBA(r=0.29, g=0.87, b=0.5, a=1.0)}
WAYPOINT_SIZE = 0.022
WAYPOINT_GAP = 0.035
WAYPOINT_NUMBER = ColorRGBA(r=0.02, g=0.03, b=0.06, a=1.0)


def waypoint_markers(objects, waypoints):
    """Markers for PATH's waypoints (assist.waypoints.Waypoint) over their things."""
    out = []
    by_name = {o.name: o for o in objects.objects}
    stacked = {}
    for number, w in enumerate(waypoints, start=1):
        obj = by_name.get(w.object)
        if obj is None:
            continue
        k = stacked.get(w.object, 0)
        stacked[w.object] = k + 1
        z = (obj.pose.position.z + obj.size.z / 2.0 + LABEL_GAP + LABEL_HEIGHT
             + WAYPOINT_GAP * (k + 1))
        disc = Marker()
        disc.header = objects.header
        disc.ns = 'waypoints'
        disc.id = 2 * number
        disc.action = Marker.ADD
        disc.type = Marker.SPHERE
        disc.pose.position.x = obj.pose.position.x
        disc.pose.position.y = obj.pose.position.y
        disc.pose.position.z = z
        disc.pose.orientation.w = 1.0
        disc.scale = Vector3(x=WAYPOINT_SIZE, y=WAYPOINT_SIZE, z=WAYPOINT_SIZE)
        disc.color = WAYPOINT_COLOURS.get(w.action, LABEL_COLOUR)
        label = Marker()
        label.header = objects.header
        label.ns = 'waypoints'
        label.id = 2 * number + 1
        label.action = Marker.ADD
        label.type = Marker.TEXT_VIEW_FACING
        label.text = str(number)
        label.pose = Pose(position=Point(x=disc.pose.position.x, y=disc.pose.position.y,
                                         z=z + WAYPOINT_SIZE), orientation=disc.pose.orientation)
        label.scale.x = LABEL_SPACE
        label.scale.z = LABEL_HEIGHT
        label.color = LABEL_COLOUR
        out += [disc, label]
    return out


def cleared():
    """A MarkerArray that takes every object off the view."""
    out = MarkerArray()
    clear = Marker()
    clear.action = Marker.DELETEALL
    out.markers.append(clear)
    return out


class ObjectsWatch:
    """When to clear the drawing: /objects quiet for QUIET_S. Pure: the clock is passed in."""

    def __init__(self, quiet_s=QUIET_S):
        self.quiet_s = quiet_s
        self._last = None

    def saw(self, now) -> None:
        self._last = now

    def due_clear(self, now) -> bool:
        """True once, the first tick after the topic has been quiet long enough."""
        if self._last is not None and now - self._last >= self.quiet_s:
            self._last = None
            return True
        return False
