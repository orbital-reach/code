"""Teachers' tagged objects (D-052): the model, the store, the printed tag,
OBJECTS AND TAGS, and the card a scan opens.

Offscreen. The editor's file picker, PDF opener and delete confirmation are
handed in, as mission_editor's are. The printed tag is checked the way
arm_vision's sheet is (fiducial-tags.md s4): rendered with pdftoppm and read
back by the real detector, at the size the page says.
"""

import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest
from PyQt5.QtGui import QImage

from arm_station.cameras import tags as tv
from arm_station.objects import model, printing, shape
from arm_station.objects.library import ObjectLibrary
from arm_station.objects.store import ObjectStore, TagsUsedUp
from arm_station.sound import state as sound_state

VISION_SRC = Path(__file__).resolve().parents[2] / 'arm_vision'
TAGS_YAML = VISION_SRC / 'config' / 'tags.yaml'


@pytest.fixture
def vision():
    """arm_vision from this checkout, never the installed copy."""
    if str(VISION_SRC) not in sys.path:
        sys.path.insert(0, str(VISION_SRC))
    import arm_vision.tag_sheet
    import arm_vision.tags
    assert str(VISION_SRC) in arm_vision.tags.__file__, arm_vision.tags.__file__
    return arm_vision


class Clock:
    def __init__(self):
        self.n = 0

    def __call__(self):
        self.n += 1
        return f'2026-10-29T20:00:{self.n:02d}+00:00'


@pytest.fixture
def store(tmp_path):
    return ObjectStore(tmp_path / 'data', clock=Clock())


def satellite(tag=12, **kw):
    fields = dict(name='Weather satellite', kind='A satellite that watches clouds',
                  facts=('It goes round the Earth.', 'It takes pictures of storms.'))
    fields.update(kw)
    return model.ScanObject(tag=tag, **fields)


def cube_stl(path, side=30.0, binary=True):
    """A box `side` on each edge from the origin, as a CAD program would save it."""
    s = side
    corners = [(0, 0, 0), (s, 0, 0), (s, s, 0), (0, s, 0),
               (0, 0, s), (s, 0, s), (s, s, s), (0, s, s)]
    faces = [(0, 1, 2), (0, 2, 3), (4, 5, 6), (4, 6, 7), (0, 1, 5), (0, 5, 4),
             (2, 3, 7), (2, 7, 6), (1, 2, 6), (1, 6, 5), (0, 3, 7), (0, 7, 4)]
    if binary:
        import struct
        data = b'solid cube'.ljust(80, b' ') + struct.pack('<I', len(faces))
        for f in faces:
            data += struct.pack('<12fH', 0, 0, 0, *corners[f[0]], *corners[f[1]],
                                *corners[f[2]], 0)
        path.write_bytes(data)
    else:
        lines = ['solid cube']
        for f in faces:
            lines += ['facet normal 0 0 0', ' outer loop']
            lines += [f'  vertex {x} {y} {z}' for x, y, z in (corners[i] for i in f)]
            lines += [' endloop', 'endfacet']
        path.write_text('\n'.join(lines + ['endsolid cube']) + '\n')
    return path


def a_picture(tmp_path, name='photo.png'):
    image = QImage(40, 30, QImage.Format_RGB888)
    image.fill(0x3366aa)
    path = tmp_path / name
    image.save(str(path))
    return path


# --- the model ----------------------------------------------------------------

def test_the_real_size_comes_from_the_measured_bar():
    obj = satellite(printed_mm=20.0)
    assert not obj.measured and obj.size_mm == 20.0
    measured = satellite(printed_mm=20.0, bar_mm=94.92)
    assert measured.measured
    assert measured.size_mm == pytest.approx(18.984)


def test_every_problem_is_listed_at_once():
    obj = model.ScanObject(tag=600, name=' ', printed_mm=25.0, bar_mm=50.0,
                           facts=('x' * 400,))
    problems = model.validate(obj)
    assert len(problems) == 5, problems
    assert any('1 to 499' in p for p in problems)
    assert any('not believable' in p for p in problems)


def test_a_round_trip_keeps_everything_and_writes_the_size_for_the_detector():
    obj = satellite(bar_mm=94.92, picture='picture.jpg', created='a', modified='b',
                    extra={'from_a_newer_station': 1})
    data = model.to_dict(obj)
    assert data['size_mm'] == pytest.approx(18.984)
    assert data['from_a_newer_station'] == 1
    assert model.from_dict(json.loads(json.dumps(data))) == obj


