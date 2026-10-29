"""The starter project TurboWarp opens with for BLOCK CODE (D-050).

A Scratch 3 project (.sb3: a zip of project.json and its pictures) whose
extension list names the arm's blocks at http://localhost:8000/arm_blocks.js,
which block_bridge serves. TurboWarp loads that address without asking
(docs/block-coding.md s9.6), so the project opens with the Robot arm blocks
in the list, a helper sprite to say what went wrong, and one short program
to run.

Made at each start of TurboWarp, from this code, into the cache - never
under install/ - and written over each time, so every class starts from the
same project. Work worth keeping is saved under another name (File, Save
as), and a project saved that way loads the blocks the same way.
"""

import hashlib
import io
import json
import os
from pathlib import Path
import zipfile

EXTENSION_ID = 'armblocks'
BLOCKS_URL = 'http://localhost:8000/arm_blocks.js'
# The block list's groups, each an extension of its own from the one file
# (arm_blocks.js's GROUPS; test_blocks.py holds the two together): a block's
# opcode starts with its group's id.
GROUPS = {
    EXTENSION_ID: ('move', 'moveTo', 'moveAbove', 'moveDown', 'point', 'home', 'speed',
                   'tool', 'isReady', 'said', 'showPicture'),
    'armgripper': ('gripper', 'isHolding', 'holding'),
    'armthings': ('addThing', 'moveThing', 'colourThing', 'removeThing', 'lastAdded',
                  'thingAt'),
    'armworld': ('background', 'skyColour', 'light', 'lightColour', 'flashlight',
                 'walls', 'invisibleWalls', 'grid', 'restartScene'),
    'armmission': ('whenGoal', 'goalMet', 'towerHeight', 'resetScene', 'say'),
}
GROUP_OF = {opcode: group for group, opcodes in GROUPS.items() for opcode in opcodes}


def group_url(group) -> str:
    """A group's own address for the one file: TurboWarp runs the file once
    per address, and a run registers only the groups its address names
    (arm_blocks.js, "Which groups"). The bridge ignores the query."""
    return f'{BLOCKS_URL}?group={group}'
NAME = 'Robot arm.sb3'

BACKDROP_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="480" height="360" '
    'viewBox="0 0 480 360"><rect width="480" height="360" fill="#0b1020"/></svg>')
# A small robot face, in the blocks' blue: the sprite that says what went wrong.
HELPER_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64" '
    'viewBox="0 0 64 64">'
    '<line x1="32" y1="4" x2="32" y2="14" stroke="#3d7fd6" stroke-width="3"/>'
    '<circle cx="32" cy="4" r="4" fill="#ffab19"/>'
    '<rect x="8" y="14" width="48" height="40" rx="10" fill="#3d7fd6" '
    'stroke="#1e4f99" stroke-width="3"/>'
    '<circle cx="23" cy="32" r="6" fill="#ffffff"/>'
    '<circle cx="41" cy="32" r="6" fill="#ffffff"/>'
    '<circle cx="24" cy="33" r="3" fill="#1e2a40"/>'
    '<circle cx="42" cy="33" r="3" fill="#1e2a40"/>'
    '<rect x="22" y="44" width="20" height="4" rx="2" fill="#ffffff"/>'
    '</svg>')

NOTE = ('Click the green flag to run this program.\n\n'
        'The arm moves on the station\'s screen, and on the stage here. '
        'Moves and places count the squares of the floor grid.\n\n'
        'More blocks are in Arm, Gripper, Things, World and Mission, at the '
        'bottom of the list on the left. The red stop sign stops the arm.')

TOWER_NOTE = ('Block Tower Training: open that mission, and show the '
              'SIMULATION views in the camera window. Then click the robot '
              'to run this program. It builds the tower in the simulation.\n\n'
              'Click "put the blocks back" to start again.')

