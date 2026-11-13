"""What the mission list shows, and in what order."""

from arm_station.missions.model import Mission, Step
from arm_station.missions.search import (GROUP_ALL, GROUP_CUSTOM,
                                         GROUP_SIMULATION, GROUPS,
                                         SORT_EASIEST, SORT_HARDEST, SORT_NAME,
                                         SORT_NEWEST, SORTS, in_group, matches,
                                         select)


def mission(mid, name, difficulty=1, visible=True, created='2026-09-01T00:00:00+00:00',
            briefing='', steps=('Do it.',), sim_scene=None):
    return Mission(id=mid, name=name, difficulty=difficulty, visible=visible,
                   created=created, briefing_text=briefing,
                   steps=tuple(Step(text=t) for t in steps), sim_scene=sim_scene)


SAT = mission('sat', 'Satellite Panel Pickup', 3, created='2026-09-03T00:00:00+00:00',
              briefing='Grab the red block.')
WALL = mission('wall', 'The Invisible Wall', 2, created='2026-09-02T00:00:00+00:00',
               steps=('Drive forward until the arm stops.',))
FLIGHT = mission('flight', 'First Flight', 1, created='2026-09-01T00:00:00+00:00')
SECRET = mission('secret', 'Secret Test', 2, visible=False)
ALL = [SAT, WALL, FLIGHT, SECRET]


def ids(missions):
    return [m.id for m in missions]


def test_the_default_sort_is_by_name():
    assert SORTS[0] == SORT_NAME
    assert ids(select(ALL)) == ['flight', 'sat', 'wall']


def test_hidden_missions_stay_hidden_unless_asked_for():
    assert 'secret' not in ids(select(ALL))
    assert 'secret' in ids(select(ALL, include_hidden=True))


def test_easiest_and_hardest_first():
    assert ids(select(ALL, sort=SORT_EASIEST)) == ['flight', 'wall', 'sat']
    assert ids(select(ALL, sort=SORT_HARDEST)) == ['sat', 'wall', 'flight']


def test_newest_first():
    assert ids(select(ALL, sort=SORT_NEWEST)) == ['sat', 'wall', 'flight']


def test_ties_fall_back_to_name_so_the_list_never_reshuffles():
    a = mission('a', 'Alpha', 2, created='2026-09-05T00:00:00+00:00')
    b = mission('b', 'Bravo', 2, created='2026-09-05T00:00:00+00:00')
    for sort in SORTS:
        assert ids(select([b, a], sort=sort)) == ['a', 'b'], sort


def test_search_is_every_word_any_order_any_case():
    assert matches(WALL, 'WALL invisible')
    assert not matches(WALL, 'wall satellite')


def test_search_matches_part_of_a_word():
    assert matches(SAT, 'sat')


def test_search_looks_in_the_briefing_and_the_steps():
    assert matches(SAT, 'red block')
    assert matches(WALL, 'arm stops')


def test_an_empty_search_matches_everything():
    assert ids(select(ALL, query='   ')) == ids(select(ALL))


# --- the tabs: all missions, or the ones with a scene (2026-11-05) ----------

TOWER = mission('tower', 'Block Tower Training', 2, sim_scene='block_stacking',
                briefing='Stack the blocks.')
ROCKET = mission('rocket', 'Build the Rocket', 3, sim_scene='rocket_launch')
HIDDEN_SCENE = mission('moon', 'Moon Base Builder', 2, visible=False,
                       sim_scene='moon_base')
WITH_SCENES = ALL + [TOWER, ROCKET, HIDDEN_SCENE]


def test_the_default_group_is_every_mission():
    assert GROUPS[0] == GROUP_ALL
    assert ids(select(WITH_SCENES)) == ids(select(WITH_SCENES, group=GROUP_ALL))
    assert 'flight' in ids(select(WITH_SCENES)) and 'tower' in ids(select(WITH_SCENES))


def test_the_simulation_group_is_the_missions_with_a_scene():
    assert ids(select(WITH_SCENES, group=GROUP_SIMULATION)) == ['tower', 'rocket']
    assert in_group(TOWER, GROUP_SIMULATION)
    assert not in_group(FLIGHT, GROUP_SIMULATION)


def test_hidden_missions_stay_hidden_in_the_simulation_group_too():
    assert 'moon' not in ids(select(WITH_SCENES, group=GROUP_SIMULATION))
    assert 'moon' in ids(select(WITH_SCENES, group=GROUP_SIMULATION,
                                include_hidden=True))


def test_search_and_sort_work_inside_the_simulation_group():
    assert ids(select(WITH_SCENES, query='blocks', group=GROUP_SIMULATION)) == ['tower']
    assert ids(select(WITH_SCENES, query='panel', group=GROUP_SIMULATION)) == []
    assert ids(select(WITH_SCENES, sort=SORT_HARDEST,
                      group=GROUP_SIMULATION)) == ['rocket', 'tower']


# --- the custom tab: the missions a grown-up made (2026-11-12) -------------

# FLIGHT, WALL, SAT and TOWER came with the station; ROCKET and SECRET did not.
PREMADE = frozenset((m.id, m.created) for m in (FLIGHT, WALL, SAT, TOWER))


def test_the_custom_group_is_every_mission_that_is_not_premade():
    assert ids(select(WITH_SCENES, group=GROUP_CUSTOM, premade=PREMADE)) == ['rocket']
    assert ids(select(WITH_SCENES, group=GROUP_CUSTOM, premade=PREMADE,
                      include_hidden=True)) == ['rocket', 'moon', 'secret']


def test_with_nothing_premade_every_mission_is_custom():
    assert ids(select(WITH_SCENES, group=GROUP_CUSTOM)) == ids(select(WITH_SCENES))


def test_a_teachers_mission_sharing_a_seeds_id_is_still_custom():
    """A later seed may take a folder name a teacher's mission already had."""
    theirs = mission('flight', 'First Flight', created='2026-11-12T09:30:00+00:00')
    assert in_group(theirs, GROUP_CUSTOM, PREMADE)
    assert not in_group(FLIGHT, GROUP_CUSTOM, PREMADE)


def test_search_and_sort_work_inside_the_custom_group():
    premade = frozenset((m.id, m.created) for m in (FLIGHT, TOWER))
    assert ids(select(WITH_SCENES, group=GROUP_CUSTOM, premade=premade)) == \
        ['rocket', 'sat', 'wall']
    assert ids(select(WITH_SCENES, group=GROUP_CUSTOM, premade=premade,
                      query='grab')) == ['sat']
    assert ids(select(WITH_SCENES, group=GROUP_CUSTOM, premade=premade,
                      sort=SORT_EASIEST)) == ['wall', 'rocket', 'sat']
