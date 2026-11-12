"""Block code's say block: the station's phrases, or typed words through a filter (D-068)."""
import asyncio
import json
from pathlib import Path
import re
import types

import pytest
import yaml

from arm_station.blocks import starter, words

PACKAGE = Path(words.__file__).resolve().parents[1]


@pytest.fixture(scope='module')
def lists():
    return words.load()


# --- the phrases ------------------------------------------------------------------

def test_the_phrases_are_said_and_nothing_else_by_default(lists):
    for phrase in lists.phrases:
        assert lists.verdict(phrase, typing=False) == (True, '')
    assert lists.verdict('I like rockets', typing=False) == (False, words.SAID_PHRASES_ONLY)


def test_a_phrase_is_a_phrase_whatever_its_case_and_stops(lists):
    """A variable or a join block may hold "hello" for "Hello!"."""
    assert lists.is_phrase('hello') and lists.is_phrase('  HELLO ! ')
    assert lists.is_phrase('three two one liftoff')
    assert not lists.is_phrase('hello there')


def test_the_starter_projects_words_are_phrases(lists):
    said = [args for script in starter.SCRIPTS for op, args in script[2] if op == 'say']
    assert said, 'the starter project says something'
    for text in said:
        assert text in lists.phrases, text


def test_the_phrases_pass_the_filter_too(lists):
    """So a phrase is never one the lists would refuse if it were typed."""
    for phrase in lists.phrases:
        assert not lists.blocked(phrase), phrase


# --- typed words, once a grown-up allows them --------------------------------------

@pytest.mark.parametrize('text', [
    'fuck', 'FUCK!', 'what the fuck', 'motherfucker', 'bullshit',
    # spelled out, dotted, held longer, sound-alike
    'f u c k', 'f.u.c.k', 'f-u-c-k', 's h i t', 'phuck', 'fuuuuck', 'fuuck', 'fuq', 'fukk',
    'asssss', 'secks',
    # numbers and signs for letters
    'sh1t', 'sh!t', '$hit', 'a$$', '@ss', 'b!tch', 'n1gger', 'h3ll',
    # starred out
    'f*ck', 'f**k', 'f***', 's**t', 'a**', 'shut the f*** up', 'p*ssy', 'd*ck',
    'you are a f*cking robot', 'motherf*cker', 'c*nt', 'n*gger', 'fuck*ing', 'p*p',
    # other alphabets and accents
    'fцck', 'fück',
    # whole words, in a sentence
    'you are an ass', 'what the hell', 'poop', 'wtf', 'dumb ass', 'Seymour Butts',
    # words in a row, rude only when said
    'Mike Hunt', 'Ben Dover', 'f you', 'kill yourself',
])
def test_typed_rude_words_are_refused(lists, text):
    assert lists.blocked(text), text
    assert lists.verdict(text, typing=True) == (False, words.SAID_WONT_SAY)


@pytest.mark.parametrize('text', [
    # an everyday word around a whole-word one
    'as', 'class', 'pass the glass', 'bass', 'assist', 'hello', 'shell', "he'll", 'cockpit',
    'peacock', 'Hancock', 'cocktail', 'cocoon', 'raccoon', 'therapist', 'grape', 'swanky',
    'selfcare', 'self-care', 'Sussex', 'Dickens', 'butter', 'but', 'pop', 'peas', 'title',
    # a letter typed twice is not held: "cook" is not "cock"
    'cook', 'book',
    # single letters that spell nothing rude
    'R2D2', 'U S A', "Let's go!", "it's a rock",
    # stars for stress, and a star with no rude root through it: "ro" +
    # "fu" + "ket" holds one, but not with typed letters each side
    '*wow*', '3, 2, 1, liftoff!', 'ro*ket', 'r*cket', 'sp*ce', 'gr*pper', 'du*k',
    # the allowed list
    'Niger', 'Nigeria', 'Scunthorpe', 'shiitake', 'fuchsia', 'Fukushima',
    # space words
    'Uranus', 'Saturn', 'Kung fu',
])
def test_everyday_words_are_said(lists, text):
    assert not lists.blocked(text), text
    assert lists.verdict(text, typing=True) == (True, '')