def test_a_bad_file_says_what_is_wrong():
    with pytest.raises(model.ObjectError) as e:
        model.from_dict({'tag': 'twelve', 'name': 3, 'facts': 'one'})
    assert len(e.value.problems) == 3, e.value.problems


def test_listen_reads_the_whole_card():
    words = model.card_words(satellite(), 'Found by the Wrist camera.')
    assert words == ('Weather satellite. A satellite that watches clouds. It goes round '
                     'the Earth. It takes pictures of storms. Found by the Wrist camera.')


# --- the store ------------------------------------------------------------------

def test_saved_objects_load_back_in_tag_order(store):
    store.save(satellite(30), new=True)
    store.save(satellite(12, name='Rover'), new=True)
    objects, problems = store.load_all()
    assert [o.tag for o in objects] == [12, 30] and problems == ()
    assert objects[0].name == 'Rover' and objects[0].created


def test_a_new_object_cannot_take_a_tag_already_used(store):
    store.save(satellite(12), new=True)
    with pytest.raises(model.ObjectError, match='already belongs'):
        store.save(satellite(12, name='Other'), new=True)


def test_when_every_number_is_used_the_oldest_deleted_one_is_offered(store, monkeypatch):
    monkeypatch.setattr(model, 'LAST_TAG', 4)
    for tag in (1, 2, 3, 4):
        store.save(satellite(tag, name=f'Thing {tag}'), new=True)
    with pytest.raises(TagsUsedUp) as used:
        store.next_free_tag()
    assert used.value.reusable == ()
    store.delete(3)
    store.delete(1)
    with pytest.raises(TagsUsedUp) as used:
        store.next_free_tag()
    assert [(t, n) for t, n, _ in used.value.reusable] == [(3, 'Thing 3'), (1, 'Thing 1')]
    store.save(satellite(3, name='New thing'), new=True)       # reused
    with pytest.raises(TagsUsedUp) as used:
        store.next_free_tag()
    assert [t for t, _, _ in used.value.reusable] == [1]


def test_the_next_tag_skips_used_trashed_and_reserved(store):
    assert store.next_free_tag() == 1
    store.save(satellite(1), new=True)
    store.save(satellite(2), new=True)
    store.delete(2)                    # still on paper somewhere
    assert store.next_free_tag(reserved=(3,)) == 4


def test_a_picture_is_copied_in_and_replaced(store, tmp_path):
    saved = store.save(satellite(), a_picture(tmp_path, 'a.png'), new=True)
    assert saved.picture == 'picture.png'
    assert store.picture_file(saved).is_file()
    again = store.save(saved, a_picture(tmp_path, 'b.jpg'))
    folder = store.folder(12)
    assert again.picture == 'picture.jpg'
    assert sorted(p.name for p in folder.iterdir()) == ['object.json', 'picture.jpg']
    gone = store.save(again, remove_picture=True)
    assert gone.picture == '' and not list(folder.glob('picture.*'))


def test_one_broken_object_costs_only_itself(store):
    store.save(satellite(12), new=True)
    (store.objects_dir / 'tag_013').mkdir()
    (store.objects_dir / 'tag_013' / 'object.json').write_text('{oops')
    objects, problems = store.load_all()
    assert [o.tag for o in objects] == [12]
    assert [p.folder for p in problems] == ['tag_013']


def test_an_interrupted_swap_is_put_back(store):
    store.save(satellite(12), new=True)
    store.folder(12).rename(store.objects_dir / '.outgoing-tag_012-abcd')
    again = ObjectStore(store.root)
    assert again.load(12).name == 'Weather satellite'


def test_the_detector_reads_what_the_store_writes(store, vision):
    store.save(satellite(12, bar_mm=94.92), new=True)
    base = vision.tags.load_catalog(TAGS_YAML)
    catalog, problems = vision.tags.with_objects(base, store.objects_dir)
    assert problems == []
    assert catalog.get(12).size_mm == pytest.approx(18.984)


# --- the 3D model --------------------------------------------------------------------

