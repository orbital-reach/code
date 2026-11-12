"""
What block code's "say ... out loud" may have the station say (D-068).

The station's voice reads a say block's words to the whole room, and a
student can type anything into a block. So:

- **The say block offers the station's own phrases**, from
  `resources/blocks/say_words.toml`, and nothing else is said.
- **A grown-up can let it say typed words too**: "Let block code say typed
  words" in the mission list's Options, behind the PIN. The GUI sends the
  choice LATCHED on TYPING_TOPIC. It is not kept: every start of the
  station is phrases only.
- **Typed words are checked first** (`Words.blocked`), and refused if they
  hold a word on the file's lists.

block_bridge decides, not the extension. The blocks run inside TurboWarp,
where a student can drop any text, a "join" block or a variable, into any
block; the bridge is the only way to the voice.

**The check reads words the way the voice would say them**, since a list of
spellings misses the misspellings that sound the same ("phuck"). Each word
is folded to a sound-alike key (`key`): case, accents and dots between
letters gone, numbers and signs inside a word read as letters ("sh1t",
"a$$"), letters spelled out one at a time joined ("f u c k"), and the
letters that sound alike made one. Then:

- an `inside_words` root is refused anywhere in a word, with any of its
  letters held longer ("fuuck");
- a `whole_words` word is refused as the whole word only, a letter typed
  three times or more standing for one or two ("asssss"), never twice
  ("cook" is not "cock");
- `phrases` are refused as words in a row ("mike hunt");
- a starred-out word is refused if one or two letters in place of a star
  make one of these, a root with typed letters on both sides of the star
  ("f*ck", but not "ro*ket"), or if it is as many stars as letters
  ("f***").

No list catches everything; the phrases are the default for that reason.
"""
from dataclasses import dataclass
import itertools
from pathlib import Path
import re
import string
import tomllib
import unicodedata

TYPING_TOPIC = '/station/code/typing'
DEFAULT_FILE = Path(__file__).resolve().parents[1] / 'resources' / 'blocks' / 'say_words.toml'

SAID_PHRASES_ONLY = ("The station says only the words in the say block's list. "
                     'Pick some from its menu.')
SAID_WONT_SAY = "The station won't say that. Try other words."

# Between words. An apostrophe splits too, so "he'll" is never "hell".
SPLIT = re.compile(r"[\s,;:?\"'`‘’“”()\[\]{}<>/\\=&~]+")
# Taken off a word's ends: "Hello!", "...wow".
EDGES = '.!-_'
# Inside a word: "f.u.c.k", "f-u-c-k", "f_u_c_k".
JOINERS = re.compile(r'[.\-_]')
# Stars-out: any letters.
WILD = '*#%^'
# Read as the letter they look like, in a word with a letter in it.
LEET = str.maketrans({'0': 'o', '1': 'i', '!': 'i', '|': 'i', '3': 'e', '4': 'a',
                      '@': 'a', '5': 's', '$': 's', '7': 't', '+': 't'})
# Starred-out words with more stars than this are refused unfilled.
MAX_STAR_RUNS = 2


def plain(text: str) -> str:
    """Lower case, accents off, and nothing but ASCII."""
    folded = unicodedata.normalize('NFKD', str(text))
    return ''.join(c for c in folded if ord(c) < 128).lower()


def key(word: str) -> str:
    """Fold the letters as they sound: ph is f; ck, c, q are k (c before e, i, y is s); x is ks."""
    w = word.replace('ph', 'f')
    w = re.sub(r'c(?=[eiy])', 's', w)
    w = w.replace('c', 'k').replace('q', 'k').replace('x', 'ks')
    return re.sub('k+', 'k', w)


def held(word: str):
    """Every reading of a word whose runs of three or more letters are one or two."""
    runs = [(m.start(), m.end()) for m in re.finditer(r'(.)\1\1+', word)][:4]
    if not runs:
        return {word}
    readings = set()
    for lengths in itertools.product((1, 2), repeat=len(runs)):
        out, at = [], 0
        for (start, end), n in zip(runs, lengths):
            out.append(word[at:start] + word[start] * n)
            at = end
        readings.add(''.join(out) + word[at:])
    return readings


def tokens(text: str):
    """Split a text into its words, cleaned: letters, and stars where they were."""
    out = []
    for raw in SPLIT.split(plain(text)):
        word = raw.strip(EDGES)
        if not word:
            continue
        if any(c.isalpha() for c in word):
            word = JOINERS.sub('', word.translate(LEET))
            word = ''.join(c for c in word if c.isalpha() or c in WILD)
        if word:
            out.append(word)
    return out


