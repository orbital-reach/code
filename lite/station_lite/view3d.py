"""
A 3D picture drawn with Qt's painter, for Station Lite's views. D-069.

The station's ARM VIEW is RViz and its SIMULATION views are Gazebo's cameras,
both drawn on the graphics card. Lite has no card it can count on (a school
laptop's driver is unknown), so it draws with QPainter: numpy turns and
projects every triangle, drops those facing away, and fills them far to near
(the painter's algorithm), each flat-shaded by one light. Measured on the
OptiPlex in docs/station-lite.md s6: about 6,000 triangles in 10 ms a frame.

What a depth sort without a depth buffer gets wrong, and how it is kept small:

- **Two things touching can swap for a moment** (a block between the jaws).
  Accepted: it is a child's view of a toy, not a measurement.
- **A big flat face sorts by its middle**, which can be nearer than what
  stands on it. So the floor, the sky and the sheet a scene lays on the floor
  go in the BACK layer, drawn before everything else, and the walls' faces
  are cut into tiles (`box(..., tiles=n)`) so that each sorts on its own.
- **A triangle with a corner behind the camera is dropped**, not clipped.
  With the walls in tiles, what goes is a tile at the picture's edge. An
  item marked `clip` is cut at the near plane instead (`_clip_near`): a
  scene's ground and sky (scene_view.py), a few huge triangles that are
  nearly always partly behind the ARM VIEW's camera, and were never drawn
  there until clipped (2026-11-28: none of six, from its default view).

A translucent thing (alpha under 1) is drawn from both sides, blended over
what is behind it. Nothing here knows about ROS.
"""

from dataclasses import dataclass, field
import math

import numpy as np
from PyQt5.QtCore import QPointF, QRectF, Qt
from PyQt5.QtGui import QColor, QPainter, QPolygonF

# Layers, drawn in this order: each is sorted by depth on its own. SKY
# is a scene's sky, behind even its ground.
SKY, FLOOR, BACK, FRONT = -2, -1, 0, 1
# With no lights given: one white light from the eye, as RViz's, and this much
# light everywhere besides.
AMBIENT = 0.38


@dataclass
class Mesh:
    """Triangles in their own frame: vertices (n x 3), faces (m x 3) wound outward."""

    vertices: np.ndarray
    faces: np.ndarray

    def scaled(self, scale) -> 'Mesh':
        return Mesh(self.vertices * np.asarray(scale, float), self.faces)


@dataclass
class Item:
    """A mesh where it is (4 x 4, in the world), in a colour (RGBA, 0-1)."""

    mesh: Mesh
    pose: np.ndarray
    rgba: tuple
    layer: int = FRONT
    glow: bool = False          # lit by itself: no shading
    two_sided: bool = False
    clip: bool = False          # cut at the near plane, not dropped (above)


def _grid(n):
    """Faces for an (n+1) x (n+1) grid of vertices, row by row."""
    out = []
    for i in range(n):
        for j in range(n):
            a = i * (n + 1) + j
            b, c, d = a + 1, a + n + 1, a + n + 2
            out += [(a, b, d), (a, d, c)]
    return out


def box(size, tiles=1) -> Mesh:
    """A box centred on its frame; each face cut into tiles x tiles squares."""
    hx, hy, hz = (float(v) / 2.0 for v in size)
    n = max(1, int(tiles))
    s = np.linspace(-1.0, 1.0, n + 1)
    vertices, faces = [], []
    # Each face: its fixed axis and sign, and the two axes across it, chosen
    # so that (u, v, outward) is right-handed and the faces wind outward.
    for axis, sign, u, v in ((0, 1, 1, 2), (0, -1, 2, 1), (1, 1, 2, 0), (1, -1, 0, 2),
                             (2, 1, 0, 1), (2, -1, 1, 0)):
        base = len(vertices)
        for a in s:
            for b in s:
                p = [0.0, 0.0, 0.0]
                p[axis] = float(sign)
                p[u], p[v] = a, b
                vertices.append(p)
        # _grid winds from v towards u, so each triangle is turned over to
        # face outward (checked in lite/tests/test_view3d.py).
        faces += [(base + i, base + k, base + j) for i, j, k in _grid(n)]
    return Mesh(np.array(vertices) * (hx, hy, hz), np.array(faces, int))


