"""
The parts of urdf_parser_py the station reads, for Station Lite. D-069.

Teleop turns the robot description into a `URDF` object and walks its joints
and links. urdf_parser_py comes with ROS, so Lite carries this: the same
attribute names over Python's own XML reader. Only what the station's code
reads is here (the list is in lite/tests_against_real/test_urdf.py, which
holds every value against the real parser's for each tool's description):

    robot.name, robot.joints, robot.links, robot.joint_map, robot.link_map
    joint.name, .type, .parent, .child, .origin (.xyz, .rpy), .axis,
          .limit (.lower, .upper, .velocity, .effort),
          .mimic (.joint, .multiplier, .offset)
    link.name, .collisions (a list; each .origin and .geometry, which is a
          Box with .size, a Cylinder with .radius and .length, a Sphere with
          .radius, or a Mesh with .filename and .scale)

Teleop tells those shapes apart by which attributes they have, so each
class here has its own and no others, as the real ones do.

A link's visuals are NOT here. On the station only joint_highlight reads
them, to draw RViz markers, and Lite draws the arm itself.
"""

import xml.etree.ElementTree as ET


def _floats(text):
    return [float(v) for v in text.split()] if text is not None else None


def _number(text):
    return float(text) if text is not None else None


class Pose:
    """An <origin>: xyz and rpy, each a list of three or None where not written."""

    def __init__(self, element):
        self.xyz = _floats(element.get('xyz'))
        self.rpy = _floats(element.get('rpy'))

    @property
    def position(self):
        return self.xyz

    @property
    def rotation(self):
        return self.rpy


class JointLimit:
    """A joint's <limit>. lower and upper are 0 where not written, as the real one's."""

    def __init__(self, element):
        self.effort = _number(element.get('effort'))
        self.velocity = _number(element.get('velocity'))
        self.lower = float(element.get('lower', 0.0))
        self.upper = float(element.get('upper', 0.0))


class JointMimic:
    """A joint's <mimic>: it follows `joint`, times `multiplier`, plus `offset`."""

    def __init__(self, element):
        self.joint = element.get('joint')
        self.multiplier = _number(element.get('multiplier'))
        self.offset = _number(element.get('offset'))


def _origin(element):
    found = element.find('origin')
    return Pose(found) if found is not None else None


class Joint:
    """One <joint>."""

    def __init__(self, element):
        self.name = element.get('name')
        self.type = element.get('type')
        self.joint_type = self.type
        self.parent = element.find('parent').get('link')
        self.child = element.find('child').get('link')
        self.origin = _origin(element)
        axis = element.find('axis')
        self.axis = _floats(axis.get('xyz')) if axis is not None else None
        limit = element.find('limit')
        self.limit = JointLimit(limit) if limit is not None else None
        mimic = element.find('mimic')
        self.mimic = JointMimic(mimic) if mimic is not None else None


class Box:
    """A <box>: `size`, its three full lengths."""

    def __init__(self, element):
        self.size = _floats(element.get('size'))


class Cylinder:
    """A <cylinder> along z: `radius` and `length`."""

    def __init__(self, element):
        self.radius = float(element.get('radius'))
        self.length = float(element.get('length'))


class Sphere:
    """A <sphere>: `radius`."""

    def __init__(self, element):
        self.radius = float(element.get('radius'))


class Mesh:
    """A <mesh>: `filename`, and `scale` or None."""

    def __init__(self, element):
        self.filename = element.get('filename')
        self.scale = _floats(element.get('scale'))


_SHAPES = {'box': Box, 'cylinder': Cylinder, 'sphere': Sphere, 'mesh': Mesh}


class Collision:
    """One <collision> of a link: where, and what shape."""

    def __init__(self, element):
        self.name = element.get('name')
        self.origin = _origin(element)
        shape = next(iter(element.find('geometry')))
        self.geometry = _SHAPES[shape.tag](shape)


class Link:
    """One <link>."""

    def __init__(self, element):
        self.name = element.get('name')
        self.collisions = [Collision(c) for c in element.findall('collision')]

    @property
    def collision(self):
        return self.collisions[0] if self.collisions else None


class URDF:
    """A robot description, read."""

    def __init__(self, root):
        self.name = root.get('name')
        self.joints = [Joint(j) for j in root.findall('joint')]
        self.links = [Link(link) for link in root.findall('link')]
        self.joint_map = {j.name: j for j in self.joints}
        self.link_map = {link.name: link for link in self.links}

    @classmethod
    def from_xml_string(cls, xml_string):
        return cls(ET.fromstring(xml_string))

    @classmethod
    def from_xml_file(cls, path):
        return cls(ET.parse(path).getroot())

    def get_root(self):
        children = {j.child for j in self.joints}
        roots = [link.name for link in self.links if link.name not in children]
        assert len(roots) == 1, roots
        return roots[0]