@pytest.mark.parametrize('binary', [True, False])
def test_an_stl_from_a_cad_program_gives_its_size(tmp_path, binary):
    path = cube_stl(tmp_path / 'cube.stl', 30.0, binary=binary)
    assert shape.size_mm(path) == (30.0, 30.0, 30.0)
    assert shape.size_mm(path, 'cm') == (300.0, 300.0, 300.0)


def test_an_obj_gives_its_size(tmp_path):
    path = tmp_path / 'part.obj'
    path.write_text('# from a CAD program\nv 0 0 0\nv 1.5 0 0\nv 0 2 0\nv 0 0 0.5\nf 1 2 3\n')
    assert shape.size_mm(path, 'in') == (38.1, 50.8, 12.7)


def test_a_file_that_is_not_a_model_is_refused(tmp_path):
    bad = tmp_path / 'notes.stl'
    bad.write_bytes(bytes(range(256)) * 3)
    with pytest.raises(shape.ShapeError):
        shape.size_mm(bad)
    with pytest.raises(shape.ShapeError, match='not an STL or OBJ'):
        shape.size_mm(tmp_path / 'part.step')


def test_a_units_mistake_is_caught():
    assert shape.check_size((30.0, 30.0, 30.0)) == ''
    assert 'check its units' in shape.check_size((3000.0, 3000.0, 3000.0))
    assert 'check its units' in shape.check_size((0.03, 0.03, 0.03))


def test_the_model_is_kept_with_its_size_and_tag_face(store, tmp_path):
    saved = store.save(satellite(tag_face='front'), new=True,
                       new_model=cube_stl(tmp_path / 'Cube v3.STL'))
    assert saved.model_file == 'model.stl' and saved.model_size_mm == (30.0, 30.0, 30.0)
    data = json.loads((store.folder(12) / 'object.json').read_text())
    assert data['model_size_mm'] == [30.0, 30.0, 30.0] and data['tag_face'] == 'front'
    assert store.model_file(saved).is_file()
    in_cm = store.save(replace_units(saved, 'cm'))
    assert in_cm.model_size_mm == (300.0, 300.0, 300.0)
    gone = store.save(in_cm, remove_model=True)
    assert gone.model_file == '' and gone.model_size_mm == ()
    assert not list(store.folder(12).glob('model.*'))


def replace_units(obj, units):
    from dataclasses import replace
    return replace(obj, model_units=units)


def test_a_model_in_the_wrong_units_is_refused(store, tmp_path):
    with pytest.raises(model.ObjectError, match='check its units'):
        store.save(satellite(model_units='m'), new=True,
                   new_model=cube_stl(tmp_path / 'cube.stl'))


# --- the printed tag ---------------------------------------------------------------

@pytest.mark.skipif(shutil.which('pdftoppm') is None, reason='needs pdftoppm')
def test_the_printed_tag_reads_back_as_its_number_at_its_size(tmp_path, vision):
    import cv2
    pdf = tmp_path / 'tag.pdf'
    pdf.write_bytes(printing.tag_pdf(satellite(42, printed_mm=30.0)))
    subprocess.run(['pdftoppm', '-r', '300', '-gray', '-png', str(pdf),
                    str(tmp_path / 'page')], check=True)
    (page,) = tmp_path.glob('page*.png')
    gray = cv2.imread(str(page), cv2.IMREAD_GRAYSCALE)
    (seen,) = vision.tags.Finder(printing.FAMILY).find(gray)
    assert seen.id == 42
    assert seen.side_px / 300 * 25.4 == pytest.approx(30.0, abs=0.3)


# --- the seeds for the manual's printed parts (2026-12-01) ----------------------------

PART_TAGS = tuple(range(479, 497))


def shipped_parts():
    from arm_station.objects.store import SEED_DIR
    found = []
    for tag in PART_TAGS:
        folder = SEED_DIR / f'tag_{tag:03d}'
        data = json.loads((folder / 'object.json').read_text(encoding='utf-8'))
        found.append((folder, model.from_dict(data)))
    return found


