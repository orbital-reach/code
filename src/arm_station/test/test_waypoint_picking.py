"""Right-clicking things in the camera views into waypoints (D-053, stage 3).

A tile outlines what its view shows and wears PATH's numbers; a right-click
on a thing asks for its menu; the cameras view builds the menu from PATH's
list; and the ARM VIEW gets the waypoints as markers. Offscreen.
"""

from PyQt5.QtCore import QPoint, Qt
from PyQt5.QtGui import QColor, QContextMenuEvent, QImage
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication
import pytest

from arm_station.assist import waypoints as wp
from arm_station.cameras import registry as reg
from arm_station.cameras import tags as tv
from arm_station.cameras import things as th
from arm_station.ui.camera_view import CameraTile, PURPOSE_COLOURS

WIDTH, HEIGHT = 320, 240


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def square(name, kind, x, y, side, distance=0.5):
    return th.ThingInView(name, kind, ((x, y), (x + side, y), (x + side, y + side), (x, y + side)),
                          distance)


def view(*things):
    return th.ThingsView(WIDTH, HEIGHT, tuple(things))


def picture():
    image = QImage(WIDTH, HEIGHT, QImage.Format_RGB888)
    image.fill(0x202020)
    return image


@pytest.fixture
def tile(qapp):
    tile = CameraTile(reg.Camera(id='sim_overhead', label='Top down'))
    tile._clock = Clock()
    tile.resize(WIDTH * 3, HEIGHT * 2 + 40)
    tile.show()
    for _ in range(3):
        qapp.processEvents()
    tile.set_frame(picture())
    return tile


def where(tile, x, y):
    drawn = tile.picture.pixmap()
    scale = drawn.width() / WIDTH
    ox = (tile.picture.width() - drawn.width()) / 2
    oy = (tile.picture.height() - drawn.height()) / 2
    return QPoint(int(tile.picture.x() + ox + x * scale), int(tile.picture.y() + oy + y * scale))


def count(pixmap, colour, box=None):
    image = pixmap.toImage()
    x0, y0, x1, y1 = box or (0, 0, image.width(), image.height())
    n = 0
    for y in range(y0, y1, 2):
        for x in range(x0, x1, 2):
            c = QColor(image.pixel(x, y))
            if (abs(c.red() - colour.red()) < 30 and abs(c.green() - colour.green()) < 30
                    and abs(c.blue() - colour.blue()) < 30):
                n += 1
    return n


def test_the_things_in_view_are_outlined_and_found_under_a_point(tile):
    tile.set_things(view(square('red_block', 'object', 40, 40, 60),
                         square('pad', 'place', 200, 120, 80)))
    assert tile.shown_things() == ('red_block', 'pad')
    assert tile.thing_at(where(tile, 70, 70)) == ('red_block', 'object')
    assert tile.thing_at(where(tile, 240, 160)) == ('pad', 'place')
    assert tile.thing_at(where(tile, 150, 20)) is None


def test_the_nearer_of_two_overlapping_things_is_found(tile):
    tile.set_things(view(square('pedestal', 'place', 40, 40, 80, distance=0.6),
                         square('block', 'object', 60, 50, 30, distance=0.5)))
    assert tile.thing_at(where(tile, 75, 65)) == ('block', 'object')
    assert tile.thing_at(where(tile, 45, 110)) == ('pedestal', 'place')


def test_a_waypoint_colours_its_thing_and_puts_its_number_on_it(tile):
    tile.set_things(view(square('red_block', 'object', 40, 60, 60)))
    colour = PURPOSE_COLOURS['pick_up']

    def part(y0, y1):
        # A band of the picture, in the drawn pixmap's pixels.
        drawn = tile.picture.pixmap()
        k = drawn.width() / WIDTH
        return count(drawn, colour, (int(30 * k), int(y0 * k), int(110 * k), int(y1 * k)))
    assert part(0, HEIGHT) == 0
    tile.set_badges({'red_block': ((1, 'pick_up'),)})
    assert part(110, 125) > 10                     # the outline's bottom edge
    assert part(30, 58) > 10                       # the badge, over its top


def test_the_outlines_go_with_the_view(tile):
    tile.set_things(view(square('red_block', 'object', 40, 40, 60)))
    tile._clock.now += tv.TAGS_STALE_S + 0.1
    tile.set_frame(picture())
    assert tile.shown_things() == () and tile.thing_at(where(tile, 70, 70)) is None
    tile.set_things(view(square('red_block', 'object', 40, 40, 60)))
    tile.set_standby()
    tile.set_frame(picture())
    assert tile.shown_things() == ()


def test_a_right_click_on_a_thing_asks_for_its_menu_and_brings_nothing_up(tile):
    tile.set_things(view(square('red_block', 'object', 40, 40, 60)))
    asked, clicks = [], []
    tile.object_menu_requested.connect(lambda c, n, k, p: asked.append((c, n, k)))
    tile.clicked.connect(clicks.append)
    QTest.mouseClick(tile, Qt.RightButton, pos=where(tile, 70, 70))
    QApplication.sendEvent(tile, QContextMenuEvent(QContextMenuEvent.Mouse, where(tile, 70, 70)))
    assert asked == [('sim_overhead', 'red_block', 'object')]
    assert clicks == []                              # a right-click is not a tap
    QApplication.sendEvent(tile, QContextMenuEvent(QContextMenuEvent.Mouse, where(tile, 300, 10)))
    assert len(asked) == 1


