"""What the mission list shows, in what order. Pure functions over Missions.

Kept out of the widget so every rule is a one-line test: which words match,
what "easiest first" does with a tie, and that a hidden mission stays hidden
unless someone asked to see hidden missions.
"""

SORT_NAME = 'name'
SORT_EASIEST = 'easiest'
SORT_HARDEST = 'hardest'
SORT_NEWEST = 'newest'

# In the order the sort dropdown lists them. The first is the default.
SORTS = (SORT_NAME, SORT_EASIEST, SORT_HARDEST, SORT_NEWEST)

GROUP_ALL = 'all'
GROUP_SIMULATION = 'simulation'

# In the order the list's tabs show them. The first is the default.
GROUPS = (GROUP_ALL, GROUP_SIMULATION)


def in_group(mission, group: str) -> bool:
    """Whether `mission` belongs on `group`'s tab.

    The simulation tab holds the missions that bring their own scene into
    the SIMULATION views (D-038). Only pre-made missions have one: the
    editor keeps a mission's scene but does not offer it.
    """
    if group == GROUP_SIMULATION:
        return bool(getattr(mission, 'sim_scene', None))
    return True


def search_text(mission) -> str:
    """Everything a search looks in: name, briefing, and every step."""
    parts = [mission.name, mission.briefing_text] + [s.text for s in mission.steps]
    return ' '.join(parts).casefold()


def matches(mission, query: str) -> bool:
    """Every word in the query appears somewhere, in any order, any case.

    Words rather than the whole phrase because a child types "arm wall", not
    "The Invisible Wall". Substrings rather than whole words because they
    type "sat" and expect Satellite.
    """
    words = query.casefold().split()
    if not words:
        return True
    haystack = search_text(mission)
    return all(word in haystack for word in words)


def _name_key(mission):
    return (mission.name.casefold(), mission.id)


def select(missions, query: str = '', sort: str = SORT_NAME,
           include_hidden: bool = False, group: str = GROUP_ALL) -> list:
    """Filter and order missions for the list.

    Ties always fall back to name, then id, so the list never reshuffles
    between two refreshes of the same data.
    """
    shown = [m for m in missions
             if (include_hidden or m.visible) and in_group(m, group)
             and matches(m, query)]

    if sort == SORT_EASIEST:
        key = lambda m: (m.difficulty,) + _name_key(m)            # noqa: E731
    elif sort == SORT_HARDEST:
        key = lambda m: (-m.difficulty,) + _name_key(m)           # noqa: E731
    elif sort == SORT_NEWEST:
        # ISO 8601 stamps sort as text. Two passes rather than negating a
        # string: newest first, then name ascending within the same stamp.
        shown.sort(key=_name_key)
        shown.sort(key=lambda m: m.created, reverse=True)
        return shown
    else:
        key = _name_key
    return sorted(shown, key=key)
