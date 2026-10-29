"""What the station knows about each tag, for the tiles and the cards (D-052).

Two sources: arm_vision's tags.yaml (the size test and the test cube, the
station's own) and the teachers' objects (objects/store.py). A tile labels
a tag with its object's name if a teacher made one, else tags.yaml's; a
card shows the object, if there is one. `reload` re-reads the objects after
the editor saves.
"""


class ObjectLibrary:

    def __init__(self, store=None, base_names=None):
        self._store = store
        self._base = dict(base_names or {})
        self._objects = {}
        self.reload()

    def reload(self) -> None:
        if self._store is None:
            self._objects = {}
            return
        objects, _problems = self._store.load_all()
        self._objects = {o.tag: o for o in objects}

    def names(self) -> dict:
        """Tag number -> name, the teachers' over tags.yaml's."""
        names = dict(self._base)
        names.update({tag: obj.name for tag, obj in self._objects.items()})
        return names

    def object(self, tag: int):
        return self._objects.get(tag)

    def picture(self, tag: int):
        obj = self._objects.get(tag)
        return self._store.picture_file(obj) if obj is not None and obj.picture else None

    @property
    def reserved(self) -> tuple:
        """tags.yaml's numbers, which a teacher's object may not take."""
        return tuple(self._base)