def test_a_seen_tag_can_be_right_clicked_into_a_waypoint(tile):
    corners = ((40.0, 40.0), (100.0, 40.0), (100.0, 100.0), (40.0, 100.0))
    tile.set_tags(tv.TagView(WIDTH, HEIGHT, (tv.SeenTag(12, corners, 60.0),)), frozenset())
    assert tile.thing_at(where(tile, 70, 70)) == ('tag_12', 'object')


# --- the cameras view's menu, from PATH's list -------------------------------------

@pytest.fixture
def cameras(qapp):
    from arm_station.ui.views import CamerasView
    cams = [reg.Camera(id='sim_overhead', label='Top down', group=reg.GROUP_SIMULATION)]
    v = CamerasView(cams)
    v.panel.set_tag_names({12: 'weather satellite'})
    return v


def entries(cameras, name, kind):
    return [text for text, _ in cameras.menu_entries(name, kind)]


def test_the_menu_offers_what_the_thing_can_be(cameras):
    assert entries(cameras, 'red_block', 'object') == ['Move to Red block', 'Pick up Red block']
    assert entries(cameras, 'pad', 'place') == ['Move to Pad']
    assert entries(cameras, 'tag_12', 'object') == ['Move to Weather satellite',
                                                    'Pick up Weather satellite']


def test_choosing_adds_it_to_path_and_opens_path(cameras):
    dict(cameras.menu_entries('red_block', 'object'))['Pick up Red block']()
    assert [(w.object, w.action) for w in cameras.waypoints.list.items] == [('red_block', 'pick_up')]
    assert not cameras.waypoints.isHidden()
    assert entries(cameras, 'pad', 'place') == ['Move to Pad', 'Put down on Pad']


def test_a_thing_with_waypoints_offers_to_remove_them_and_wears_their_numbers(cameras):
    cameras.add_waypoint('red_block', 'move_to')
    cameras.add_waypoint('red_block', 'pick_up')
    texts = entries(cameras, 'red_block', 'object')
    assert texts[-2:] == ['Remove waypoint 1 (move to)', 'Remove waypoint 2 (pick up)']
    assert cameras.panel.tile('sim_overhead')._badges == {
        'red_block': ((1, 'move_to'), (2, 'pick_up'))}
    dict(cameras.menu_entries('red_block', 'object'))['Remove waypoint 1 (move to)']()
    assert [w.action for w in cameras.waypoints.list.items] == ['pick_up']
    assert cameras.panel.tile('sim_overhead')._badges == {'red_block': ((1, 'pick_up'),)}


# --- the ARM VIEW's markers ----------------------------------------------------------

def scene():
    from arm_interfaces.msg import SceneObject, SceneObjects
    msg = SceneObjects()
    msg.header.frame_id = 'base_link'
    for name, (x, y, z), h in (('red_block', (0.19, 0.06, 0.05), 0.03), ('pad', (0.17, -0.11, 0.018), 0.035)):
        o = SceneObject(name=name, kind='object', shape='box')
        o.pose.position.x, o.pose.position.y, o.pose.position.z = x, y, z
        o.pose.orientation.w = 1.0
        o.size.x = o.size.y = 0.03
        o.size.z = h
        msg.objects.append(o)
    return msg


def test_the_arm_view_draws_each_waypoint_over_its_thing_stacked():
    from arm_station.ros import object_markers as om
    plan = (wp.Waypoint(1, 'red_block', 'move_to'), wp.Waypoint(2, 'red_block', 'pick_up'),
            wp.Waypoint(3, 'pad', 'put_down'), wp.Waypoint(4, 'ghost', 'move_to'))
    markers = om.waypoint_markers(scene(), plan)
    discs = [m for m in markers if m.ns == 'waypoints' and m.type == m.SPHERE]
    numbers = [m.text for m in markers if m.ns == 'waypoints' and m.type == m.TEXT_VIEW_FACING]
    assert numbers == ['1', '2', '3']                 # ghost is not on /objects
    assert [d.color for d in discs] == [om.WAYPOINT_COLOURS['move_to'],
                                        om.WAYPOINT_COLOURS['pick_up'],
                                        om.WAYPOINT_COLOURS['put_down']]
    assert discs[1].pose.position.z - discs[0].pose.position.z == pytest.approx(om.WAYPOINT_GAP)
    assert (discs[2].pose.position.x, discs[2].pose.position.y) == (0.17, -0.11)
    assert len({m.id for m in markers}) == len(markers)


def test_a_new_plan_redraws_the_arm_view(qapp):
    from arm_station.ros.bridge import StationBridge

    class Stub:
        def __init__(self):
            self.sent = []

        def publish(self, msg):
            self.sent.append(msg)

    class Node:
        def get_clock(self):
            class C:
                def now(self):
                    class T:
                        def to_msg(self):
                            from builtin_interfaces.msg import Time
                            return Time()
                    return T()
            return C()

    bridge = StationBridge(node_name='never_started')
    bridge._node, bridge._assist_plan_pub, bridge._objects_pub = Node(), Stub(), Stub()
    bridge._last_objects = scene()
    bridge.publish_assist_plan((wp.Waypoint(7, 'pad', 'move_to'),))
    (markers,) = bridge._objects_pub.sent
    assert [m.text for m in markers.markers if m.ns == 'waypoints' and m.text] == ['1']
