"""PLACE THE TAG: the tag's square dragged over the 3D model (ui/tag_placer.py, D-053).

The triangles read from STL and OBJ (objects/shape.py), the view's axes
and the drag held against arm_vision/placement.py's own tag_in_box (so the
tag's centre it works out is the point the square was dropped on), the
turn, the mouse, the drawing, and the editor's PLACE THE TAG ON THE
MODEL... filling the form. Offscreen.
"""

import itertools
import math
import struct

import numpy as np
import pytest
from PyQt5.QtCore import QEvent, QPointF, Qt
from PyQt5.QtGui import QColor, QMouseEvent
from PyQt5.QtWidgets import QApplication

from arm_station.objects import shape
from arm_station.ui import tag_placer as tp
from arm_station.ui.theme import PALETTE

# Written out here, not taken from placement.FACES, so a slip there cannot
# also pick the cases it is tested on.
NORMALS = {'top': (0, 0, 1), 'bottom': (0, 0, -1), 'front': (0, -1, 0), 'back': (0, 1, 0),
           'left': (-1, 0, 0), 'right': (1, 0, 0)}
BOX_MM = (40.0, 30.0, 20.0)
LOW = (10.0, -20.0, 0.0)


def box_corners(low=LOW, size=BOX_MM):
    return [tuple(low[i] + size[i] * b for i, b in enumerate(bits))
            for bits in itertools.product((0, 1), repeat=3)]


def box_obj(path, low=LOW, size=BOX_MM):
    """A closed box as an OBJ: 8 points, 6 four-cornered faces (indices from 1)."""
    faces = ['1 2 4 3', '5 7 8 6', '1 5 6 2', '3 4 8 7', '1 3 7 5', '2 6 8 4']
    path.write_text(''.join('v {} {} {}\n'.format(*c) for c in box_corners(low, size))
                    + ''.join(f'f {f}\n' for f in faces))
    return path


def box_triangles(low=LOW, size=BOX_MM):
    c = box_corners(low, size)
    quads = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]
    return [(c[a], c[b], c[d]) for q in quads for a, b, d in ((q[0], q[1], q[2]), (q[0], q[2], q[3]))]


# --- reading the triangles -----------------------------------------------------------

def test_an_obj_s_faces_are_fanned_into_triangles_in_mm(tmp_path):
    tris = shape.triangles(box_obj(tmp_path / 'box.obj'), 'cm')
    assert len(tris) == 12
    points = {p for tri in tris for p in tri}
    assert min(p[0] for p in points) == pytest.approx(100.0)       # 10 cm
    assert max(p[2] for p in points) == pytest.approx(200.0)


def test_an_obj_counts_negative_indices_back_and_refuses_missing_ones(tmp_path):
    path = tmp_path / 'tri.obj'
    path.write_text('v 0 0 0\nv 1 0 0\nv 0 1 0\nf -3 -2 -1\nf 1/1/1 2/2/2 3/3/3\n')
    assert shape.triangles(path) == [((0, 0, 0), (1, 0, 0), (0, 1, 0))] * 2
    path.write_text('v 0 0 0\nf 1 2 3\n')
    with pytest.raises(shape.ShapeError, match='not there'):
        shape.triangles(path)


def test_an_stl_is_triangles_already_ascii_or_binary(tmp_path):
    tris = box_triangles()
    ascii_path = tmp_path / 'a.stl'
    ascii_path.write_text('solid box\n' + ''.join(
        'facet normal 0 0 0\nouter loop\n' + ''.join('vertex {} {} {}\n'.format(*p) for p in t)
        + 'endloop\nendfacet\n' for t in tris) + 'endsolid box\n')
    binary_path = tmp_path / 'b.stl'
    binary_path.write_bytes(b'\0' * 80 + struct.pack('<I', len(tris)) + b''.join(
        struct.pack('<12fH', 0, 0, 0, *[v for p in t for v in p], 0) for t in tris))
    for path in (ascii_path, binary_path):
        got = shape.triangles(path)
        assert len(got) == 12
        assert np.allclose(np.array(got), np.array(tris))


