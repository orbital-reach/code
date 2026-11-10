"""A thing with a printed tag on it, as a teacher describes it (D-052).

A student scans the tag (the camera tiles, `cameras/tags.py`) and its card
opens: the name, what kind of thing it is, a few facts, a picture. A teacher
makes one in OBJECTS AND TAGS, which also saves its tag to print.

**THE TAG'S REAL SIZE IS MEASURED, NOT TRUSTED.** The detector turns a tag's
size into a distance, and a printer that scales the page makes every
distance wrong by the same ratio, silently: the first size sheet printed at
94.92% (docs/fiducial-tags.md s9). So the printed page carries a 100 mm
bar, the teacher types what it measured, and `size_mm` is the drawn size
times that over 100. Until it is measured, the drawn size is used and the
editor says so.

**TEACHERS' TAGS ARE 1 TO 499.** 500 and up are arm_vision's own tags.yaml
(the size test sheet and the test cube), and 0 is left out because a stray
square of print is likeliest to decode as it. `store.ObjectStore` picks
the lowest free one.

**AND #501, THE TEST CUBE, MAY HAVE AN OBJECT TOO** (2026-11-10,
STATION_OBJECT_TAGS): it is already printed and stuck on a cube, so an
object on it gives that paper a card and a sound without reprinting
anything. Its size and box stay tags.yaml's, which measured the paper
(arm_vision/tags.py `with_objects`); the editor will not print it again.

**A 3D MODEL IS OPTIONAL** (objects/shape.py): an STL or OBJ from a CAD
program, its units, its size and centre in mm, and where on it the tag is:
the face, which way the tag's top points along it (`tag_up`, '' for the
usual way), and the tag's centre from the face's centre (`tag_offset_mm`,
right and up looking at the tag). arm_vision's placement.py says what each
means, and its tag_objects reads them for assisted mode (D-053).

**A SOUND IS OPTIONAL** (D-062): a file in its folder, of the kinds a
mission's song may be. Scanned, its card plays it in full. With `sound_near`
(the usual), it is heard before that too: faint once a camera has seen its
tag, louder and clearer as the arm comes near (sound/object_sounds.py).

**json, like a mission** (missions/model.py), with `size_mm` written out:
arm_vision's tag_detector reads `tag` and `size_mm` from the same file
(contracts section 5), and never needs this module.
"""

from dataclasses import dataclass, field

from arm_vision import placement

from arm_station.missions.model import MUSIC_EXTENSIONS
from arm_station.objects import shape

SCHEMA_VERSION = 1
FIRST_TAG, LAST_TAG = 1, 499
# tags.yaml's tags with role `object`: printed, measured and on something
# already, so an object may describe one (its card, name and sound) though
# it is outside the teachers' numbers. A test holds this to tags.yaml.
STATION_OBJECT_TAGS = (501,)
# The black square as drawn. 20 mm, with its two cells of white, is the
# largest that fits a 30 mm cube face (fiducial-tags.md s9).
PRINT_SIZES_MM = (20.0, 30.0, 40.0, 60.0)
DEFAULT_PRINT_MM = 20.0
BAR_MM = 100.0
# A measured bar outside this is a typo or a page printed "fit to page",
# and is refused rather than believed.
BAR_RANGE_MM = (80.0, 120.0)
MAX_NAME = 60
MAX_KIND = 60
MAX_FACTS = 8
MAX_FACT = 300


class ObjectError(ValueError):
    """Every problem with an object, at once."""

    def __init__(self, problems):
        self.problems = tuple(problems)
        super().__init__('; '.join(self.problems))


