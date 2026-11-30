"""
Every block Station Lite's BLOCK CODE offers, by section: what each says and takes. D-069.

The user, 2026-11-28: "add all the blocks that existed befor that pertained
to our system, including the background change stuff. the code blocks
should also be well organized, including sections for general blocks like
while and if and sections for arm specific blocks and stuff". So:

    the station's own blocks, in the station's sections and words
    (arm_station's resources/blocks/arm_blocks.js, GROUPS): Arm, Gripper,
    Things, World, Mission;
    and Scratch's general ones, in Scratch's sections and colours:
    Control, Operators, Variables.

Left out, as Lite cannot do them: the flashlight, the magnet and changing
the tool (Lite has none of them, docs/station-lite.md s3), the arm picture
on TurboWarp's stage, "say my own words" (its PIN setting and word filter
are the station's), and the hat "when the mission's tower is built"
("wait until tower built?" does its work in a program that runs top to
bottom).

The pane (block_pane.py) draws these and the engine (block_engine.py) runs
them; each holds the other to this list (lite/tests/test_blocks.py).

A block: (kind, shape, words, fields). Its words name each field in braces.
Shapes: COMMAND, a step; C, a step holding steps (`body`); C_ELSE, two
(`body` and `else`); REPORTER, a value; BOOLEAN, a yes or no. Fields:

    ('number', default)       a number, or a value block dropped in
    ('text', default)         words, or a value block
    ('choice', [(value, label)], default)
    ('thing',)                a thing in the scene, by its name, or a value block
    ('kind',)                 a kind of thing the scene can add
    ('phrase',)               one of the station's phrases
    ('colour', default)       one of the station's colour words
    ('bool',)                 a yes-or-no block; empty is no
    ('var',)                  a variable's name
"""

from arm_station.blocks import runner as br
from arm_station.blocks import scene

COMMAND, C, C_ELSE, REPORTER, BOOLEAN = 'command', 'c', 'c_else', 'reporter', 'boolean'
VALUE_SHAPES = (REPORTER, BOOLEAN)

DIRECTIONS = [(d, d) for d in ('forward', 'back', 'left', 'right', 'up', 'down')]
AXES = [('forward', 'x'), ('left', 'y'), ('up', 'z')]
POINTS = [('down', 'down'), ('level', 'level'), ('free', 'free')]
SPEEDS = [(s, s) for s in br.SPEEDS]
GRIPS = [('open', 'open'), ('close', 'close')]
ON_OFF = [('on', 'on'), ('off', 'off')]
SHOW = [('show', 'show'), ('hide', 'hide')]
BACKGROUNDS = [('plain', 'plain'), ('space', 'space'), ('moon', 'the Moon'), ('mars', 'Mars'),
               ('earth', 'Earth'), ('bay', 'a spaceship bay')]
SKY_GROUND = [('sky', 'sky'), ('ground', 'ground')]
LIGHTS = [(s, s) for s in ('day', 'sunset', 'night', 'dark')]
COLOURS = [(c, c) for c in scene.COLOURS]
THING_COLOURS = [(scene.NORMAL, scene.NORMAL)] + COLOURS

SECTIONS = [
    # (name, colour, darker), in the palette's order.
    ('Arm', '#4c97ff', '#3373cc'),
    ('Gripper', '#ff8c1a', '#db6e00'),
    ('Things', '#0fbd8c', '#0b8e69'),
    ('World', '#9966ff', '#774dcb'),
    ('Mission', '#cf63cf', '#bd42bd'),
    ('Control', '#ffab19', '#cf8b17'),
    ('Operators', '#59c059', '#389438'),
    ('Variables', '#ff661a', '#e64d00'),
]

BLOCKS = {}


def _add(section, kind, shape, words, **fields):
    BLOCKS[kind] = (section, shape, words, fields)


# --- Arm: arm_blocks.js's 'Arm' -------------------------------------------------
_add('Arm', 'move', COMMAND, 'move {direction} {squares} squares',
     direction=('choice', DIRECTIONS, 'up'), squares=('number', 1))
