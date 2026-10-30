"""Where a tag is on its object's 3D model (D-052 for the model, D-053 for its use).

The face, which way the tag's top points along it, and its offset from the
face's centre: in object.json, the store, the OBJECTS AND TAGS editor, and
read back by arm_vision as the localiser will (tags.with_objects,
tag_objects.spec_for).
"""

import json
from pathlib import Path
import sys

import numpy as np
import pytest

from arm_station.objects import model, shape
from arm_station.objects.store import ObjectStore

VISION_SRC = Path(__file__).resolve().parents[2] / 'arm_vision'
TAGS_YAML = VISION_SRC / 'config' / 'tags.yaml'


@pytest.fixture
def vision():
    """arm_vision from this checkout, never the installed copy."""
    if str(VISION_SRC) not in sys.path:
        sys.path.insert(0, str(VISION_SRC))
    import arm_vision.placement
    import arm_vision.tag_objects
    import arm_vision.tags
    for module in (arm_vision.placement, arm_vision.tags, arm_vision.tag_objects):
        assert str(VISION_SRC) in module.__file__, module.__file__
    return arm_vision


class Clock:
    def __init__(self):
        self.n = 0

    def __call__(self):
        self.n += 1
        return f'2026-10-29T21:00:{self.n:02d}+00:00'


@pytest.fixture
def store(tmp_path):
    return ObjectStore(tmp_path / 'data', clock=Clock())


def box_obj(path, low=(10.0, -20.0, 0.0), size=(40.0, 30.0, 20.0)):
    """An OBJ of a box from `low`, `size` on its edges, as a CAD program might place it."""
    x0, y0, z0 = low
    x1, y1, z1 = (a + b for a, b in zip(low, size))
    corners = [(x, y, z) for x in (x0, x1) for y in (y0, y1) for z in (z0, z1)]
    path.write_text(''.join(f'v {x} {y} {z}\n' for x, y, z in corners)
                    + 'f 1 2 3\nf 5 6 7\n')
    return path


def satellite(**kw):
    fields = dict(tag=12, name='Weather satellite')
    fields.update(kw)
    return model.ScanObject(**fields)


def test_the_station_and_arm_vision_name_the_faces_and_units_alike(vision):
    p = vision.placement
    assert list(shape.FACES) == list(p.FACES)
    for face, axis in shape.FACES.items():
        sign, letter = (1.0 if axis[0] == '+' else -1.0), 'XYZ'.index(axis[1])
        assert p.FACES[face] == tuple(sign if i == letter else 0.0 for i in range(3))
    assert shape.UNITS_MM == p.UNITS_MM


def test_the_turn_offset_and_centre_round_trip():
    obj = satellite(model_file='model.obj', model_size_mm=(40.0, 30.0, 20.0),
                    model_centre_mm=(30.0, -5.0, 10.0), tag_face='front', tag_up='left',
                    tag_offset_mm=(5.0, -3.0))
    data = model.to_dict(obj)
    assert data['tag_up'] == 'left' and data['tag_offset_mm'] == [5.0, -3.0]
    assert data['model_centre_mm'] == [30.0, -5.0, 10.0]
    assert model.from_dict(json.loads(json.dumps(data))) == obj


def test_an_older_object_reads_as_centred_the_usual_way():
    data = model.to_dict(satellite())
    for key in ('tag_up', 'tag_offset_mm', 'model_centre_mm'):
        del data[key]
    obj = model.from_dict(data)
    assert (obj.tag_up, obj.tag_offset_mm, obj.model_centre_mm) == ('', (0.0, 0.0), ())
    assert obj.placement.up_face == 'back'


def test_a_turn_off_the_face_or_an_offset_past_its_edge_is_refused():
    (said,) = model.validate(satellite(tag_face='top', tag_up='top'))
    assert 'front, back, left, right' in said
    past = satellite(model_file='model.obj', model_size_mm=(40.0, 30.0, 20.0),
                     tag_face='top', tag_offset_mm=(25.0, 0.0))
    (said,) = model.validate(past)
    assert '25 mm right' in said and '20 mm' in said
    assert model.validate(satellite(tag_offset_mm=(25.0, 0.0))) == []   # no model, no edge


def test_the_store_writes_the_models_centre_and_forgets_it_with_the_model(store, tmp_path):
    saved = store.save(satellite(), new=True, new_model=box_obj(tmp_path / 'sat.obj'))
    assert saved.model_size_mm == (40.0, 30.0, 20.0)
    assert saved.model_centre_mm == (30.0, -5.0, 10.0)
    data = json.loads((store.folder(12) / 'object.json').read_text())
    assert data['model_centre_mm'] == [30.0, -5.0, 10.0]
    gone = store.save(saved, remove_model=True)
    assert gone.model_centre_mm == ()