# The programs: (the extension's opcode, its arguments). 'move' takes a
# direction and grid squares, 'gripper' and 'point' a menu word, 'moveAbove'
# a thing's name, 'say' words.
# Every move of the first fits inside the walls from HOME: 'forward 5'
# after 'up 5' did not, stopped at 4.7 cm (2026-10-28); and on 2026-10-29,
# from the HOME then saved, only "down 1 square" of the six went its whole
# way (up stopped after 0.7, left after 0).
PROGRAM = (
    ('home', None),
    ('move', ('down', 1)),
    ('gripper', 'close'),
    ('gripper', 'open'),
    ('home', None),
)

# Block Tower Training's scene (arm_gazebo/config/sim_scenes/block_stacking.yaml):
# each block onto the gold pad, red first.
TOWER = (
    ('point', 'down'),
    ('gripper', 'open'),
) + tuple(step for colour in ('red', 'green', 'blue') for step in (
    ('moveAbove', f'{colour}_block'),
    ('moveDown', None),
    ('gripper', 'close'),
    ('moveAbove', 'pad'),
    ('gripper', 'open'),
)) + (
    ('home', None),
    ('say', 'The tower is built!'),
)

WORLD_NOTE = ('Press the space key, with the SIMULATION views on, for a night '
              'in space: the light goes down, the flashlight comes on, and a '
              'yellow block appears to find, 4 squares forward and 2 left.\n\n'
              '"start the scene over" puts the mission back as it was.')

# The simulation's world (D-050): night in space, and something to find.
WORLD = (
    ('background', 'space'),
    ('light', 'night'),
    ('flashlight', 'on'),
    ('addThing', ('yellow', 'block', 4, 2, 0)),
    ('say', 'Find the yellow block with the flashlight!'),
)

# (hat, where in the code area, program, the note beside it and where).
SCRIPTS = (
    ('event_whenflagclicked', (40, 40), PROGRAM, (NOTE, (330, 40, 280, 260))),
    ('event_whenthisspriteclicked', (40, 520), TOWER,
     (TOWER_NOTE, (330, 520, 280, 220))),
    # Its own column: the tower program below the first runs past y 1300.
    ('event_whenkeypressed', (680, 40), WORLD, (WORLD_NOTE, (1000, 40, 280, 200))),
)
# A hat's own fields.
HAT_FIELDS = {'event_whenkeypressed': {'KEY_OPTION': ['space', None]}}


def _asset(name, svg, centre):
    data = svg.encode()
    md5 = hashlib.md5(data).hexdigest()
    return ({'name': name, 'dataFormat': 'svg', 'assetId': md5,
             'md5ext': md5 + '.svg', 'rotationCenterX': centre[0],
             'rotationCenterY': centre[1]}, data)


def _step(blocks, me, opcode, args):
    """One block of a program, and any shadow block its menu needs."""
    group = GROUP_OF[opcode]
    block = {'opcode': f'{group}_{opcode}', 'inputs': {}, 'fields': {},
             'shadow': False, 'topLevel': False}

    def menu(name, value, field, input_name):
        # A menu that takes reporters is a shadow block of its own.
        shadow = f'{me}_{input_name.lower()}'
        blocks[shadow] = {'opcode': f'{group}_menu_{name}', 'next': None,
                          'parent': me, 'inputs': {}, 'fields': {field: [value, None]},
                          'shadow': True, 'topLevel': False}
        block['inputs'][input_name] = [1, shadow]

    if opcode == 'move':
        direction, n = args
        menu('directions', direction, 'directions', 'DIRECTION')
        block['inputs']['N'] = [1, [4, str(n)]]
    elif opcode == 'moveAbove':
        menu('things', args, 'things', 'THING')
    elif opcode in ('gripper', 'point', 'background', 'light'):
        # One that does not take reporters is a field on the block.
        block['fields'] = {'TO': [args, None]}
    elif opcode == 'flashlight':
        block['fields'] = {'ON': [args, None]}
    elif opcode == 'addThing':
        colour, kind, x, y, z = args
        menu('colours', colour, 'colours', 'COLOUR')
        menu('kinds', kind, 'kinds', 'KIND')
        block['inputs']['F'] = [1, [4, str(x)]]
        block['inputs']['L'] = [1, [4, str(y)]]
        block['inputs']['Z'] = [1, [4, str(z)]]
    elif opcode == 'say':
        block['inputs']['TEXT'] = [1, [10, args]]
    return block