_add('Arm', 'to', COMMAND, 'move to x {x} y {y} z {z}',
     x=('number', 4), y=('number', 0), z=('number', 4))
_add('Arm', 'above', COMMAND, 'move above the {thing}', thing=('thing',))
_add('Arm', 'down_until', COMMAND, 'move down until the arm stops')
_add('Arm', 'point', COMMAND, 'point the gripper {to}', to=('choice', POINTS, 'down'))
_add('Arm', 'home', COMMAND, 'go home')
_add('Arm', 'speed', COMMAND, 'set arm speed to {to}', to=('choice', SPEEDS, 'normal'))
_add('Arm', 'invisible_walls', COMMAND, 'turn the invisible walls {on}',
     on=('choice', ON_OFF, 'off'))
_add('Arm', 'tool_at', REPORTER, 'tool {axis}', axis=('choice', AXES, 'up'))
_add('Arm', 'is_ready', BOOLEAN, 'arm ready?')
_add('Arm', 'said', REPORTER, 'arm message')

# --- Gripper: arm_blocks.js's 'Tool', the gripper's part ------------------------
_add('Gripper', 'gripper', COMMAND, '{to} the gripper', to=('choice', GRIPS, 'open'))
_add('Gripper', 'is_holding', BOOLEAN, 'holding something?')
_add('Gripper', 'holding', REPORTER, 'what the gripper holds')

# --- Things: arm_blocks.js's 'Things' -------------------------------------------
# Its kind of thing is the field `what`: a block's own `kind` names the block.
_add('Things', 'add_thing', COMMAND, 'add a {colour} {what} at x {x} y {y} height {z}',
     colour=('colour', scene.NORMAL), what=('kind',), x=('number', 4), y=('number', 1),
     z=('number', 0))
_add('Things', 'move_thing', COMMAND, 'move the {thing} to x {x} y {y}',
     thing=('thing',), x=('number', 4), y=('number', 0))
_add('Things', 'colour_thing', COMMAND, 'make the {thing} colour {colour}',
     thing=('thing',), colour=('colour', 'purple'))
_add('Things', 'remove_thing', COMMAND, 'remove the {thing}', thing=('thing',))
_add('Things', 'last_added', REPORTER, 'the last thing added')
_add('Things', 'thing_at', REPORTER, '{thing} {axis}', thing=('thing',),
     axis=('choice', AXES, 'forward'))

# --- World: arm_blocks.js's 'World', less the flashlight ------------------------
_add('World', 'background', COMMAND, 'set the background to {to}',
     to=('choice', BACKGROUNDS, 'space'))
_add('World', 'sky_colour', COMMAND, 'set the {which} colour to {colour}',
     which=('choice', SKY_GROUND, 'sky'), colour=('colour', 'blue'))
_add('World', 'light', COMMAND, 'set the light to {to}', to=('choice', LIGHTS, 'night'))
_add('World', 'light_colour', COMMAND, 'set the light colour to {colour}',
     colour=('colour', 'orange'))
_add('World', 'walls', COMMAND, '{show} the walls', show=('choice', SHOW, 'hide'))
_add('World', 'grid', COMMAND, '{show} the floor grid', show=('choice', SHOW, 'show'))
_add('World', 'restart_scene', COMMAND, 'start the scene over')

# --- Mission: arm_blocks.js's 'Mission', less the hat and the typed words --------
_add('Mission', 'reset_scene', COMMAND, 'put the blocks back')
_add('Mission', 'goal_met', BOOLEAN, 'tower built?')
_add('Mission', 'tower_height', REPORTER, 'blocks in the tower')
_add('Mission', 'say', COMMAND, 'say {text} out loud', text=('phrase',))

