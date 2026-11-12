"""
Pictures of tags whose truth is known, for arm_vision's tests.

A tag is drawn flat, then warped onto a 1600x1200 picture (the overhead
camera's size) exactly where a camera with K = CAMERA_K would see it at a
given pose. So a test can compare what the detector says with where the tag
really was.

THE IMPORT IS FROM src/, ASSERTED. arm_vision installs as a copy, and a test
that imported the installed one would pass on old code (CLAUDE.md's trap
table, the arm_station row).
"""
import importlib
import math
import pathlib
import sys

import cv2
import numpy as np
import pytest

PKG = pathlib.Path(__file__).resolve().parents[1]
FAMILY = 'DICT_APRILTAG_36h11'
WIDTH, HEIGHT = 1600, 1200
CAMERA_K = [1200.0, 0.0, 800.0, 0.0, 1200.0, 600.0, 0.0, 0.0, 1.0]


def load(name):
    """Import arm_vision.<name> from this checkout, never the installed copy."""
    if str(PKG) not in sys.path:
        sys.path.insert(0, str(PKG))
    module = importlib.import_module(f'arm_vision.{name}')
    assert str(PKG / 'arm_vision') in module.__file__, module.__file__
    return module


@pytest.fixture
def tags():
    return load('tags')


def facing(tilt_deg=0.0, spin_deg=0.0):
    """
    Return the Rodrigues vector of a tag facing the camera, then tilted.

    Facing the camera is half a turn about x: the tag's +z, out of its face,
    points back at the lens. The tilt is about the tag's own x, the spin
    about its own z.
    """
    rot = (cv2.Rodrigues(np.array([math.pi, 0.0, 0.0]))[0]
           @ cv2.Rodrigues(np.array([math.radians(tilt_deg), 0.0, 0.0]))[0]
           @ cv2.Rodrigues(np.array([0.0, 0.0, math.radians(spin_deg)]))[0])
    return cv2.Rodrigues(rot)[0].ravel()


def tag_corners(size_m):
    """
    Return a tag's corners in its own frame, in printed order.

    Written out here rather than taken from tags.tag_points, so that a
    mistake there cannot also build the pictures it is tested on. A copy
    with tag_points' corners reordered failed 21 tests through the pictures
    before this, 2026-10-20: caught, but not by the tests about it.
    """
    h = size_m / 2.0
    return np.array([[-h, h, 0.0], [h, h, 0.0], [h, -h, 0.0], [-h, -h, 0.0]])


def picture(tags, tag_id, size_m, rvec, tvec, blur=0.0, jpeg=None, margin_cells=2,
            background=255):
    """
    Return (grey picture, true corners) of one tag seen from this pose.

    The white margin is warped with the tag, as a printed one would be, and
    the rest of the picture is `background`.
    """
    cell = 20
    flat = tags.render(FAMILY, tag_id, cell, margin_cells=margin_cells)
    m = margin_cells * cell
    inner = 8 * cell
    # Pixel centres are whole numbers, so the black square's edges are half a
    # pixel outside its first and last pixels. Without the half, the "true"
    # corners were a quarter pixel off every tag, and a face-on tag's corners
    # an exact square (tags.locate's docstring has what that broke).
    src = np.float32([[m, m], [m + inner, m], [m + inner, m + inner],
                      [m, m + inner]]) - 0.5
    k = np.array(CAMERA_K).reshape(3, 3)
    true, _ = cv2.projectPoints(tag_corners(size_m), np.float64(rvec),
                                np.float64(tvec), k, np.zeros(5))
    true = true.reshape(4, 2)
    warp = cv2.getPerspectiveTransform(src, true.astype(np.float32))
    img = cv2.warpPerspective(flat, warp, (WIDTH, HEIGHT), flags=cv2.INTER_LINEAR,
                              borderValue=background)
    if blur:
        img = cv2.GaussianBlur(img, (0, 0), blur)
    if jpeg:
        _, buf = cv2.imencode('.jpg', img, [cv2.IMWRITE_JPEG_QUALITY, jpeg])
        img = cv2.imdecode(buf, cv2.IMREAD_GRAYSCALE)
    return img, true


# A fisheye like the overhead one planned (D-070): 1920x1080, half a turn
# across its width with nothing bent (1920 / pi px a radian), then bent a
# little by four coefficients, which a real lens has. Made up, not any
# camera's calibration.
FISHEYE_WIDTH, FISHEYE_HEIGHT = 1920, 1080
FISHEYE_K = [611.0, 0.0, 960.0, 0.0, 611.0, 540.0, 0.0, 0.0, 1.0]
FISHEYE_D = [0.05, -0.02, 0.01, -0.003]
# The pinhole picture this is bent from reaches about 34 degrees off its
# axis sideways; further out the fisheye picture is left white.
FISHEYE_DRAWN_RAD = 0.55


def fisheye_picture(tags, tag_id, size_m, rvec, tvec, blur=0.0):
    """
    Return (grey picture, true corners) of one tag as the fisheye would see it.

    `picture`'s pinhole view of the same pose, bent: each fisheye pixel takes
    the grey of the spot a lens with no distortion shows in its place. The
    true corners come from cv2.fisheye's own projection, not from the
    bending, so the two check each other.
    """
    flat, _ = picture(tags, tag_id, size_m, rvec, tvec)
    k = np.array(FISHEYE_K).reshape(3, 3)
    d = np.array(FISHEYE_D)
    us, vs = np.meshgrid(np.arange(FISHEYE_WIDTH, dtype=np.float64),
                         np.arange(FISHEYE_HEIGHT, dtype=np.float64))
    pixels = np.column_stack((us.ravel(), vs.ravel())).reshape(-1, 1, 2)
    ideal = cv2.fisheye.undistortPoints(pixels, k, d).reshape(-1, 2)
    pinhole = np.array(CAMERA_K).reshape(3, 3)
    map_x = (ideal[:, 0] * pinhole[0, 0] + pinhole[0, 2]).reshape(us.shape)
    map_y = (ideal[:, 1] * pinhole[1, 1] + pinhole[1, 2]).reshape(us.shape)
    off_axis = np.hypot(us - k[0, 2], vs - k[1, 2]) / k[0, 0]
    map_x[off_axis > FISHEYE_DRAWN_RAD] = -1.0
    map_y[off_axis > FISHEYE_DRAWN_RAD] = -1.0
    img = cv2.remap(flat, map_x.astype(np.float32), map_y.astype(np.float32),
                    cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=255)
    if blur:
        img = cv2.GaussianBlur(img, (0, 0), blur)
    true, _ = cv2.fisheye.projectPoints(tag_corners(size_m).reshape(-1, 1, 3),
                                        np.float64(rvec), np.float64(tvec), k, d)
    return img, true.reshape(4, 2)