def cylinder(radius, length, sides=16) -> Mesh:
    """A cylinder along z, centred on its frame."""
    h = float(length) / 2.0
    angles = np.linspace(0.0, 2.0 * math.pi, sides, endpoint=False)
    ring = np.stack([radius * np.cos(angles), radius * np.sin(angles)], axis=1)
    vertices = np.vstack([np.column_stack([ring, np.full(sides, -h)]),
                          np.column_stack([ring, np.full(sides, h)]),
                          [[0.0, 0.0, -h], [0.0, 0.0, h]]])
    bottom, top = 2 * sides, 2 * sides + 1
    faces = []
    for i in range(sides):
        j = (i + 1) % sides
        faces += [(i, j, sides + j), (i, sides + j, sides + i),
                  (bottom, j, i), (top, sides + i, sides + j)]
    return Mesh(vertices, np.array(faces, int))


def cone(radius, length, sides=12) -> Mesh:
    """A cone along z, its base at z 0 and its point at z `length`."""
    angles = np.linspace(0.0, 2.0 * math.pi, sides, endpoint=False)
    ring = np.column_stack([radius * np.cos(angles), radius * np.sin(angles), np.zeros(sides)])
    vertices = np.vstack([ring, [[0.0, 0.0, float(length)], [0.0, 0.0, 0.0]]])
    tip, base = sides, sides + 1
    faces = []
    for i in range(sides):
        j = (i + 1) % sides
        faces += [(i, j, tip), (base, j, i)]
    return Mesh(vertices, np.array(faces, int))


def arrow(length, shaft, head, head_length=None) -> Mesh:
    """An arrow along z from 0 to `length`: RViz's, from a marker's two points."""
    head_length = head_length if head_length else 0.23 * length
    body = max(length - head_length, 1e-6)
    stick = cylinder(shaft / 2.0, body, sides=10)
    stick = Mesh(stick.vertices + (0.0, 0.0, body / 2.0), stick.faces)
    tip = cone(head / 2.0, head_length, sides=12)
    tip = Mesh(tip.vertices + (0.0, 0.0, body), tip.faces)
    return Mesh(np.vstack([stick.vertices, tip.vertices]),
                np.vstack([stick.faces, tip.faces + len(stick.vertices)]))


def sphere(radius, rows=6, cols=10) -> Mesh:
    vertices = [[0.0, 0.0, radius]]
    for i in range(1, rows):
        theta = math.pi * i / rows
        for j in range(cols):
            phi = 2.0 * math.pi * j / cols
            vertices.append([radius * math.sin(theta) * math.cos(phi),
                             radius * math.sin(theta) * math.sin(phi),
                             radius * math.cos(theta)])
    vertices.append([0.0, 0.0, -radius])
    last = len(vertices) - 1
    faces = []
    for j in range(cols):
        faces.append((0, 1 + j, 1 + (j + 1) % cols))
    for i in range(rows - 2):
        for j in range(cols):
            a = 1 + i * cols + j
            b = 1 + i * cols + (j + 1) % cols
            faces += [(a, a + cols, b + cols), (a, b + cols, b)]
    base = 1 + (rows - 2) * cols
    for j in range(cols):
        faces.append((last, base + (j + 1) % cols, base + j))
    return Mesh(np.array(vertices), np.array(faces, int))


@dataclass
class Camera:
    """Where a view is from: x forward, y left, z up (Gazebo's camera frame)."""

    pose: np.ndarray
    hfov: float = 1.5
    near: float = 0.02
    far: float = 8.0

    @classmethod
    def orbit(cls, focal, distance, yaw, pitch, hfov=1.0, near=0.01):
        """RViz's Orbit view: the eye `distance` from `focal`, at `yaw` and `pitch`."""
        focal = np.asarray(focal, float)
        eye = focal + distance * np.array([math.cos(pitch) * math.cos(yaw),
                                           math.cos(pitch) * math.sin(yaw),
                                           math.sin(pitch)])
        return cls(look_at(eye, focal), hfov=hfov, near=near)


def look_at(eye, target, up=(0.0, 0.0, 1.0)) -> np.ndarray:
    eye, target = np.asarray(eye, float), np.asarray(target, float)
    x = target - eye
    x /= np.linalg.norm(x)
    y = np.cross(np.asarray(up, float), x)
    if np.linalg.norm(y) < 1e-9:
        y = np.array([0.0, 1.0, 0.0])
    y /= np.linalg.norm(y)
    z = np.cross(x, y)
    pose = np.eye(4)
    pose[:3, 0], pose[:3, 1], pose[:3, 2], pose[:3, 3] = x, y, z, eye
    return pose


@dataclass
class Picture:
    """What one draw cost: triangles in the scene and drawn."""

    triangles: int = 0
    drawn: int = 0
    extra: dict = field(default_factory=dict)