@dataclass(frozen=True)
class ScanObject:
    """One tagged thing: its tag, its card, and how its tag printed."""

    tag: int
    name: str
    kind: str = ''
    facts: tuple = ()
    picture: str = ''                 # relative to its folder, '' for none
    printed_mm: float = DEFAULT_PRINT_MM
    bar_mm: float = None              # the check bar as measured; None if not yet
    model_file: str = ''              # relative to its folder, '' for none
    model_units: str = 'mm'
    model_size_mm: tuple = ()         # (x, y, z), worked out by the store
    tag_face: str = 'top'             # shape.FACES
    tag_up: str = ''                  # placement.ups(tag_face); '' = the usual
    tag_offset_mm: tuple = (0.0, 0.0)  # right, up of the face's centre
    model_centre_mm: tuple = ()       # its box's centre, worked out by the store
    sound: str = ''                   # relative to its folder, '' for none (D-062)
    sound_near: bool = True           # heard once seen, before it is scanned
    created: str = ''
    modified: str = ''
    extra: dict = field(default_factory=dict, compare=False)

    @property
    def measured(self) -> bool:
        return self.bar_mm is not None

    @property
    def placement(self):
        """Where its tag is on its model (arm_vision/placement.py)."""
        return placement.Placement(self.tag_face, self.tag_up, tuple(self.tag_offset_mm))

    @property
    def size_mm(self) -> float:
        """The black square's real edge: as drawn, scaled by the measured bar."""
        if self.bar_mm is None:
            return self.printed_mm
        return self.printed_mm * self.bar_mm / BAR_MM


def validate(obj: ScanObject) -> list:
    """Every problem with `obj`, in the words the editor shows."""
    problems = []
    if not isinstance(obj.tag, int) or not (FIRST_TAG <= obj.tag <= LAST_TAG
                                            or obj.tag in STATION_OBJECT_TAGS):
        station = ', '.join(str(t) for t in STATION_OBJECT_TAGS)
        problems.append(f'its tag number must be {FIRST_TAG} to {LAST_TAG}, or {station}')
    if not obj.name.strip():
        problems.append('it needs a name')
    elif len(obj.name) > MAX_NAME:
        problems.append(f'its name is longer than {MAX_NAME} letters')
    if len(obj.kind) > MAX_KIND:
        problems.append(f'what kind of thing it is is longer than {MAX_KIND} letters')
    if len(obj.facts) > MAX_FACTS:
        problems.append(f'it has more than {MAX_FACTS} facts')
    for number, fact in enumerate(obj.facts, start=1):
        if len(fact) > MAX_FACT:
            problems.append(f'fact {number} is longer than {MAX_FACT} letters')
    if obj.printed_mm not in PRINT_SIZES_MM:
        sizes = ', '.join(f'{s:g}' for s in PRINT_SIZES_MM)
        problems.append(f'its tag must print at {sizes} mm')
    if obj.bar_mm is not None and not BAR_RANGE_MM[0] <= obj.bar_mm <= BAR_RANGE_MM[1]:
        problems.append(
            f'a check bar of {obj.bar_mm:g} mm is not believable: it is 100 mm '
            f'printed at actual size. Reprint at 100% ("Actual size") and measure '
            f'again')
    if obj.sound and not obj.sound.lower().endswith(MUSIC_EXTENSIONS):
        kinds = ', '.join(e[1:].upper() for e in MUSIC_EXTENSIONS)
        problems.append(f'its sound must be one of {kinds}')
    if obj.model_units not in shape.UNITS_MM:
        problems.append(f'its model units must be one of {", ".join(shape.UNITS_MM)}')
    problems.extend(placement.problems(
        obj.placement, obj.model_size_mm if obj.model_file and len(obj.model_size_mm) == 3
        else None))
    if obj.model_file and len(obj.model_size_mm) == 3:
        problem = shape.check_size(obj.model_size_mm)
        if problem:
            problems.append(problem)
    return problems


def to_dict(obj: ScanObject) -> dict:
    data = dict(obj.extra)
    data.update({
        'schema_version': SCHEMA_VERSION,
        'tag': obj.tag,
        'name': obj.name,
        'kind': obj.kind,
        'facts': list(obj.facts),
        'picture': obj.picture,
        'printed_mm': obj.printed_mm,
        'bar_mm': obj.bar_mm,
        # Written out for tag_detector, which reads only this and `tag`.
        'size_mm': round(obj.size_mm, 3),
        # For assisted mode (objects/shape.py): the object's shape, and where
        # on it the tag is.
        'model_file': obj.model_file,
        'model_units': obj.model_units,
        'model_size_mm': list(obj.model_size_mm),
        'model_centre_mm': list(obj.model_centre_mm),
        'tag_face': obj.tag_face,
        'tag_up': obj.tag_up,
        'tag_offset_mm': list(obj.tag_offset_mm),
        # Its sound (D-062), read by the sound node.
        'sound': obj.sound,
        'sound_near': obj.sound_near,
        'created': obj.created,
        'modified': obj.modified,
    })
    return data


