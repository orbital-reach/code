"""How long does a 3D picture drawn with Qt's ordinary painter take? No OpenGL.

Flat-shaded triangles: numpy turns and projects them, culls the back faces,
sorts far to near, and QPainter fills each one into a QImage. Prints ms per
frame for several triangle counts and picture sizes.
"""
import math
import sys
import time

import numpy as np
from PyQt5.QtCore import QPointF, Qt
from PyQt5.QtGui import QBrush, QColor, QImage, QPainter, QPolygonF
from PyQt5.QtWidgets import QApplication


def sphere(rows, cols, radius, centre):
    """A UV sphere's vertices and triangles."""
    v = []
    for i in range(rows + 1):
        th = math.pi * i / rows
        for j in range(cols):
            ph = 2 * math.pi * j / cols
            v.append((radius * math.sin(th) * math.cos(ph),
                      radius * math.sin(th) * math.sin(ph),
                      radius * math.cos(th)))
    v = np.array(v) + np.array(centre)
    f = []
    for i in range(rows):
        for j in range(cols):
            a = i * cols + j
            b = i * cols + (j + 1) % cols
            c = (i + 1) * cols + j
            d = (i + 1) * cols + (j + 1) % cols
            f.append((a, c, b))
            f.append((b, c, d))
    return v, np.array(f)


def scene(n_triangles):
    """Spheres side by side until there are about n_triangles."""
    verts, faces, base = [], [], 0
    rows, cols = 10, 16          # 320 triangles each
    k = max(1, round(n_triangles / (2 * rows * cols)))
    for s in range(k):
        ang = 2 * math.pi * s / k
        v, f = sphere(rows, cols, 0.05, (0.2 * math.cos(ang), 0.2 * math.sin(ang),
                                          0.05 + 0.25 * s / k))
        verts.append(v)
        faces.append(f + base)
        base += len(v)
    return np.vstack(verts), np.vstack(faces)


BRUSHES = [QBrush(QColor(int(40 + 5 * i), int(60 + 5.5 * i), int(80 + 5 * i)))
           for i in range(32)]


def frame(painter, verts, faces, angle, w, h):
    c, s = math.cos(angle), math.sin(angle)
    rot = np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])
    tilt = np.array([[1, 0, 0], [0, 0.5, -0.866], [0, 0.866, 0.5]])
    cam = verts @ rot.T @ tilt.T
    cam[:, 2] += 0.9                       # stand back
    tri = cam[faces]                       # (F, 3, 3)
    normal = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    facing = np.einsum('ij,ij->i', normal, tri[:, 0]) < 0
    tri, normal = tri[facing], normal[facing]
    length = np.linalg.norm(normal, axis=1)
    shade = np.clip(-normal[:, 2] / np.maximum(length, 1e-12), 0, 1)
    level = (shade * 31).astype(int)
    order = np.argsort(-tri[:, :, 2].mean(axis=1))
    focal = 0.9 * h
    xy = np.empty((len(tri), 3, 2))
    xy[:, :, 0] = w / 2 + focal * tri[:, :, 0] / tri[:, :, 2]
    xy[:, :, 1] = h / 2 - focal * tri[:, :, 1] / tri[:, :, 2]
    pts = xy[order].tolist()
    lev = level[order].tolist()
    painter.fillRect(0, 0, w, h, Qt.black)
    for p, l in zip(pts, lev):
        painter.setBrush(BRUSHES[l])
        painter.drawConvexPolygon(QPolygonF([QPointF(*p[0]), QPointF(*p[1]),
                                             QPointF(*p[2])]))
    return len(tri)


def main():
    app = QApplication(sys.argv)  # noqa: F841
    for w, h in ((640, 480), (1000, 700)):
        image = QImage(w, h, QImage.Format_RGB32)
        for n in (1000, 3000, 6000, 12000):
            verts, faces = scene(n)
            painter = QPainter(image)
            painter.setPen(Qt.NoPen)
            frame(painter, verts, faces, 0.0, w, h)          # warm up
            t0 = time.perf_counter()
            drawn = 0
            frames = 20
            for i in range(frames):
                drawn = frame(painter, verts, faces, 0.1 * i, w, h)
            ms = 1000 * (time.perf_counter() - t0) / frames
            painter.end()
            print(f'{w}x{h}  triangles {len(faces):6d}  drawn {drawn:6d}  '
                  f'{ms:6.1f} ms/frame  {1000 / ms:5.1f} fps')
        image.save(f'{sys.argv[1]}/bench_{w}x{h}.png')


main()
