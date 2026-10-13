"""Lunar Lander's high-score board and its Space Cadets (D-034).

Against a board in tmp_path; none of these reads the real data folder.
"""

import itertools
import json

import pytest

from arm_station.lander import scores as sc


@pytest.fixture
def board(tmp_path):
    ticks = itertools.count()
    return sc.Board(root=tmp_path, clock=lambda: f'2026-10-13T{next(ticks):08d}')


def test_it_lives_in_the_station_data_folder_never_install(tmp_path, monkeypatch):
    monkeypatch.setenv('ARM_STATION_DATA', str(tmp_path / 'data'))
    assert sc.Board().path == tmp_path / 'data' / 'lander' / 'scores.json'


def test_an_empty_board_has_no_scores_and_the_first_cadet_is_number_1(board):
    assert board.top() == []
    assert board.next_cadet_name() == 'Space Cadet 1'
    assert not board.path.exists(), 'reading must not create the file'


def test_scores_are_ranked_highest_first_with_their_places(board):
    assert board.record('Maya', 500, 2, 'MARS') == 1
    assert board.record('Leo', 900, 3, 'EUROPA') == 1
    assert board.record('Ava', 100) == 3
    assert [(s.name, s.score) for s in board.top()] == [('Leo', 900), ('Maya', 500),
                                                       ('Ava', 100)]
    leo = board.top()[0]
    assert (leo.level, leo.world) == (3, 'EUROPA') and leo.when


def test_an_equal_score_made_earlier_keeps_the_higher_place(board):
    board.record('First', 300)
    assert board.record('Second', 300) == 2
    assert [s.name for s in board.top()] == ['First', 'Second']


def test_only_the_best_are_kept_and_only_the_top_ten_shown(board):
    for points in range(sc.KEPT + 5):
        board.record(f'P{points}', points)
    assert len(board.top(sc.KEPT + 50)) == sc.KEPT
    assert len(board.top()) == sc.SHOWN == 10
    assert board.record('Nobody', 0) is None


def test_cadet_numbers_count_up_and_only_when_handed_out(board):
    assert board.next_cadet_name() == 'Space Cadet 1'
    assert board.next_cadet_name() == 'Space Cadet 1', 'peeking is not taking'
    assert board.claim_cadet_name() == 'Space Cadet 1'
    assert board.claim_cadet_name() == 'Space Cadet 2'
    board.record('Maya', 10)                    # a named player takes no number
    assert board.next_cadet_name() == 'Space Cadet 3'


def test_the_cadet_count_survives_reopening_the_board(board, tmp_path):
    board.claim_cadet_name()
    assert sc.Board(root=tmp_path).next_cadet_name() == 'Space Cadet 2'


@pytest.mark.parametrize('typed, kept', [
    ('  Maya  ', 'Maya'),
    ('Leo\tthe\n  Great', 'Leo the Great'),
    ('A' * 40, 'A' * sc.MAX_NAME),
    ('\x00\x07', ''),
    ('Zoë', 'Zoë'),
    (None, ''),
])
def test_names_are_cleaned_for_the_board(typed, kept):
    assert sc.clean_name(typed) == kept


def test_a_save_leaves_no_temporary_file_behind(board):
    board.record('Maya', 10)
    assert sorted(p.name for p in board.path.parent.iterdir()) == ['scores.json']


def test_an_unreadable_file_means_an_empty_board_and_is_kept_aside(board):
    board.path.parent.mkdir(parents=True)
    board.path.write_text('{not json', encoding='utf-8')
    assert board.top() == []
    assert board.next_cadet_name() == 'Space Cadet 1'
    board.record('Maya', 10)
    aside = board.path.with_name(sc.UNREADABLE_NAME)
    assert aside.read_text(encoding='utf-8') == '{not json'
    assert [s.name for s in board.top()] == ['Maya']


def test_one_bad_entry_costs_only_itself(board):
    board.path.parent.mkdir(parents=True)
    board.path.write_text(json.dumps({'version': 1, 'cadets': 4, 'scores': [
        {'name': 'Good', 'score': 50, 'level': 2, 'world': 'MARS', 'when': 'x'},
        {'name': '', 'score': 99},
        {'name': 'Neg', 'score': -5},
        {'name': 'Bool', 'score': True},
        'nonsense',
    ]}), encoding='utf-8')
    assert [s.name for s in board.top()] == ['Good']
    assert board.next_cadet_name() == 'Space Cadet 5'


def test_clearing_empties_the_board_restarts_the_cadets_and_keeps_a_copy(board):
    board.claim_cadet_name()
    board.record('Maya', 10)
    board.clear()
    assert board.top() == [] and board.next_cadet_name() == 'Space Cadet 1'
    kept = json.loads(board.path.with_name(sc.CLEARED_NAME).read_text(encoding='utf-8'))
    assert kept['scores'][0]['name'] == 'Maya'
    board.clear()                               # nothing to clear is not an error
