"""
view3d, Lite's painter-drawn 3D: what its docstring says it does, read off the pixels.
"""

import numpy as np
import pytest
from PyQt5.QtGui import QImage, QPainter
from PyQt5.QtWidgets import QApplication

from station_lite import view3d

BLACK = (0.0, 0.0, 0.0)


@pytest.fixture(scope='module')
def qapp():
    return QApplication.instance() or QApplication([])


def at(x, y, z):
    pose = np.eye(4)
    pose[:3, 3] = (x, y, z)
    return pose


def picture(items, camera=None, size=(80, 60), **kwargs):
    camera = camera or view3d.Camera(at(0.0, 0.0, 0.0), hfov=1.0)
    image = QImage(size[0], size[1], QImage.Format_RGB888)
    painter = QPainter(image)
    view3d.draw(painter, items, camera, size[0], size[1], background=BLACK,
                lights=[((1.0, 0.0, 0.0), (1.0, 1.0, 1.0))], ambient=(0.0, 0.0, 0.0), **kwargs)
    painter.end()
    return image


def rgb(image, x=None, y=None):
    colour = image.pixelColor(image.width() // 2 if x is None else x,
                              image.height() // 2 if y is None else y)
    return colour.red(), colour.green(), colour.blue()


@pytest.mark.parametrize('mesh', [
    view3d.box((0.1, 0.2, 0.3), tiles=3), view3d.cylinder(0.05, 0.2), view3d.sphere(0.1),
    view3d.cone(0.05, 0.1), view3d.arrow(0.2, 0.01, 0.03)], ids=lambda m: str(len(m.faces)))
def test_every_shape_winds_outward(mesh):
    tri = mesh.vertices[mesh.faces]
    normal = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    centre = mesh.vertices.mean(axis=0)
    if len(mesh.faces) == view3d.arrow(0.2, 0.01, 0.03).faces.shape[0]:
        # Two closed parts on one axis: outward from the axis or along it.
        away = tri.mean(axis=1) - centre * [1, 1, 0]
        away[:, 2] = 0
        outward = (np.einsum('ij,ij->i', normal, away) > 0) | (np.abs(normal[:, 2]) > 1e-12)
        assert outward.all()
        return
    assert (np.einsum('ij,ij->i', normal, tri.mean(axis=1) - centre) > 0).all()


def test_a_box_ahead_is_drawn_and_one_behind_is_not(qapp):
    red = (1.0, 0.0, 0.0, 1.0)
    ahead = picture([view3d.Item(view3d.box((0.1, 0.1, 0.1)), at(1.0, 0, 0), red)])
    behind = picture([view3d.Item(view3d.box((0.1, 0.1, 0.1)), at(-1.0, 0, 0), red)])
    assert rgb(ahead)[0] > 200 and rgb(behind) == (0, 0, 0)


def test_the_nearer_of_two_is_drawn_over_the_farther(qapp):
    near = view3d.Item(view3d.box((0.1, 0.1, 0.1)), at(1.0, 0, 0), (0.0, 0.0, 1.0, 1.0))
    far = view3d.Item(view3d.box((0.4, 0.4, 0.4)), at(2.0, 0, 0), (1.0, 0.0, 0.0, 1.0))
    for order in ([near, far], [far, near]):
        assert rgb(picture(order))[2] > 200


def test_the_floor_layer_is_drawn_under_everything(qapp):
    """A big face sorts by its middle; the FLOOR layer goes first whatever its depth."""
    floor = view3d.Item(view3d.box((0.4, 0.4, 0.4)), at(0.6, 0, 0), (0.0, 1.0, 0.0, 1.0),
                        layer=view3d.FLOOR)
    box = view3d.Item(view3d.box((0.1, 0.1, 0.1)), at(1.0, 0, 0), (1.0, 0.0, 0.0, 1.0))
    # Nearer than the box, and still under it: the layer, not the depth.
    assert rgb(picture([floor, box]))[0] > 200
    # The control: in the box's own layer, the nearer one covers it.
    floor.layer = view3d.FRONT
    assert rgb(picture([floor, box]))[1] > 200


def test_a_see_through_face_blends_over_what_is_behind(qapp):
    glass = view3d.Item(view3d.box((0.01, 1.0, 1.0)), at(0.5, 0, 0), (0.0, 0.0, 1.0, 0.5))
    wall = view3d.Item(view3d.box((0.01, 2.0, 2.0)), at(1.0, 0, 0), (1.0, 0.0, 0.0, 1.0))
    r, _g, b = rgb(picture([glass, wall]))
    assert 90 < r < 170 and 90 < b < 170, (r, b)


def test_from_inside_an_opaque_box_nothing_of_it_is_drawn(qapp):
    """Its faces all point away, so all are dropped, as the painter's culling does."""
    room = view3d.Item(view3d.box((2.0, 2.0, 2.0)), at(0.0, 0, 0), (1.0, 1.0, 1.0, 1.0))
    assert rgb(picture([room])) == (0, 0, 0)


def test_points_and_labels_are_drawn(qapp):
    stars = [(np.array([[1.0, 0.0, 0.0]]), (1.0, 1.0, 0.0, 1.0), 4.0)]
    assert rgb(picture([], points=stars))[:2] == (255, 255)
    label = [(np.array([1.0, 0.0, 0.0]), 'HELLO', 0.3, (1.0, 1.0, 1.0, 1.0))]
    image = picture([], texts=label, size=(200, 100))
    lit = sum(1 for x in range(200) for y in range(100) if image.pixelColor(x, y).red() > 128)
    assert lit > 50


def test_an_orbit_camera_looks_at_its_focal_point():
    camera = view3d.Camera.orbit((0.1, 0.2, 0.3), 1.0, 0.5, 0.4)
    forward = camera.pose[:3, 0]
    to_focal = np.array([0.1, 0.2, 0.3]) - camera.pose[:3, 3]
    assert np.allclose(forward, to_focal / np.linalg.norm(to_focal))
    assert np.isclose(np.linalg.norm(to_focal), 1.0)


def counted(items, size=(80, 60)):
    image = QImage(size[0], size[1], QImage.Format_RGB888)
    painter = QPainter(image)
    drawn = view3d.draw(painter, items, view3d.Camera(at(0.0, 0.0, 0.0), hfov=1.0), size[0],
                        size[1], background=BLACK).drawn
    painter.end()
    return drawn


def test_a_triangle_off_the_picture_is_not_painted(qapp):
    red = (1.0, 0.0, 0.0, 1.0)
    box = view3d.box((0.1, 0.1, 0.1))
    ahead = counted([view3d.Item(box, at(1.0, 0.0, 0.0), red)])
    aside = counted([view3d.Item(box, at(1.0, 3.0, 0.0), red)])     # well left of the view
    assert ahead > 0 and aside == 0


def test_a_huge_sheet_through_the_camera_is_cut_not_dropped(qapp):
    """A scene's ground under the ARM VIEW's camera: a corner behind it (view3d._clip_near)."""
    green = (0.0, 1.0, 0.0, 1.0)
    camera = view3d.Camera(view3d.look_at((0.0, 0.0, 0.5), (1.0, 0.0, 0.0)), hfov=1.0)
    sheet = view3d.box((6.0, 6.0, 0.002))
    # Lit by itself: the test's one light shines along the floor, which it would leave black.
    whole = picture([view3d.Item(sheet, at(0.0, 0.0, 0.0), green, glow=True)], camera)
    cut = picture([view3d.Item(sheet, at(0.0, 0.0, 0.0), green, glow=True, clip=True)], camera)
    assert rgb(whole, y=55) == (0, 0, 0)            # below the horizon: nothing, unclipped
    assert rgb(cut, y=55)[1] > 0 and rgb(cut, y=5) == (0, 0, 0)
