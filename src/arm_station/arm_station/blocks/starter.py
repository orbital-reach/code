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
        'The arm moves on the station\'s screen, and on the stage here.\n\n'
        'More blocks are in Robot arm, at the bottom of the list on the left. '
        'The red stop sign stops the arm.')

# The program: (opcode, its arguments). 'move' takes a direction and cm,
# 'gripper' open or close. Every move fits inside the walls from HOME:
# 'forward 5' after 'up 5' did not, stopped at 4.7 cm (2026-10-28).
PROGRAM = (
    ('home', None),
    ('move', ('up', 5)),
    ('move', ('left', 5)),
    ('gripper', 'close'),
    ('gripper', 'open'),
    ('home', None),
)


def _asset(name, svg, centre):
    data = svg.encode()
    md5 = hashlib.md5(data).hexdigest()
    return ({'name': name, 'dataFormat': 'svg', 'assetId': md5,
             'md5ext': md5 + '.svg', 'rotationCenterX': centre[0],
             'rotationCenterY': centre[1]}, data)


def _blocks():
    """The green-flag script, in project.json's block format."""
    blocks = {}
    ids = ['flag'] + [f'step{i}' for i in range(len(PROGRAM))]
    blocks['flag'] = {'opcode': 'event_whenflagclicked', 'next': ids[1],
                      'parent': None, 'inputs': {}, 'fields': {},
                      'shadow': False, 'topLevel': True, 'x': 40, 'y': 40}
    for i, (opcode, args) in enumerate(PROGRAM):
        me = ids[i + 1]
        block = {'opcode': f'{EXTENSION_ID}_{opcode}',
                 'next': ids[i + 2] if i + 2 < len(ids) else None,
                 'parent': ids[i], 'inputs': {}, 'fields': {},
                 'shadow': False, 'topLevel': False}
        if opcode == 'move':
            direction, cm = args
            menu = f'{me}_direction'
            # A menu that takes reporters is a shadow block of its own.
            blocks[menu] = {'opcode': f'{EXTENSION_ID}_menu_directions',
                            'next': None, 'parent': me, 'inputs': {},
                            'fields': {'directions': [direction, None]},
                            'shadow': True, 'topLevel': False}
            block['inputs'] = {'DIRECTION': [1, menu], 'CM': [1, [4, str(cm)]]}
        elif opcode == 'gripper':
            # One that does not is a field on the block.
            block['fields'] = {'TO': [args, None]}
        blocks[me] = block
    return blocks


def build():
    """(project.json as a dict, {file name: bytes} of its pictures)."""
    backdrop, backdrop_data = _asset('space', BACKDROP_SVG, (240, 180))
    helper, helper_data = _asset('helper', HELPER_SVG, (32, 32))
    stage = {
        'isStage': True, 'name': 'Stage', 'variables': {}, 'lists': {},
        'broadcasts': {}, 'blocks': {}, 'comments': {}, 'currentCostume': 0,
        'costumes': [backdrop], 'sounds': [], 'volume': 100, 'layerOrder': 0,
        'tempo': 60, 'videoTransparency': 50, 'videoState': 'off',
        'textToSpeechLanguage': None,
    }
    sprite = {
        'isStage': False, 'name': 'Helper', 'variables': {}, 'lists': {},
        'broadcasts': {}, 'blocks': _blocks(),
        'comments': {'note': {'blockId': None, 'x': 330, 'y': 40,
                              'width': 280, 'height': 260,
                              'minimized': False, 'text': NOTE}},
        'currentCostume': 0, 'costumes': [helper], 'sounds': [], 'volume': 100,
        'layerOrder': 1, 'visible': True, 'x': -200, 'y': -140, 'size': 70,
        'direction': 90, 'draggable': False, 'rotationStyle': 'all around',
    }
    project = {
        'targets': [stage, sprite], 'monitors': [],
        'extensions': [EXTENSION_ID],
        'extensionURLs': {EXTENSION_ID: BLOCKS_URL},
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