def project(camera: Camera, width: int, height: int, xyz):
    """(pixel x, pixel y, depth) of world points (n x 3); depth <= near is behind."""
    rotation, eye = camera.pose[:3, :3], camera.pose[:3, 3]
    focal = (width / 2.0) / math.tan(camera.hfov / 2.0)
    cam = (np.asarray(xyz, float).reshape(-1, 3) - eye) @ rotation
    depth = cam[:, 0]
    safe = np.where(depth > 1e-9, depth, 1e-9)
    return (width / 2.0 - focal * cam[:, 1] / safe, height / 2.0 - focal * cam[:, 2] / safe,
            depth, focal)


def draw(painter: QPainter, items, camera: Camera, width: int, height: int,
         background=(0.0, 0.0, 0.0), lights=None, ambient=None, points=(),
         texts=()) -> Picture:
    """Draw `items` as `camera` sees them into a `width` x `height` painter.

    `lights` is a list of (direction, rgb): Gazebo's directional lights, each
    face lit by those it faces. None is one white light from the eye, with
    AMBIENT besides. `ambient` is an rgb.

    `points` are (n x 3 world points, rgba, pixels across), drawn behind
    everything but the floor: RViz's POINTS markers, which here are stars.
    `texts` are (world point, text, height in m, rgba), drawn over
    everything, as labels: RViz's TEXT_VIEW_FACING.
    """
    painter.fillRect(0, 0, width, height, QColor.fromRgbF(*background[:3]))
    painter.setPen(Qt.NoPen)
    painter.setRenderHint(QPainter.Antialiasing, False)
    rotation, eye = camera.pose[:3, :3], camera.pose[:3, 3]
    if lights is None:
        lights = [(rotation[:, 0], (1.0 - AMBIENT,) * 3)]
        ambient = (AMBIENT,) * 3 if ambient is None else ambient
    ambient = np.asarray(ambient if ambient is not None else (0.0, 0.0, 0.0), float)
    directions = np.array([np.asarray(d, float) / np.linalg.norm(d) for d, _ in lights])
    colours = np.array([c for _, c in lights], float)
    focal = (width / 2.0) / math.tan(camera.hfov / 2.0)
    picture = Picture()
    batches = []
    for item in items:
        mesh = item.mesh
        if not len(mesh.faces):
            continue
        world = mesh.vertices @ item.pose[:3, :3].T + item.pose[:3, 3]
        tri = world[mesh.faces]                                 # (m, 3, 3)
        picture.triangles += len(tri)
        normal = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
        length = np.linalg.norm(normal, axis=1)
        good = length > 1e-15
        tri, normal, length = tri[good], normal[good], length[good]
        normal /= length[:, None]
        towards = np.einsum('ij,ij->i', normal, tri[:, 0] - eye)
        # A see-through face is culled too, as Gazebo culls one: from inside
        # the enclosure only its walls' inner faces show.
        clear = item.two_sided
        if not clear:
            keep = towards < 0
            tri, normal = tri[keep], normal[keep]
        cam = (tri - eye) @ rotation                            # x forward, y left, z up
        if item.clip:
            cam, normal = _clip_near(cam, normal, camera.near)
        depth = cam[:, :, 0]
        keep = (depth > camera.near * 0.999).all(axis=1) & (depth < camera.far).any(axis=1)
        cam, normal, depth = cam[keep], normal[keep], depth[keep]
        if not len(cam):
            continue
        if item.glow:
            shade = np.ones((len(cam), 3))
        else:
            lit = -normal @ directions.T                         # (m, lights)
            lit = np.abs(lit) if clear else np.clip(lit, 0.0, 1.0)
            shade = ambient + lit @ colours                      # (m, 3)
        xy = np.empty(cam.shape[:2] + (2,))
        xy[:, :, 0] = width / 2.0 - focal * cam[:, :, 1] / depth
        xy[:, :, 1] = height / 2.0 - focal * cam[:, :, 2] / depth
        # Wholly off one edge of the picture: not drawn (a scene's scenery
        # lies all round the view; 2026-11-28, Moon Base Builder in the ARM VIEW).
        off = ((xy[:, :, 0] < 0).all(axis=1) | (xy[:, :, 0] > width).all(axis=1)
               | (xy[:, :, 1] < 0).all(axis=1) | (xy[:, :, 1] > height).all(axis=1))
        if off.any():
            xy, depth, shade = xy[~off], depth[~off], shade[~off]
        batches.append((item.layer, depth.mean(axis=1), xy, shade, item.rgba))
    layers = sorted({b[0] for b in batches} | ({BACK} if points else set()))
    for layer in layers:
        if layer == BACK:
            _draw_points(painter, camera, width, height, points)
        mine = [b for b in batches if b[0] == layer]
        if not mine:
            continue
        far = np.concatenate([b[1] for b in mine])
        xy = np.concatenate([b[2] for b in mine])
        shade = np.concatenate([b[3] for b in mine])
        rgba = np.concatenate([np.tile(np.asarray(b[4], float), (len(b[1]), 1)) for b in mine])
        order = np.argsort(-far, kind='stable')
        colours = np.clip(rgba[order, :3] * shade[order], 0.0, 1.0)
        alpha = rgba[order, 3]
        corners = np.ascontiguousarray(xy[order], dtype=np.float64)
        rgba8 = (np.column_stack([colours, alpha]) * 255.0 + 0.5).astype(np.int64)
        keys = ((rgba8[:, 0] << 24) | (rgba8[:, 1] << 16) | (rgba8[:, 2] << 8)
                | rgba8[:, 3]).tolist()
        # One triangle reused, written by numpy, and one QColor a colour:
        # 1.8 us a triangle against 4.6 for new Qt objects each (2026-11-22).
        triangle, corner = _triangle()
        last = None
        for i, key in enumerate(keys):
            if key != last:
                painter.setBrush(_colour(key))
                last = key
            corner[:] = corners[i]
            painter.drawConvexPolygon(triangle)
        picture.drawn += len(order)
    _draw_texts(painter, camera, width, height, texts)
    return picture


