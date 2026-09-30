"""station_arm.rviz: the developers' view, minus the ways it could drive the arm.

The ARM VIEW is the real RViz (D-018), and RViz is not only a viewer. The
developer config's joint-edit rings publish /joint_jog straight to
cartesian_teleop, and three stock tools publish on a click. In the station /joy
is the only way anything drives the arm (station-contracts.md invariant 4), so
the station's config has to leave all of that out - and has to keep showing
everything else, or the two configs drift until the station's arm view is
missing something nobody noticed removing.
"""

from pathlib import Path

import pytest
import yaml

RVIZ_DIR = Path(__file__).resolve().parents[2] / 'arm_description' / 'rviz'
STATION = RVIZ_DIR / 'station_arm.rviz'
DEVELOPER = RVIZ_DIR / 'view_arm.rviz'

# Displays that send something, rather than only show it.
DRIVES_THE_ARM = {'rviz_default_plugins/InteractiveMarkers'}
# Left out for cost, not safety: the cameras window already shows the wrist
# feed, and a hidden Image display still subscribes and decodes every frame.
LEFT_OUT = DRIVES_THE_ARM | {'rviz_default_plugins/Image'}
# Tools that do not publish. Everything else in rviz_default_plugins that is a
# tool either publishes on a click or selects things, and RViz keeps their
# keyboard shortcuts even with --fullscreen hiding the toolbar.
LOOK_ONLY_TOOLS = {'rviz_default_plugins/Interact',
                   'rviz_default_plugins/MoveCamera',
                   'rviz_default_plugins/FocusCamera'}


def _load(path):
    return yaml.safe_load(path.read_text())['Visualization Manager']


@pytest.fixture(scope='module')
def station():
    return _load(STATION)


@pytest.fixture(scope='module')
def developer():
    return _load(DEVELOPER)


def test_nothing_in_the_station_view_can_drive_the_arm(station):
    classes = {d['Class'] for d in station['Displays']}
    assert not classes & DRIVES_THE_ARM


def test_the_station_view_has_only_look_only_tools(station):
    tools = {t['Class'] for t in station['Tools']}
    assert tools <= LOOK_ONLY_TOOLS, tools - LOOK_ONLY_TOOLS
    for tool in station['Tools']:
        assert 'Topic' not in tool, f"{tool['Class']} publishes"


def test_the_station_view_shows_everything_else(station, developer):
    """Same displays, same topics, same order - so they cannot quietly drift."""
    def shown(manager):
        return [(d['Class'], d['Name'], (d.get('Topic') or {}).get('Value'))
                for d in manager['Displays'] if d['Class'] not in LEFT_OUT]
    assert shown(station) == shown(developer)


def test_the_station_view_looks_from_the_same_place(station, developer):
    assert station['Global Options'] == developer['Global Options']
    assert station['Views']['Current'] == developer['Views']['Current']


def test_the_station_view_shows_no_debugging_axes(station):
    """BaseAxes and EEAxes were for developers. In front of a child they are
    three more coloured bars that mean nothing (user request, 2026-09-30).
    Disabled, not deleted, so the drift check above still pairs the two
    configs display for display; the developer view keeps them."""
    for display in station['Displays']:
        if display['Class'] == 'rviz_default_plugins/Axes':
            assert display['Enabled'] is False, display['Name']


def test_the_station_view_keeps_the_control_directions(station):
    (triad,) = [d for d in station['Displays'] if d['Name'] == 'ControlFrame']
    assert triad['Enabled'] is True
    assert triad['Topic']['Value'] == '/arm_teleop/control_frame'


def test_the_developer_view_still_has_its_axes(developer):
    names = {d['Name'] for d in developer['Displays'] if d.get('Enabled')}
    assert {'BaseAxes', 'EEAxes'} <= names