# --- the view, against placement.py --------------------------------------------------

@pytest.mark.parametrize('face', list(NORMALS))
def test_each_view_is_straight_onto_its_side_and_right_handed(face):
    right, up, out = tp.view_axes(face)
    assert np.allclose(out, NORMALS[face])
    assert np.allclose(np.cross(right, up), out)                     # right x up = towards you
    assert abs(np.dot(up, out)) < 1e-9 and abs(np.dot(right, out)) < 1e-9


def test_the_front_is_seen_with_the_right_to_the_right_and_the_top_up():
    right, up, _ = tp.view_axes('front')
    assert np.allclose(right, (1, 0, 0)) and np.allclose(up, (0, 0, 1))


@pytest.mark.parametrize('face', list(NORMALS))
def test_where_the_square_is_dropped_is_where_placement_puts_the_tag(face, vision):
    """tag_in_box's centre is the side's middle plus the drop, for every turn."""
    place = vision.placement
    right, up_v, out = tp.view_axes(face)
    w, h = tp.extent(BOX_MM, right), tp.extent(BOX_MM, up_v)
    rng = np.random.default_rng(len(face))
    for up in place.ups(face):
        for _ in range(4):
            at = (rng.uniform(-w / 2, w / 2), rng.uniform(-h / 2, h / 2))
            offset = tp.offset_for(face, up, at)
            r, p = place.tag_in_box(place.Placement(face, up, offset),
                                    tuple(s / 1000.0 for s in BOX_MM))
            middle = out * tp.extent(BOX_MM, out) / 2.0
            assert np.allclose(p * 1000.0, middle + at[0] * right + at[1] * up_v, atol=1e-9)
            assert tp.drawn_at(face, up, offset) == pytest.approx(at)
            # And the ▲ drawn points the way the tag's own top does.
            top = (float(np.dot(r[:, 1], right)), float(np.dot(r[:, 1], up_v)))
            assert tp.top_direction(face, up) == pytest.approx(top)
            assert place.problems(place.Placement(face, up, offset), BOX_MM) == []


@pytest.mark.parametrize('face', list(NORMALS))
def test_turn_goes_round_every_way_clockwise(face, vision):
    up = vision.placement.DEFAULT_UP[face]
    seen = [up]
    for _ in range(4):
        before = tp.top_direction(face, seen[-1])
        nxt = tp.clockwise(face, seen[-1])
        after = tp.top_direction(face, nxt)
        assert after == pytest.approx((before[1], -before[0]))       # a quarter clockwise
        seen.append(nxt)
    assert seen[-1] == up and set(seen) == set(vision.placement.ups(face))


@pytest.fixture
def vision():
    """arm_vision from this checkout (test/conftest.py puts it first)."""
    import arm_vision.placement
    return arm_vision


# --- the window -----------------------------------------------------------------------

@pytest.fixture
def placer(qapp):
    p = tp.TagPlacer(box_triangles(), BOX_MM, tuple(LOW[i] + BOX_MM[i] / 2 for i in range(3)),
                     tag_mm=20.0)
    p.resize(640, 620)
    p.show()
    qapp.processEvents()
    yield p
    p.close()


def test_it_starts_where_the_form_says_and_says_where_in_words(qapp, vision):
    start = vision.placement.Placement('front', 'left', (3.0, -2.0))
    p = tp.TagPlacer(box_triangles(), BOX_MM, (30.0, -5.0, 10.0), 20.0, start)
    got = p.placement()
    assert (got.face, got.up_face, got.offset_mm) == ('front', 'left', (3.0, -2.0))
    assert p.face_buttons['front'].isChecked() and not p.face_buttons['top'].isChecked()
    # In the view's terms: turned left, the tag's own (3 right, 2 down) is seen
    # 2 mm right and 3 mm up.
    assert p.where_label.text() == '2 mm right, 3 mm up of the middle of its front, as seen here.'