def test_the_part_seeds_are_whole_objects_a_teacher_could_have_saved(qapp, vision):
    parts = shipped_parts()
    assert [obj.tag for _f, obj in parts] == list(PART_TAGS)
    names = [obj.name for _f, obj in parts]
    assert len(set(names)) == len(names), names
    for folder, obj in parts:
        assert model.validate(obj) == [], (obj.tag, model.validate(obj))
        assert obj.facts and obj.kind, obj.tag
        if obj.picture:
            assert not QImage(str(folder / obj.picture)).isNull(), obj.tag
        # The tag.pdf SAVE TAG AS would write for it, so a reprint matches.
        assert (folder / 'tag.pdf').read_bytes() == printing.tag_pdf(obj), obj.tag


@pytest.mark.skipif(shutil.which('pdftoppm') is None, reason='needs pdftoppm')
def test_each_part_seeds_tag_pdf_is_its_own_number_at_its_own_size(tmp_path, vision):
    import cv2
    for folder, obj in shipped_parts():
        pdf = folder / 'tag.pdf'
        out = tmp_path / str(obj.tag)
        subprocess.run(['pdftoppm', '-r', '300', '-gray', '-png', str(pdf), str(out)],
                       check=True)
        (page,) = tmp_path.glob(f'{obj.tag}*.png')
        gray = cv2.imread(str(page), cv2.IMREAD_GRAYSCALE)
        (seen,) = vision.tags.Finder(printing.FAMILY).find(gray)
        assert seen.id == obj.tag
        assert seen.side_px / 300 * 25.4 == pytest.approx(obj.printed_mm, abs=0.3), obj.tag


# --- the library: names for the tiles, objects for the cards --------------------------

def test_a_teachers_name_is_used_over_tags_yaml(store, tmp_path):
    store.save(satellite(12, picture=''), a_picture(tmp_path), new=True)
    library = ObjectLibrary(store, {501: 'test cube'})
    assert library.names() == {501: 'test cube', 12: 'Weather satellite'}
    assert library.object(12).kind == 'A satellite that watches clouds'
    assert library.picture(12).is_file() and library.picture(501) is None
    assert library.reserved == (501,)


def test_the_station_object_tags_are_tags_yamls_objects(vision):
    """#501 is the test cube's paper; a size-test tag may not take an object."""
    catalog = vision.tags.load_catalog(TAGS_YAML)
    assert model.STATION_OBJECT_TAGS == tuple(t.id for t in catalog.with_role('object'))


def test_the_test_cube_may_have_an_object_and_no_other_tag_past_499(store):
    assert model.validate(satellite(501)) == []
    for tag in (500, 502, 600):
        assert any('1 to 499, or 501' in p for p in model.validate(satellite(tag))), tag
    store.save(satellite(501), new=True)
    objects, problems = store.load_all()
    assert [o.tag for o in objects] == [501] and problems == ()
    library = ObjectLibrary(store, {501: 'test cube'})
    assert library.names() == {501: 'Weather satellite'}


def test_the_library_follows_the_editor(store):
    library = ObjectLibrary(store)
    store.save(satellite(12), new=True)
    assert library.object(12) is None
    library.reload()
    assert library.object(12) is not None


# --- OBJECTS AND TAGS ------------------------------------------------------------------

@pytest.fixture
def editor(qapp, store, tmp_path):
    from arm_station.ui.objects_editor import ObjectsEditor
    calls = {'save_as': tmp_path / 'stick' / 'tag.pdf', 'suggested': [], 'confirm': True,
             'pick': None, 'model': None, 'reuse': [], 'reuse_answer': True}
    (tmp_path / 'stick').mkdir()

    def save_as(parent, suggested):
        calls['suggested'].append(suggested)
        return calls['save_as'] and str(calls['save_as'])

    def reuse(parent, tag, name):
        calls['reuse'].append((tag, name))
        return calls['reuse_answer']
    editor = ObjectsEditor(store, reserved=(501,),
                           pick_file=lambda parent: calls['pick'], save_as=save_as,
                           confirm=lambda parent, obj: calls['confirm'], reuse=reuse,
                           pick_model=lambda parent: calls['model'])
    editor.calls = calls
    return editor


def fill(editor, name='Weather satellite', kind='A satellite', facts='One.\n\nTwo.\n'):
    editor.name_edit.setText(name)
    editor.kind_edit.setText(kind)
    editor.facts_edit.setPlainText(facts)