def test_the_stations_own_words_pass(lists):
    """
    Pass every sentence the station already says or shows children.

    The missions, the MISSION LOG and the starter project's notes. 543 sentences
    when written (2026-11-11), none refused; the US English dictionary's
    74,744 words, 145 refused, the everyday-looking ones among them
    FCC, Cox, Dix, Dick, Hell, secs and niggardly.
    """
    texts = []

    def walk(item):
        if isinstance(item, str):
            texts.append(item)
        elif isinstance(item, dict):
            for value in item.values():
                walk(value)
        elif isinstance(item, list):
            for value in item:
                walk(value)
    for mission in sorted((PACKAGE / 'missions_seed').glob('*/mission.json')):
        walk(json.loads(mission.read_text(encoding='utf-8')))
    walk(yaml.safe_load((PACKAGE / 'resources' / 'student_logs.yaml').read_text(encoding='utf-8')))
    texts += [starter.NOTE, starter.TOWER_NOTE, starter.WORLD_NOTE]
    sentences = [s for t in texts for s in re.split(r'(?<=[.!?])\s+', t) if s.strip()]
    assert len(sentences) > 400, len(sentences)
    assert [s for s in sentences if lists.blocked(s)] == []


def test_every_entry_on_the_lists_is_refused_as_typed(lists):
    """
    Refuse the file's own words, each typed plainly.

    A key that misreads one would let it through.
    """
    import tomllib
    data = tomllib.loads(words.DEFAULT_FILE.read_text(encoding='utf-8'))['blocked']
    for entry in data['inside_words'] + data['whole_words'] + data['phrases']:
        assert lists.blocked(entry), entry
        assert lists.blocked(entry.upper() + '!'), entry
    for entry in data['allowed']:
        assert not lists.blocked(entry), entry
    # Whole words are one word each; words in a row are under phrases.
    assert not [w for w in data['whole_words'] + data['inside_words'] if ' ' in w]


def test_the_keys_fold_sounds_together():
    assert words.key('phuck') == words.key('fuck') == words.key('fuq') == 'fuk'
    assert words.key('secks') == words.key('sex') == 'seks'
    assert words.key('cyber') == 'syber'
    assert words.held('fuuuck') == {'fuck', 'fuuck'}
    assert words.held('cook') == {'cook'}
    assert words.tokens("He'll say F.U.C.K, a$$!") == ['he', 'll', 'say', 'fuck', 'ass']
    assert words.spelled_out(['f', 'u', 'c', 'k', 'off', 'a', 'b']) == ['fuck', 'ab']


def test_a_long_starred_text_is_quick(lists):
    import time
    started = time.perf_counter()
    lists.blocked(' '.join(['ro*ket'] * 40))
    assert time.perf_counter() - started < 2.0


# --- block_bridge, the gate -----------------------------------------------------

def _say_bridge(typing):
    """Make a BlockBridge with no ROS: the voice idle, and what it was asked to say."""
    from arm_station.blocks import node
    bridge = node.BlockBridge.__new__(node.BlockBridge)
    bridge.state = node.ArmState('gripper_joint')
    bridge.state.sound = 'IDLE'
    bridge.state.typing = typing
    bridge.words = words.load()
    bridge.said = []
    bridge.say_pub = types.SimpleNamespace(publish=lambda m: bridge.said.append(m.data))
    bridge.log = types.SimpleNamespace(info=lambda *a, **k: None)
    return bridge, node


def test_the_bridge_says_a_phrase(monkeypatch):
    bridge, node = _say_bridge(typing=False)
    monkeypatch.setattr(node, 'SAY_START_S', 0.1)
    assert asyncio.run(bridge._say('The tower is built!')) == (True, node.SAID_SAID)
    assert bridge.said == ['The tower is built!']