def _clip_near(cam, normal, near):
    """Triangles (m x 3 x 3, in the camera's frame) cut where they cross the near plane.

    A triangle wholly in front is kept, one wholly behind dropped, and one
    across the plane cut to the part in front, a triangle or a four-sided
    piece split in two. Each keeps its own normal.
    """
    front = (cam[:, :, 0] > near).all(axis=1)
    across = ~front & (cam[:, :, 0] > near).any(axis=1)
    out, normals = [cam[front]], [normal[front]]
    for tri, n in zip(cam[across], normal[across]):
        piece = []
        for a, b in zip(tri, np.roll(tri, -1, axis=0)):
            if a[0] > near:
                piece.append(a)
            if (a[0] > near) != (b[0] > near):
                piece.append(a + (near - a[0]) / (b[0] - a[0]) * (b - a))
        for k in range(1, len(piece) - 1):
            out.append(np.array([[piece[0], piece[k], piece[k + 1]]]))
            normals.append(n[None])
    return np.concatenate(out), np.concatenate(normals)


def _draw_points(painter, camera, width, height, points):
    for xyz, rgba, size in points:
        x, y, depth, _focal = project(camera, width, height, xyz)
        keep = depth > camera.near
        painter.setBrush(QColor.fromRgbF(*[float(v) for v in rgba]))
        s = max(1.0, float(size))
        for px, py in zip(x[keep].tolist(), y[keep].tolist()):
            painter.drawRect(QRectF(px - s / 2.0, py - s / 2.0, s, s))


def _draw_texts(painter, camera, width, height, texts):
    for xyz, text, size_m, rgba in texts:
        x, y, depth, focal = project(camera, width, height, xyz)
        if depth[0] <= camera.near:
            continue
        pixels = max(6, int(focal * size_m / depth[0]))
        font = painter.font()
        font.setPixelSize(pixels)
        painter.setFont(font)
        painter.setPen(QColor.fromRgbF(*[float(v) for v in rgba]))
        bounds = painter.fontMetrics().boundingRect(text)
        painter.drawText(QPointF(x[0] - bounds.width() / 2.0, y[0] + pixels / 3.0), text)
        painter.setPen(Qt.NoPen)


_colours = {}


def _colour(key: int) -> QColor:
    colour = _colours.get(key)
    if colour is None:
        if len(_colours) > 50000:
            _colours.clear()
        colour = _colours[key] = QColor((key >> 24) & 255, (key >> 16) & 255,
                                        (key >> 8) & 255, key & 255)
    return colour


def _triangle():
    """A QPolygonF of three points, and a numpy view (3 x 2) of its memory."""
    triangle = QPolygonF([QPointF(0.0, 0.0)] * 3)
    memory = triangle.data()
    memory.setsize(3 * 2 * 8)
    return triangle, np.frombuffer(memory, np.float64).reshape(3, 2)