KNOWN_KEYS = ('schema_version', 'tag', 'name', 'kind', 'facts', 'picture',
              'printed_mm', 'bar_mm', 'size_mm', 'model_file', 'model_units',
              'model_size_mm', 'model_centre_mm', 'tag_face', 'tag_up',
              'tag_offset_mm', 'sound', 'sound_near', 'created', 'modified')


def from_dict(data) -> ScanObject:
    """Parse an object.json; ObjectError listing every problem."""
    if not isinstance(data, dict):
        raise ObjectError(['object.json must hold a mapping'])
    problems = []

    def text(key):
        value = data.get(key, '')
        if not isinstance(value, str):
            problems.append(f'{key} must be text')
            return ''
        return value

    tag = data.get('tag')
    if not isinstance(tag, int) or isinstance(tag, bool):
        problems.append(f'tag {tag!r} must be a whole number')
        tag = 0
    facts = data.get('facts', [])
    if not isinstance(facts, list) or not all(isinstance(f, str) for f in facts):
        problems.append('facts must be a list of text')
        facts = []
    printed = data.get('printed_mm', DEFAULT_PRINT_MM)
    if not isinstance(printed, (int, float)) or isinstance(printed, bool):
        problems.append('printed_mm must be a number')
        printed = DEFAULT_PRINT_MM
    bar = data.get('bar_mm')
    if bar is not None and (not isinstance(bar, (int, float)) or isinstance(bar, bool)):
        problems.append('bar_mm must be a number or null')
        bar = None
    model_size = data.get('model_size_mm', [])
    if (not isinstance(model_size, list) or len(model_size) not in (0, 3)
            or not all(isinstance(v, (int, float)) for v in model_size)):
        problems.append('model_size_mm must be three numbers, or empty')
        model_size = []
    centre = data.get('model_centre_mm', [])
    if (not isinstance(centre, list) or len(centre) not in (0, 3)
            or not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in centre)):
        problems.append('model_centre_mm must be three numbers, or empty')
        centre = []
    sound_near = data.get('sound_near', True)
    if not isinstance(sound_near, bool):
        problems.append('sound_near must be true or false')
        sound_near = True
    offset = data.get('tag_offset_mm', [0.0, 0.0])
    if (not isinstance(offset, list) or len(offset) != 2
            or not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in offset)):
        problems.append('tag_offset_mm must be two numbers')
        offset = [0.0, 0.0]
    obj = ScanObject(
        tag=tag, name=text('name'), kind=text('kind'),
        facts=tuple(facts), picture=text('picture'),
        printed_mm=float(printed), bar_mm=None if bar is None else float(bar),
        model_file=text('model_file'), model_units=data.get('model_units', 'mm'),
        model_size_mm=tuple(float(v) for v in model_size),
        model_centre_mm=tuple(float(v) for v in centre),
        tag_face=data.get('tag_face', 'top'), tag_up=text('tag_up'),
        tag_offset_mm=tuple(float(v) for v in offset),
        sound=text('sound'), sound_near=sound_near,
        created=text('created'), modified=text('modified'),
        extra={k: v for k, v in data.items() if k not in KNOWN_KEYS})
    if problems:
        raise ObjectError(problems)
    problems = validate(obj)
    if problems:
        raise ObjectError(problems)
    return obj


def card_words(obj, found=''):
    """What LISTEN reads from a card: name, kind, facts, and where it was found."""
    parts = [obj.name]
    if obj.kind:
        parts.append(obj.kind)
    parts.extend(obj.facts)
    if found:
        parts.append(found)
    return '. '.join(p.strip().rstrip('.') for p in parts if p.strip()) + '.'