def test_a_new_object_gets_the_next_tag_and_saves(editor, store):
    editor.new_object()
    assert editor.tag_label.text() == '1  (new)'
    fill(editor)
    changed = []
    editor.changed.connect(lambda: changed.append(1))
    assert editor.save()
    (obj,) = store.load_all()[0]
    assert (obj.tag, obj.name, obj.facts) == (1, 'Weather satellite', ('One.', 'Two.'))
    assert changed == [1]
    assert editor.list_widget.count() == 1 and editor.tag_label.text() == '1'


def test_a_nameless_object_is_refused_with_the_reason(editor, store):
    editor.new_object()
    assert not editor.save()
    assert 'it needs a name' in editor.problems_label.text()
    assert store.load_all()[0] == ()


def test_save_tag_as_saves_the_object_and_its_tag_where_chosen(editor, store, tmp_path):
    editor.new_object()
    fill(editor)
    assert editor.save_tag()
    assert editor.calls['suggested'] == ['weather_satellite_tag_1.pdf']
    chosen = tmp_path / 'stick' / 'tag.pdf'
    assert chosen.read_bytes().startswith(b'%PDF')
    assert store.tag_pdf(1).read_bytes() == chosen.read_bytes()      # a copy kept
    assert store.load(1).name == 'Weather satellite'


def test_a_name_without_pdf_gets_it_and_a_cancel_saves_no_tag(editor, tmp_path):
    editor.new_object()
    fill(editor)
    editor.calls['save_as'] = tmp_path / 'stick' / 'my tag'
    assert editor.save_tag()
    assert (tmp_path / 'stick' / 'my tag.pdf').is_file()
    editor.calls['save_as'] = None
    assert not editor.save_tag()
    assert 'not saved anywhere' in editor.problems_label.text()


def test_used_up_numbers_offer_a_deleted_one_or_say_to_delete(editor, store, monkeypatch):
    monkeypatch.setattr(model, 'LAST_TAG', 2)
    store.save(satellite(1, name='Old rover'), new=True)
    store.save(satellite(2), new=True)
    assert not editor.new_object()
    assert 'Delete one' in editor.empty_label.text() and editor.editor.isHidden()
    store.delete(1)
    editor.calls['reuse_answer'] = False
    assert not editor.new_object()
    assert editor.calls['reuse'] == [(1, 'Old rover')]
    editor.calls['reuse_answer'] = True
    assert editor.new_object()
    assert editor.tag_label.text() == '1  (new)'


def test_a_chosen_model_shows_its_size_and_is_saved(editor, store, tmp_path):
    editor.new_object()
    fill(editor)
    assert 'None' in editor.model_label.text() and not editor.face_box.isEnabled()
    editor.calls['model'] = str(cube_stl(tmp_path / 'cube.stl'))
    editor.choose_model.click()
    assert '30 x 30 x 30 mm' in editor.model_label.text()
    editor.units_box.setCurrentIndex(list(shape.UNITS_MM).index('m'))
    editor.units_box.activated.emit(editor.units_box.currentIndex())
    assert 'check its units' in editor.model_label.text()
    assert not editor.save()
    editor.units_box.setCurrentIndex(0)
    editor.face_box.setCurrentIndex(list(shape.FACES).index('front'))
    assert editor.save()
    saved = store.load(1)
    assert saved.model_size_mm == (30.0, 30.0, 30.0) and saved.tag_face == 'front'


def test_the_measured_bar_sets_the_real_size(editor, store):
    editor.new_object()
    fill(editor)
    assert 'Not measured yet' in editor.size_status.text()
    editor.bar_edit.setText('94,92')            # a comma, as some people type it
    editor.bar_edit.textEdited.emit('94,92')
    assert '18.98 mm' in editor.size_status.text()
    assert editor.save()
    assert store.load(1).size_mm == pytest.approx(18.984)


def test_the_test_cubes_tag_is_never_printed_again(editor, store):
    """Its paper's size is tags.yaml's: a new print would not be that size."""
    store.save(satellite(501, printed_mm=20.0, bar_mm=93.55), new=True)
    editor.refresh(select=501)
    assert 'not printed again' in editor.size_status.text()
    assert not editor.save_tag_button.isEnabled()
    assert not editor.size_box.isEnabled() and not editor.bar_edit.isEnabled()
    editor.new_object()
    assert editor.save_tag_button.isEnabled() and editor.size_box.isEnabled()
    assert 'Not measured yet' in editor.size_status.text()