def spelled_out(words):
    """Letters typed one at a time, as the words they spell: "f u c k"."""
    joined, run = [], []
    for word in words + ['']:
        if len(word) == 1 and word.isalpha():
            run.append(word)
            continue
        if len(run) > 1:
            joined.append(''.join(run))
        run = []
    return joined


@dataclass(frozen=True)
class Words:
    """The phrases on offer, and the words the station will not say."""

    phrases: tuple
    inside: re.Pattern
    whole: frozenset
    rows: tuple                 # each a tuple of whole-word keys
    allowed: frozenset

    def is_phrase(self, text: str) -> bool:
        """One of the phrases, whatever its case and stops ("hello" is "Hello!")."""
        return squash(text) in {squash(p) for p in self.phrases}

    def verdict(self, text: str, typing: bool):
        """(may it be said, and if not, the sentence saying why)."""
        if self.is_phrase(text):
            return True, ''
        if not typing:
            return False, SAID_PHRASES_ONLY
        if self.blocked(text):
            return False, SAID_WONT_SAY
        return True, ''

    def blocked(self, text: str) -> bool:
        """Whether typed words hold one the station will not say."""
        words = tokens(text)
        letters = [w for w in words if any(c.isalpha() for c in w)]
        for word in letters + spelled_out(letters):
            if any(c in WILD for c in word):
                if self._starred(word):
                    return True
            elif self._word(word):
                return True
        keys = [held(key(w)) for w in letters]
        for row in self.rows:
            for at in range(len(keys) - len(row) + 1):
                if all(want in keys[at + i] for i, want in enumerate(row)):
                    return True
        return False

    def _word(self, word: str) -> bool:
        if word in self.allowed:
            return False
        sound = key(word)
        if self.inside.search(sound):
            return True
        return not held(sound).isdisjoint(self.whole)

    def _starred(self, word: str) -> bool:
        stars = sum(c in WILD for c in word)
        if stars >= sum(c.isalpha() for c in word):
            return True                       # "f***", "s**t", "a**"
        core = word.strip(WILD)               # "*wow*" is only stressed
        parts = re.split(f'[{re.escape(WILD)}]+', core)
        gaps = len(parts) - 1
        if not gaps:
            return self._word(core)
        if gaps > MAX_STAR_RUNS:
            return True
        # In key's letters, which has no c, q or x.
        letters = [c for c in string.ascii_lowercase if c not in 'cqx']
        fills = letters + ([a + b for a in letters for b in letters] if gaps == 1 else [])
        keyed = [key(p) for p in parts]
        for chosen in itertools.product(fills, repeat=gaps):
            typed = parts[0] + ''.join(f + p for f, p in zip(chosen, parts[1:]))
            if typed in self.allowed:
                continue
            if not held(key(typed)).isdisjoint(self.whole):
                return True                   # "p*ssy", "d*ck"
            # A root through a star must have typed letters on both sides
            # of it: "f*ck" is one, but "ro*ket" is not, though "ro" + "fu"
            # + "ket" holds one.
            sound, holes = keyed[0], []
            for fill, part in zip(chosen, keyed[1:]):
                holes.append((len(sound), len(sound) + len(fill)))
                sound += fill + part
            for at in range(len(sound)):
                found = self.inside.match(sound, at)
                if found and all(start > found.start() and end < found.end()
                                 for start, end in holes
                                 if start < found.end() and end > found.start()):
                    return True
        return False


def squash(text: str) -> str:
    """Only the letters and numbers, lower case: how two phrases are compared."""
    return ''.join(c for c in plain(text) if c.isalnum())


def _inside_pattern(roots) -> re.Pattern:
    # Each letter of each root's key may be held longer: "fuuuk".
    parts = [''.join(re.escape(c) + '+' for c in key(r)) for r in roots]
    return re.compile('|'.join(f'(?:{p})' for p in parts) or r'(?!)')


def load(path=DEFAULT_FILE) -> Words:
    """Read the phrases and the lists from say_words.toml."""
    data = tomllib.loads(Path(path).read_text(encoding='utf-8'))
    blocked = data.get('blocked', {})

    def keyed(word):
        return key(''.join(tokens(word)))
    return Words(
        phrases=tuple(str(p) for p in data.get('phrases', ())),
        inside=_inside_pattern(''.join(tokens(w)) for w in blocked.get('inside_words', ())),
        whole=frozenset(keyed(w) for w in blocked.get('whole_words', ())),
        rows=tuple(tuple(key(w) for w in tokens(row)) for row in blocked.get('phrases', ())),
        allowed=frozenset(''.join(tokens(w)) for w in blocked.get('allowed', ())))
