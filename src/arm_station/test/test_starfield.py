"""The ARM VIEW's starfield (user request, 2026-10-13): what RViz is sent."""

import math

from visualization_msgs.msg import Marker

from arm_station.ros import starfield


def _radius(xyz):
    return math.sqrt(sum(c * c for c in xyz))


def test_it_is_the_same_sky_on_every_start():
    assert starfield.stars() == starfield.stars()


def test_every_star_is_on_the_shell_outside_the_enclosure():
    for name, sky in starfield.stars().items():
        for xyz, _ in sky:
            assert starfield.SHELL_MIN - 1e-9 <= _radius(xyz) <= starfield.SHELL_MAX + 1e-9, name


def test_the_stars_go_all_the_way_round_not_only_below():
    """A floor-only field seen from the side ends in a hard horizon line."""
    zs = [xyz[2] for sky in starfield.stars().values() for xyz, _ in sky]
    above = sum(z > 0 for z in zs)
    assert 0.4 < above / len(zs) < 0.6, above / len(zs)


def test_one_points_marker_per_size_class():
    markers = starfield.starfield_markers().markers
    assert [m.id for m in markers] == list(range(len(starfield.CLASSES)))
    sky = starfield.stars()
    for marker, (name, _, size, _) in zip(markers, starfield.CLASSES):
        assert marker.type == Marker.POINTS
        assert marker.ns == 'starfield'
        assert marker.header.frame_id == 'base_link'
        assert marker.scale.x == marker.scale.y == size
        assert len(marker.points) == len(marker.colors) == len(sky[name])


def test_every_star_is_opaque_and_a_real_colour():
    """Brightness is the grey level, never alpha."""
    for marker in starfield.starfield_markers().markers:
        for c in marker.colors:
            assert c.a == 1.0
            assert all(0.0 <= v <= 1.0 for v in (c.r, c.g, c.b)), c