def test_a_drop_past_the_edge_stops_at_it_and_snaps_to_half_millimetres(placer):
    placer.choose_face('front')                        # 40 wide, 20 high
    placer.view.place_at((33.3, 2.26))
    assert placer.view.centre() == pytest.approx((20.0, 2.5))
    assert placer.placement().offset_mm == (20.0, 2.5)


def test_another_side_starts_in_its_middle_the_usual_way(placer, vision):
    placer.view.place_at((5.0, 5.0))
    placer.choose_face('left')
    got = placer.placement()
    assert (got.face, got.up_face, got.offset_mm) == (
        'left', vision.placement.DEFAULT_UP['left'], (0.0, 0.0))


def test_turn_keeps_the_square_where_it_is_and_centre_puts_it_back(placer):
    placer.choose_face('top')
    placer.view.place_at((6.0, -4.0))
    first = placer.placement().up_face
    placer.turn_button.click()
    assert placer.placement().up_face != first
    assert placer.view.centre() == pytest.approx((6.0, -4.0))
    placer.centre_button.click()
    assert placer.placement().offset_mm == (0.0, 0.0)
    assert placer.where_label.text() == 'In the middle of its top.'


def mouse(view, kind, at, button, held):
    # Sent, not QTest's: offscreen Qt makes no move event of QTest.mouseMove.
    QApplication.sendEvent(view, QMouseEvent(kind, at, button, held, Qt.NoModifier))


def test_the_mouse_drags_the_square(placer, qapp):
    placer.choose_face('front')
    view = placer.view
    start = view.square().center()
    s = view.scale()
    grab = QPointF(start.x() + 3 * s, start.y())       # off its centre: it keeps the grip
    to = QPointF(grab.x() + 8 * s, grab.y() - 4 * s)
    mouse(view, QEvent.MouseButtonPress, grab, Qt.LeftButton, Qt.LeftButton)
    mouse(view, QEvent.MouseMove, to, Qt.NoButton, Qt.LeftButton)
    mouse(view, QEvent.MouseButtonRelease, to, Qt.LeftButton, Qt.NoButton)
    assert view.centre() == pytest.approx((8.0, 4.0), abs=0.5)
    assert placer.placement().offset_mm == pytest.approx((8.0, 4.0), abs=0.5)
    away = view.to_pixels((-12.0, -5.0))               # a press off it brings it there
    mouse(view, QEvent.MouseButtonPress, away, Qt.LeftButton, Qt.LeftButton)
    mouse(view, QEvent.MouseButtonRelease, away, Qt.LeftButton, Qt.NoButton)
    assert view.centre() == pytest.approx((-12.0, -5.0), abs=0.5)


def test_it_draws_the_model_and_the_tag_on_it(placer, qapp):
    placer.choose_face('front')
    placer.view.place_at((10.0, 0.0))
    qapp.processEvents()
    image = placer.view.grab().toImage()
    view = placer.view
    bg = QColor(PALETTE['bg_deep'])

    def colour(at_mm):
        p = view.to_pixels(at_mm)
        return image.pixelColor(int(p.x()), int(p.y()))

    assert colour((-15.0, 0.0)) != bg                  # the box's front, drawn
    outside = view.to_pixels((0.0, 0.0))
    assert image.pixelColor(int(outside.x()), 4) == bg  # above the side: nothing
    tag = colour((10.0 + 6.0, -6.0))                   # inside the square, off its ▲
    assert tag.red() > tag.blue() + 40                 # the warn colour over it


def test_the_top_mark_is_drawn_the_way_the_tag_is_turned(placer, qapp):
    placer.choose_face('front')
    while tp.top_direction('front', placer.placement().up_face) != pytest.approx((1.0, 0.0)):
        placer.turn()                                  # its top towards the right
    qapp.processEvents()
    image = placer.view.grab().toImage()
    view = placer.view

    def lightness(at_mm):
        p = view.to_pixels(at_mm)
        return image.pixelColor(int(p.x()), int(p.y())).lightness()

    # The ▲ sits inside the square's top edge: here its right edge.
    assert lightness((7.0, 0.0)) > lightness((-7.0, 0.0)) + 40