def test_an_unbelievable_bar_is_refused(editor, store):
    editor.new_object()
    fill(editor)
    editor.bar_edit.setText('9.5')
    assert not editor.save()
    assert 'not believable' in editor.problems_label.text()


def test_changing_the_print_size_forgets_the_measurement(editor):
    editor.new_object()
    fill(editor)
    editor.bar_edit.setText('95')
    editor.size_box.setCurrentIndex(1)
    editor.size_box.activated.emit(1)
    assert editor.bar_edit.text() == ''
    assert 'exactly 30 mm' in editor.size_status.text()


def test_a_picture_is_chosen_shrunk_and_saved(editor, store, tmp_path):
    editor.new_object()
    fill(editor)
    editor.calls['pick'] = str(a_picture(tmp_path))
    editor.choose_picture.click()
    assert editor.picture.has_picture
    assert editor.save()
    assert store.picture_file(store.load(1)).is_file()


def test_delete_asks_and_moves_it_to_the_trash(editor, store):
    store.save(satellite(12), new=True)
    editor.refresh(select=12)
    editor.calls['confirm'] = False
    assert not editor.delete() and store.load_all()[0]
    editor.calls['confirm'] = True
    assert editor.delete()
    assert store.load_all()[0] == () and editor.list_widget.count() == 0


def test_choosing_from_the_list_fills_the_form(editor, store):
    store.save(satellite(12, bar_mm=95.0), new=True)
    store.save(satellite(30, name='Rover'), new=True)
    editor.refresh()
    editor.list_widget.setCurrentRow(1)
    assert editor.name_edit.text() == 'Rover' and editor.tag_label.text() == '30'
    editor.list_widget.setCurrentRow(0)
    assert editor.bar_edit.text() == '95'


def test_the_options_menu_offers_it_behind_the_pin(qapp, monkeypatch):
    from arm_station.ui import mission_view, pin_dialog
    asked = []
    monkeypatch.setattr(pin_dialog, 'require', lambda parent, what: asked.append(what) or False)
    view = mission_view.MissionView(store=None)
    seen = []
    view.objects_requested.connect(lambda: seen.append(1))
    view.objects_action.trigger()
    assert asked == ['change the objects and their tags'] and seen == []
    monkeypatch.setattr(pin_dialog, 'require', lambda parent, what: True)
    view.objects_action.trigger()
    assert seen == [1]


# --- the card ----------------------------------------------------------------------------

def a_scan(distance=0.23):
    return tv.Scan(camera_id='wrist', camera_label='Wrist', tag_id=12,
                   name='Weather satellite', distance_m=distance)


@pytest.fixture
def card(qapp):
    from arm_station.ui.object_card import ObjectCard
    card = ObjectCard()
    yield card
    card.close()


def test_the_card_shows_what_the_teacher_wrote(card, tmp_path):
    card.show_scan(a_scan(), satellite(), a_picture(tmp_path))
    assert card.isVisible()
    assert card.name_label.text() == 'Weather satellite'
    assert card.kind_label.text() == 'A satellite that watches clouds'
    assert card.facts_label.text() == 'It goes round the Earth.\n\nIt takes pictures of storms.'
    assert card.found_label.text() == 'Found by the Wrist camera, 23 cm away.'
    assert card.picture.has_picture and not card.picture.isHidden()


def test_a_tag_nobody_wrote_about_still_gets_a_card(card):
    card.show_scan(tv.Scan('overhead', 'Overhead', 501, 'Test cube', None))
    assert card.name_label.text() == 'Test cube'
    assert card.kind_label.isHidden() and card.picture.isHidden()
    assert 'Nobody has written' in card.facts_label.text()
    assert card.found_label.text() == 'Found by the Overhead camera.'


def test_listen_reads_it_and_stop_stops_it(card):
    said, stopped = [], []
    card.speak_requested.connect(said.append)
    card.stop_speaking_requested.connect(lambda: stopped.append(1))
    card.show_scan(a_scan(), satellite())
    assert card.speak_button.isHidden()                 # no voice yet
    card.set_sound_state(sound_state.READY)
    card.speak_button.click()
    assert said == [model.card_words(satellite(), 'Found by the Wrist camera, 23 cm away.')]
    card.set_sound_state(sound_state.SPEAKING)
    assert card.speak_button.text() == 'STOP'
    card.close()
    assert stopped == [1]
