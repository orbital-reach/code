"""
The arm as RViz's RobotModel draws it, for Station Lite: each link's visuals where it is. D-069.

From a description and joint positions: every `<visual>` of every link,
placed by forward kinematics, in its colour. The kinematics are arm_gazebo's
`sim_scenes.Kinematics`, the same the station's twin places a block in the
jaws with, held against KDL in the station's own test_sim_scenes.py.

A mesh is drawn from its reduced copy in lite/data/meshes
(lite/tools/reduce_meshes.py). Its colour is the visual's material, or the
mesh's own (a Collada texture, averaged), or a light grey.

**Every face is drawn from both sides** (`two_sided`). The reduction's
vertex clustering leaves faces wound the wrong way round and edges shared
by three faces or more: measured 2026-11-28, link5's and the adaptive
gripper's cranks, rockers and fingers are closed and wound alike as made,
and none is once reduced (link4, 151 edges where two faces wind alike).
Culled as facing away, such a face left a hole the user saw ("the arm
seems to have holes in it in places"): 8,053 background pixels inside
the adaptive gripper's arm over 72 views at 640 x 480, and none drawn from
both sides, for 9.5 ms a picture against 6.4.
"""

import math
from pathlib import Path
import xml.etree.ElementTree as ET

import numpy as np
import sim_scenes

from station_lite import view3d

LITE = Path(__file__).resolve().parents[1]
MESH_DIR = LITE / 'data' / 'meshes'
PACKAGE = 'package://'
DEFAULT_RGBA = (0.85, 0.85, 0.85, 1.0)
_meshes = {}


def mesh_file(uri: str) -> Path:
    """Where the reduced copy of a description's mesh is (reduce_meshes.out_path)."""
    if not uri.startswith(PACKAGE):
        raise ValueError(f'{uri}: only package:// meshes are carried')
    package, rest = uri[len(PACKAGE):].split('/', 1)
    return MESH_DIR / package / Path(rest).with_suffix('.npz')


def load_mesh(uri: str):
    """Return (Mesh, colour or None) for a description's mesh filename."""
    if uri not in _meshes:
        with np.load(mesh_file(uri)) as data:
            colour = tuple(float(v) for v in data['color']) if data['color'].size else None
            _meshes[uri] = (view3d.Mesh(data['vertices'].astype(float),
                                        data['faces'].astype(int)), colour)
    return _meshes[uri]


def _numbers(text, default):
    return [float(v) for v in (text or default).split()]


def _origin(element):
    if element is None:
        return np.eye(4)
    rpy = _numbers(element.get('rpy'), '0 0 0')
    return sim_scenes.frame(sim_scenes._rpy(*rpy), _numbers(element.get('xyz'), '0 0 0'))


def _rgba(material, named):
    if material is None:
        return None
    colour = material.find('color')
    if colour is not None:
        return tuple(_numbers(colour.get('rgba'), '1 1 1 1'))
    return named.get(material.get('name'))


class RobotModel:
    """A description's visuals, ready to draw at any joint positions."""

    def __init__(self, urdf: str):
        root = ET.fromstring(urdf)
        named = {m.get('name'): tuple(_numbers(m.find('color').get('rgba'), '1 1 1 1'))
                 for m in root.findall('material') if m.find('color') is not None}
        self.kinematics = sim_scenes.Kinematics(urdf)
        self.links = [link.get('name') for link in root.findall('link')]
        self.visuals = []          # (link, origin, Mesh, rgba)
        for link in root.findall('link'):
            for visual in link.findall('visual'):
                shape = visual.find('geometry')[0]
                rgba = _rgba(visual.find('material'), named)
                if shape.tag == 'mesh':
                    mesh, own = load_mesh(shape.get('filename'))
                    mesh = mesh.scaled(_numbers(shape.get('scale'), '1 1 1'))
                    if rgba is None and own is not None:
                        rgba = own + (1.0,)
                elif shape.tag == 'box':
                    mesh = view3d.box(_numbers(shape.get('size'), '0 0 0'))
                elif shape.tag == 'cylinder':
                    mesh = view3d.cylinder(float(shape.get('radius')), float(shape.get('length')))
                elif shape.tag == 'sphere':
                    mesh = view3d.sphere(float(shape.get('radius')))
                else:
                    continue
                self.visuals.append((link.get('name'), _origin(visual.find('origin')),
                                     mesh, rgba or DEFAULT_RGBA))

    def link_poses(self, positions: dict) -> dict:
        """{link: 4 x 4 pose in the root's frame} at `positions` ({joint: value})."""
        return {link: self.kinematics.link_pose(link, positions) for link in self.links}

    def items(self, positions: dict, poses=None) -> list:
        """The arm's visuals at `positions`, as view3d Items."""
        poses = poses if poses is not None else self.link_poses(positions)
        return [view3d.Item(mesh, poses[link] @ origin, rgba, two_sided=True)
                for link, origin, mesh, rgba in self.visuals]


def hfov_of(urdf: str) -> dict:
    """{camera link: (hfov, width, height, rate, near, far)}: a description's Gazebo cameras."""
    out = {}
    for gazebo in ET.fromstring(urdf).findall('gazebo'):
        for sensor in gazebo.findall('sensor'):
            camera = sensor.find('camera')
            if sensor.get('type') != 'camera' or camera is None:
                continue
            out[gazebo.get('reference')] = (
                float(camera.findtext('horizontal_fov', '1.0')),
                int(camera.findtext('image/width', '320')),
                int(camera.findtext('image/height', '240')),
                float(sensor.findtext('update_rate', '10')),
                float(camera.findtext('clip/near', '0.02')),
                float(camera.findtext('clip/far', '8.0')))
    return out


def angle_wrap(value: float) -> float:
    return math.atan2(math.sin(value), math.cos(value))
