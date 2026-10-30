"""Which things a camera's picture shows, for right-clicking them (D-053, stage 3).

A SIMULATION view's /cameras/<id>/objects (arm_interfaces/ObjectsInView,
from arm_gazebo's sim_view_objects) says where each thing of the scene is in
its picture. The bridge turns each message into a ThingsView here, so nothing
in ui/ imports a message type; a tile outlines the things, and a right-click
on one offers it as a waypoint (ui/views.py CamerasView).

A real camera's things are its printed tags (cameras/tags.py): a tag's
object is named `tag_<n>` on /objects, as the tag localiser will publish it.
"""

from dataclasses import dataclass

TAG_PREFIX = 'tag_'


@dataclass(frozen=True)
class ThingInView:
    name: str
    kind: str                  # 'object' or 'place'
    outline: tuple             # ((u, v), ...) picture pixels, round the thing
    distance: float = 0.0

    def bounds(self):
        us = [u for u, _ in self.outline]
        vs = [v for _, v in self.outline]
        return min(us), min(vs), max(us), max(vs)


@dataclass(frozen=True)
class ThingsView:
    width: int
    height: int
    things: tuple = ()


def objects_topic(camera) -> str:
    return f'{camera.namespace}/objects'


def view_from_msg(msg) -> ThingsView:
    """Translate an arm_interfaces/ObjectsInView at the bridge's boundary."""
    things = tuple(ThingInView(str(o.name), str(o.kind),
                               tuple(zip(map(float, o.xs), map(float, o.ys))),
                               float(o.distance)) for o in msg.objects)
    return ThingsView(int(msg.width), int(msg.height), things)


def tag_object(tag_id: int) -> str:
    """The /objects name of the thing tag `tag_id` is on."""
    return f'{TAG_PREFIX}{tag_id}'


def tag_of(name: str):
    """The tag number a `tag_<n>` object name carries, or None."""
    if name.startswith(TAG_PREFIX) and name[len(TAG_PREFIX):].isdigit():
        return int(name[len(TAG_PREFIX):])
    return None
