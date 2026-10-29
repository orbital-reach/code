"""An object's tag as a PDF to print, from arm_vision's own sheet (D-052).

The same vector page as the size test (arm_vision/tag_sheet.py): the tag
with its two cells of white and a grey cut line, and the 100 mm bar a
teacher measures and types back into OBJECTS AND TAGS (after SAVE TAG AS
and a printer elsewhere: the station host has none), which is how the
detector learns the size the paper really has (objects/model.py).
"""

from dataclasses import dataclass

FAMILY = 'DICT_APRILTAG_36h11'


class PrintError(RuntimeError):
    pass


@dataclass(frozen=True)
class _Tag:
    """What tag_sheet.layout and page_content read from a tag."""

    id: int  # noqa: A003 - tag_sheet's name for it
    size_mm: float
    name: str


@dataclass(frozen=True)
class _Family:
    dictionary: str = FAMILY


def tag_pdf(obj, paper='letter') -> bytes:
    """The PDF for `obj`'s tag at its drawn size, titled with its name."""
    try:
        from arm_vision import tag_sheet
    except ImportError as error:
        raise PrintError(f'arm_vision is not installed here, so tags cannot be '
                         f'drawn ({error})') from error
    tag = _Tag(id=obj.tag, size_mm=obj.printed_mm, name=obj.name)
    # Short: the sheet adds "page 1 of 1" at 13 pt, and its second line
    # already says to check the bar.
    title = f'{obj.name} (tag {obj.tag})'
    return tag_sheet.sheet(_Family(), [tag], paper, title)