def test_the_localiser_reads_what_the_store_writes(store, tmp_path, vision):
    store.save(satellite(tag_face='left', tag_up='top', tag_offset_mm=(2.0, 1.0),
                         model_units='mm'), new=True, new_model=box_obj(tmp_path / 'sat.obj'))
    catalog, problems = vision.tags.with_objects(vision.tags.load_catalog(TAGS_YAML),
                                                 store.objects_dir)
    assert problems == []
    tag = catalog.get(12)
    assert tag.box_mm == (40.0, 30.0, 20.0) and tag.model_centre_mm == (30.0, -5.0, 10.0)
    assert (tag.placement.face, tag.placement.up_face, tag.placement.offset_mm) == (
        'left', 'top', (2.0, 1.0))
    spec = vision.tag_objects.spec_for(tag)
    assert (spec.name, spec.kind, spec.shape) == ('tag_12', 'object', 'mesh')
    assert spec.mesh.startswith('file://') and spec.mesh.endswith('/model.obj')
    assert spec.mesh_centre == pytest.approx((30.0, -5.0, 10.0))
    # On its left face, top up, 2 mm right and 1 mm up: 20 mm out along -X,
    # its right is the model's front (-Y).
    r, p = vision.placement.tag_in_box(spec.placement, spec.box_m)
    assert np.allclose(p, (-0.020, -0.002, 0.001))


def test_an_object_without_a_model_is_a_place_the_size_of_its_tag(store, vision):
    store.save(satellite(), new=True)
    catalog, _ = vision.tags.with_objects(vision.tags.load_catalog(TAGS_YAML), store.objects_dir)
    spec = vision.tag_objects.spec_for(catalog.get(12))
    assert spec.kind == 'place' and spec.shape == 'box'
    assert spec.box_m[0] == pytest.approx(0.020 * 12 / 8)


# --- the editor ------------------------------------------------------------------

@pytest.fixture
def editor(qapp, store, tmp_path):
    from arm_station.ui.objects_editor import ObjectsEditor
    calls = {'model': None}
    editor = ObjectsEditor(store, reserved=(501,), pick_file=lambda parent: None,
                           save_as=lambda parent, suggested: None,
                           confirm=lambda parent, obj: True, reuse=lambda parent, t, n: True,
                           pick_model=lambda parent: calls['model'])
    editor.calls = calls
    return editor


def ups_offered(editor):
    return [editor.up_box.itemData(i) for i in range(editor.up_box.count())]


def choose_face(editor, face):
    editor.face_box.setCurrentIndex(list(shape.FACES).index(face))
    editor.face_box.activated.emit(editor.face_box.currentIndex())


def test_the_tags_turn_follows_its_face_and_starts_the_usual_way(editor, tmp_path):
    editor.new_object()
    editor.name_edit.setText('Satellite')
    assert not editor.up_box.isEnabled() and not editor.right_box.isEnabled()
    editor.calls['model'] = str(box_obj(tmp_path / 'sat.obj'))
    editor.choose_model.click()
    assert editor.up_box.isEnabled() and editor.right_box.isEnabled()
    assert ups_offered(editor) == ['front', 'back', 'left', 'right']
    assert editor.up_box.currentData() == 'back' and 'usual' in editor.up_box.currentText()
    choose_face(editor, 'front')
    assert ups_offered(editor) == ['top', 'bottom', 'left', 'right']
    assert editor.up_box.currentData() == 'top'
    editor.up_box.setCurrentIndex(ups_offered(editor).index('left'))
    choose_face(editor, 'back')                    # left still lies along the back
    assert editor.up_box.currentData() == 'left'


def test_the_turn_and_offset_are_saved_and_loaded_back(editor, store, tmp_path):
    editor.new_object()
    editor.name_edit.setText('Satellite')
    editor.calls['model'] = str(box_obj(tmp_path / 'sat.obj'))
    editor.choose_model.click()
    choose_face(editor, 'right')
    editor.up_box.setCurrentIndex(ups_offered(editor).index('bottom'))
    editor.right_box.setValue(4.5)
    editor.up_offset_box.setValue(-2.0)
    assert editor.save()
    saved = store.load(1)
    assert (saved.tag_face, saved.tag_up, saved.tag_offset_mm) == ('right', 'bottom', (4.5, -2.0))
    editor.refresh()                               # nothing chosen: the form is cleared
    editor.refresh(select=saved.tag)
    assert editor.face_box.currentData() == 'right' and editor.up_box.currentData() == 'bottom'
    assert (editor.right_box.value(), editor.up_offset_box.value()) == (4.5, -2.0)


def test_an_offset_past_the_faces_edge_is_refused_in_words(editor, tmp_path):
    editor.new_object()
    editor.name_edit.setText('Satellite')
    editor.calls['model'] = str(box_obj(tmp_path / 'sat.obj'))
    editor.choose_model.click()
    editor.up_offset_box.setValue(16.0)            # the top's up runs along y: 30 mm
    assert not editor.save()
    assert '16 mm up' in editor.problems_label.text()
