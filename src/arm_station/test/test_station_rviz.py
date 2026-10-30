"""station_arm.rviz: the developers' view, minus the ways it could drive the arm.

The ARM VIEW is the real RViz (D-018), and RViz is not only a viewer. The
developer config's joint-edit rings publish /joint_jog straight to
cartesian_teleop, and three stock tools publish on a click. In the station /joy
is the only way anything drives the arm (station-contracts.md invariant 4), so
the station's config has to leave all of that out - and has to keep showing
everything else, or the two configs drift until the station's arm view is
missing something nobody noticed removing.

It looks different in one way, on purpose: the arm floats in space (user
request, 2026-10-13). A black background, no grid, and the GUI's starfield.
"""

from pathlib import Path

import pytest
import yaml

from arm_station.ros.starfield import STARFIELD_TOPIC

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
# Displays only the station has. The GUI publishes the stars, so the
# developers' view has nothing to show there.
# Objects (D-053): the station's bridge draws /objects, as it does the stars.
STATION_ONLY = {'Starfield', 'Objects'}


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
                for d in manager['Displays']
                if d['Class'] not in LEFT_OUT and d['Name'] not in STATION_ONLY]
    assert shown(station) == shown(developer)


def test_the_station_view_looks_from_the_same_place(station, developer):
    def options(manager):
        return {k: v for k, v in manager['Global Options'].items()
                if k != 'Background Color'}
    assert options(station) == options(developer)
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


def test_the_station_view_floats_the_arm_in_space(station):
    """Black sky, no grid, and the stars the GUI publishes. The grid is
    disabled, not deleted, so the drift check above still pairs the two
    configs display for display."""
    assert station['Global Options']['Background Color'] == '0; 0; 0'
    (grid,) = [d for d in station['Displays']
               if d['Class'] == 'rviz_default_plugins/Grid']
    assert grid['Enabled'] is False and grid['Value'] is False
    (sky,) = [d for d in station['Displays'] if d['Name'] == 'Starfield']
    assert sky['Enabled'] is True
    assert sky['Namespaces'] == {'starfield': True}
    assert sky['Topic']['Value'] == STARFIELD_TOPIC
    # Sent once by the bridge, before RViz starts: only a latched
    # subscription ever sees it.
    assert sky['Topic']['Durability Policy'] == 'Transient Local'


def test_the_developer_view_keeps_its_grid(developer):
    (grid,) = [d for d in developer['Displays']
               if d['Class'] == 'rviz_default_plugins/Grid']
    assert grid['Enabled'] is True
    assert 'Starfield' not in {d['Name'] for d in developer['Displays']}