def test_the_bridge_refuses_typed_words_unless_a_grown_up_allowed_them(monkeypatch):
    bridge, node = _say_bridge(typing=False)
    assert asyncio.run(bridge._say('I like rockets')) == (False, words.SAID_PHRASES_ONLY)
    assert bridge.said == []
    monkeypatch.setattr(node, 'SAY_START_S', 0.1)
    bridge.state.typing = True
    assert asyncio.run(bridge._say('I like rockets')) == (True, node.SAID_SAID)
    assert bridge.said == ['I like rockets']


def test_the_bridge_refuses_rude_typed_words_and_never_says_them():
    bridge, node = _say_bridge(typing=True)
    assert asyncio.run(bridge._say('you are a f*cking robot')) == (False, words.SAID_WONT_SAY)
    assert bridge.said == []
    # The refusal says nothing of what was typed.
    assert 'f*ck' not in words.SAID_WONT_SAY


def test_the_bridge_hears_the_grown_ups_choice_latched():
    from arm_station.blocks import node
    text = Path(node.__file__).read_text(encoding='utf-8')
    assert re.search(r'create_subscription\(Bool, words\.TYPING_TOPIC,\s*'
                     r"self\.state\.setter\('typing', bool\), LATCHED\)", text)
    assert node.ArmState('g').typing is False


# --- the extension ---------------------------------------------------------------

def test_the_extension_offers_the_phrases_and_hides_typing_until_allowed():
    from arm_station.blocks import launcher
    text = launcher.EXTENSION.read_text()
    say = text[text.index("opcode: 'say',"):text.index("opcode: 'sayTyped',")]
    assert "menu: 'phrases'" in say
    typed = text[text.index("opcode: 'sayTyped',"):]
    typed = typed[:typed.index('},\n          },')]
    assert 'hideFromPalette: !typing' in typed
    assert ('phrases: {\n            acceptReporters: true,\n'
            "            items: 'phraseMenu',") in text
    # The status fills both, and a change of typing redraws the block list.
    assert 'phrases = reply.status.phrases.map(String)' in text
    assert re.search(r'typing = !!reply\.status\.typing;\s*refreshMission\(\);', text)
    assert "manager.refreshBlocks('armmission')" in text


# --- the GUI's switch ------------------------------------------------------------

def test_options_lets_block_code_say_typed_words_behind_the_pin(qapp, monkeypatch):
    from arm_station.ui import mission_view as mv
    asked, sent = [], []
    monkeypatch.setattr(mv.pin_dialog, 'require',
                        lambda parent, what: asked.append(what) or True)
    view = mv.MissionView()
    view.code_typing_changed.connect(sent.append)
    assert view.code_typing_action in view.options_menu.actions()
    assert view.code_typing_action.isCheckable() and not view.code_typing_action.isChecked()
    view.code_typing_action.trigger()
    assert asked == ['let block code say typed words'] and sent == [True]
    assert view.code_typing_action.isChecked()
    # Back to phrases only needs no PIN: it only makes the station safer.
    view.code_typing_action.trigger()
    assert asked == ['let block code say typed words'] and sent == [True, False]
    assert not view.code_typing_action.isChecked()


def test_a_wrong_pin_leaves_block_code_on_phrases(qapp, monkeypatch):
    from arm_station.ui import mission_view as mv
    sent = []
    monkeypatch.setattr(mv.pin_dialog, 'require', lambda parent, what: False)
    view = mv.MissionView()
    view.code_typing_changed.connect(sent.append)
    view.code_typing_action.trigger()
    assert sent == [] and not view.code_typing_action.isChecked()


def test_every_station_start_is_phrases_only():
    """
    Start every station on phrases only.

    Not kept in ~/.config: the GUI sends false as it starts, over anything
    latched from before.
    """
    from arm_station import station_app
    text = Path(station_app.__file__).read_text(encoding='utf-8')
    assert 'bridge.publish_code_typing(False)' in text
    assert 'select_view.code_typing_changed.connect(bridge.publish_code_typing)' in text