def _blocks():
    """The programs and their notes, in project.json's format."""
    blocks, comments = {}, {}
    for n, (hat, (x, y), program, (note, (nx, ny, width, height))) in enumerate(SCRIPTS):
        ids = [f's{n}hat'] + [f's{n}step{i}' for i in range(len(program))]
        blocks[ids[0]] = {'opcode': hat, 'next': ids[1], 'parent': None,
                          'inputs': {}, 'fields': dict(HAT_FIELDS.get(hat, {})),
                          'shadow': False,
                          'topLevel': True, 'x': x, 'y': y}
        for i, (opcode, args) in enumerate(program):
            me = ids[i + 1]
            block = _step(blocks, me, opcode, args)
            block['next'] = ids[i + 2] if i + 2 < len(ids) else None
            block['parent'] = ids[i]
            blocks[me] = block
        comments[f'note{n}'] = {'blockId': None, 'x': nx, 'y': ny, 'width': width,
                                'height': height, 'minimized': False, 'text': note}
    # TurboWarp lists the groups in the order the project's blocks first use
    # them: so the blocks go in GROUPS' order (they are linked by id, so the
    # order is nothing else), and the list reads Arm, Gripper, Things, World,
    # Mission as arm_blocks.js has it.
    rank = {group: i for i, group in enumerate(GROUPS)}

    def group_rank(item):
        group = item[1]['opcode'].split('_', 1)[0]
        return rank.get(group, len(rank))
    return dict(sorted(blocks.items(), key=group_rank)), comments


def build():
    """(project.json as a dict, {file name: bytes} of its pictures)."""
    backdrop, backdrop_data = _asset('space', BACKDROP_SVG, (240, 180))
    helper, helper_data = _asset('helper', HELPER_SVG, (32, 32))
    blocks, comments = _blocks()
    stage = {
        'isStage': True, 'name': 'Stage', 'variables': {}, 'lists': {},
        'broadcasts': {}, 'blocks': {}, 'comments': {}, 'currentCostume': 0,
        'costumes': [backdrop], 'sounds': [], 'volume': 100, 'layerOrder': 0,
        'tempo': 60, 'videoTransparency': 50, 'videoState': 'off',
        'textToSpeechLanguage': None,
    }
    sprite = {
        'isStage': False, 'name': 'Helper', 'variables': {}, 'lists': {},
        'broadcasts': {}, 'blocks': blocks, 'comments': comments,
        'currentCostume': 0, 'costumes': [helper], 'sounds': [], 'volume': 100,
        'layerOrder': 1, 'visible': True, 'x': -200, 'y': -140, 'size': 70,
        'direction': 90, 'draggable': False, 'rotationStyle': 'all around',
    }
    project = {
        'targets': [stage, sprite], 'monitors': [],
        'extensions': list(GROUPS),
        'extensionURLs': {group: group_url(group) for group in GROUPS},
        'meta': {'semver': '3.0.0', 'vm': '0.2.0', 'agent': 'arm_station'},
    }
    return project, {backdrop['md5ext']: backdrop_data,
                     helper['md5ext']: helper_data}


def sb3_bytes() -> bytes:
    project, assets = build()
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as sb3:
        sb3.writestr('project.json', json.dumps(project))
        for name, data in assets.items():
            sb3.writestr(name, data)
    return out.getvalue()


def cache_dir() -> Path:
    base = os.environ.get('XDG_CACHE_HOME') or str(Path.home() / '.cache')
    return Path(base) / 'arm_station' / 'blocks'


def write_starter(folder=None) -> Path:
    """Write the starter project, over any old one. Its path."""
    folder = Path(folder) if folder is not None else cache_dir()
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / NAME
    target.write_bytes(sb3_bytes())
    return target
