"""The palette, and the one place the stylesheet is assembled.

Colours live here and in space.qss only. Widget code styles by objectName and
never names a colour, so retheming does not mean touching widgets.
"""

from pathlib import Path
from string import Template

_QSS_PATH = Path(__file__).resolve().parent.parent / 'resources' / 'theme' / 'space.qss'

PALETTE = {
    'bg_deep': '#05070f',
    'bg': '#0a0f1c',
    'panel': '#0e1626',
    'panel_light': '#152238',
    'border': '#1e2d45',
    'text': '#e2e8f0',
    'muted': '#8296b0',
    'accent': '#38bdf8',
    'accent_dim': '#0e7490',
    'ok': '#4ade80',
    'warn': '#fbbf24',
    'danger': '#f87171',
    # STOP's face while the arm is not halted: red enough to find, dark
    # enough that the lit (halted) face, full danger, is unmistakable.
    'danger_dim': '#3b1d26',
    # BLOCK CODE's violet (D-050): a colour of its own, as the quiet grey of
    # the grown-up buttons read as greyed out (the operator, 2026-10-29).
    'code': '#a78bfa',
    'code_dim': '#2c2350',
}


def load_stylesheet() -> str:
    qss = _QSS_PATH.read_text(encoding='utf-8')
    return Template(qss).substitute(PALETTE)