def test_a_step_seen_from_above_is_lighter_than_the_floor_below_it(qapp):
    # Two boxes: a 20 mm slab, and a 15 mm step on its left half.
    tris = box_triangles((0, 0, 0), (60, 40, 20)) + box_triangles((0, 0, 20), (30, 40, 15))
    view = tp.FaceView(tris, (60, 40, 35), (30, 20, 17.5), tag_mm=10.0)
    view.resize(520, 440)
    view.set_tag('top', 'back', (0.0, 0.0))
    view.place_at((25.0, 15.0))                        # the tag out of the way
    view.show()
    qapp.processEvents()
    image = view.grab().toImage()

    def lightness(at_mm):
        p = view.to_pixels(at_mm)
        return image.pixelColor(int(p.x()), int(p.y())).lightness()

    assert lightness((-15.0, 0.0)) > lightness((15.0, -10.0)) + 10
    view.close()


# --- in OBJECTS AND TAGS ---------------------------------------------------------------

@pytest.fixture
def editor(qapp, tmp_path):
    from arm_station.objects.store import ObjectStore
    from arm_station.ui.objects_editor import ObjectsEditor
    calls = {'model': None, 'asked': None, 'answer': None}

    def place_tag(parent, name, path, units, tag_mm, start):
        calls['asked'] = (name, path, units, tag_mm, start)
        return calls['answer']

    store = ObjectStore(tmp_path / 'data')
    made = ObjectsEditor(store, reserved=(501,), pick_file=lambda parent: None,
                         save_as=lambda parent, suggested: None,
                         confirm=lambda parent, obj: True, reuse=lambda parent, t, n: True,
                         pick_model=lambda parent: calls['model'], place_tag=place_tag)
    made.calls, made.store = calls, store
    return made


def test_place_the_tag_needs_a_model_and_fills_the_form(editor, tmp_path, vision):
    editor.new_object()
    editor.name_edit.setText('Satellite')
    assert not editor.place_button.isEnabled()
    editor.calls['model'] = str(box_obj(tmp_path / 'sat.obj'))
    editor.choose_model.click()
    assert editor.place_button.isEnabled()
    editor.calls['answer'] = vision.placement.Placement('right', 'bottom', (4.5, -2.0))
    editor.place_button.click()
    name, path, units, tag_mm, start = editor.calls['asked']
    assert (name, units, tag_mm) == ('Satellite', 'mm', editor.size_box.currentData())
    assert path.endswith('sat.obj') and start.face == 'top'
    assert editor.face_box.currentData() == 'right' and editor.up_box.currentData() == 'bottom'
    assert (editor.right_box.value(), editor.up_offset_box.value()) == (4.5, -2.0)
    assert editor.save()
    saved = editor.store.load(1)
    assert (saved.tag_face, saved.tag_up, saved.tag_offset_mm) == ('right', 'bottom', (4.5, -2.0))


def test_cancelling_it_changes_nothing(editor, tmp_path):
    editor.new_object()
    editor.calls['model'] = str(box_obj(tmp_path / 'sat.obj'))
    editor.choose_model.click()
    editor.right_box.setValue(3.0)
    editor.calls['answer'] = None
    editor.place_button.click()
    assert editor.face_box.currentData() == 'top' and editor.right_box.value() == 3.0


def test_the_dialog_reads_the_model_it_is_given(qapp, tmp_path, vision):
    dialog = tp.TagPlacerDialog('Satellite', str(box_obj(tmp_path / 'sat.obj')), 'mm', 20.0,
                                vision.placement.Placement('back'))
    assert dialog.windowTitle() == 'Where the tag is on Satellite'
    assert dialog.placer.view.size_mm == pytest.approx(BOX_MM)
    assert dialog.placer.placement().face == 'back'
    assert math.isclose(dialog.placer.view.tag_mm, 20.0)
