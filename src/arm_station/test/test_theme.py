"""The stylesheet is assembled from tokens, so a typo in one is silent.

Qt does not report stylesheet errors - it drops the rule and carries on looking
almost right. These assertions are the only thing standing between a mistyped
token and a panel that quietly loses its colour.
"""

from arm_station.ui.theme import PALETTE, load_stylesheet


def test_every_token_is_substituted():
    qss = load_stylesheet()
    assert '$' not in qss, 'an unsubstituted token survived into the stylesheet'


def test_palette_values_are_hex_colours():
    for name, value in PALETTE.items():
        assert value.startswith('#'), f'{name} is not a hex colour: {value}'
        assert len(value) in (4, 7), f'{name} is not a valid hex colour: {value}'


def test_stylesheet_actually_uses_the_palette():
    qss = load_stylesheet()
    assert PALETTE['accent'] in qss
    assert PALETTE['bg'] in qss