# --- Control: Scratch's, and while ----------------------------------------------
_add('Control', 'wait', COMMAND, 'wait {seconds} seconds', seconds=('number', 1))
_add('Control', 'wait_until', COMMAND, 'wait until {cond}', cond=('bool',))
_add('Control', 'repeat', C, 'repeat {times} times', times=('number', 2))
_add('Control', 'repeat_until', C, 'repeat until {cond}', cond=('bool',))
_add('Control', 'while', C, 'while {cond}', cond=('bool',))
_add('Control', 'forever', C, 'forever')
_add('Control', 'if', C, 'if {cond} then', cond=('bool',))
_add('Control', 'if_else', C_ELSE, 'if {cond} then', cond=('bool',))
_add('Control', 'stop', COMMAND, 'stop the program')

# --- Operators: Scratch's ----------------------------------------------------------
for _kind, _sign in (('plus', '+'), ('minus', '-'), ('times', '×'), ('divide', '÷')):
    _add('Operators', _kind, REPORTER, '{a} ' + _sign + ' {b}', a=('number', 0), b=('number', 0))
_add('Operators', 'random', REPORTER, 'pick random {a} to {b}', a=('number', 1), b=('number', 10))
_add('Operators', 'round', REPORTER, 'round {a}', a=('number', 0))
for _kind, _sign in (('more', '>'), ('less', '<'), ('equal', '=')):
    _add('Operators', _kind, BOOLEAN, '{a} ' + _sign + ' {b}', a=('text', ''), b=('text', '50'))
_add('Operators', 'and', BOOLEAN, '{a} and {b}', a=('bool',), b=('bool',))
_add('Operators', 'or', BOOLEAN, '{a} or {b}', a=('bool',), b=('bool',))
_add('Operators', 'not', BOOLEAN, 'not {a}', a=('bool',))

# --- Variables: Scratch's ------------------------------------------------------------
_add('Variables', 'set_var', COMMAND, 'set {var} to {value}', var=('var',), value=('text', '0'))
_add('Variables', 'change_var', COMMAND, 'change {var} by {value}', var=('var',),
     value=('number', 1))
_add('Variables', 'var', REPORTER, '{var}', var=('var',))

DEFAULT_VARIABLE = 'my variable'


def section_of(kind):
    return BLOCKS[kind][0]


def colours_of(kind):
    """(colour, darker) of a block's section."""
    name = section_of(kind)
    return next((c, d) for s, c, d in SECTIONS if s == name)


def default_value(spec):
    kind = spec[0]
    if kind == 'number':
        return spec[1]
    if kind == 'text':
        return spec[1]
    if kind == 'choice':
        return spec[2]
    if kind == 'colour':
        return spec[1]
    if kind == 'var':
        return DEFAULT_VARIABLE
    if kind == 'bool':
        return None
    return ''


def new_block(kind) -> dict:
    """A block of `kind`, its fields at their first values, its insides empty."""
    _section, shape, _words, fields = BLOCKS[kind]
    out = {'kind': kind}
    for name, spec in fields.items():
        out[name] = default_value(spec)
    if shape in (C, C_ELSE):
        out['body'] = []
    if shape == C_ELSE:
        out['else'] = []
    return out


def sound(block, values=False) -> bool:
    """Whether a block read back from a file can be shown; mends what it can in place.

    `values`: a value block (in a slot) rather than a step.
    """
    if not isinstance(block, dict) or block.get('kind') not in BLOCKS:
        return False
    _section, shape, _words, fields = BLOCKS[block['kind']]
    if (shape in VALUE_SHAPES) != values:
        return False
    for name, spec in fields.items():
        value = block.get(name, default_value(spec))
        if isinstance(value, dict):
            fits = sound(value, values=True) and (
                spec[0] != 'bool' or BLOCKS[value['kind']][1] == BOOLEAN)
            if not fits:
                value = default_value(spec)
        elif spec[0] == 'bool':
            value = None
        block[name] = value
    for inside in ('body', 'else'):
        if shape in (C, C_ELSE) and (inside == 'body' or shape == C_ELSE):
            steps = block.get(inside)
            block[inside] = [b for b in steps if sound(b)] if isinstance(steps, list) else []
    return True
