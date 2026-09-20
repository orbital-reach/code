"""Mission pictures: reading them small, showing them fitted, importing them.

A teacher's picture is usually a phone photo, 12 megapixels and several MB.
Decoding that at full size costs the Pi about 48 MB of RAM per picture, so
nothing here ever does. Reads go through QImageReader with a scaled size, and
imports are shrunk to MAX_PICTURE_SIDE before they reach the mission folder -
which also keeps a mission small enough to carry on a USB stick.
"""

from pathlib import Path
import uuid

from PyQt5.QtCore import QSize, Qt
from PyQt5.QtGui import QImage, QImageReader, QPixmap
from PyQt5.QtWidgets import QLabel, QSizePolicy

# The Ops window is 1280 wide, and a mission picture never fills more than it.
MAX_PICTURE_SIDE = 1280
JPEG_QUALITY = 85


class PictureError(ValueError):
    pass


def read_image(path, max_side: int = MAX_PICTURE_SIDE) -> QImage:
    """Decode `path` no larger than `max_side`, upright. Null image on failure."""
    reader = QImageReader(str(path))
    # Phone photos are stored sideways with an EXIF rotation tag; without
    # this a portrait photo shows up lying on its side.
    reader.setAutoTransform(True)
    size = reader.size()
    if size.isValid() and max(size.width(), size.height()) > max_side:
        reader.setScaledSize(size.scaled(max_side, max_side, Qt.KeepAspectRatio))
    return reader.read()


def import_picture(source, folder) -> Path:
    """Shrink `source` into `folder` as PNG (if it has transparency) or JPEG.

    Returns the new file. Raises PictureError with Qt's reason if the file is
    not a picture Qt can read - a renamed PDF, a WebP, a HEIC.
    """
    image = read_image(source)
    if image.isNull():
        raise PictureError(f'{Path(source).name} is not a picture this station can show '
                           '(use PNG, JPEG, GIF or BMP)')
    alpha = image.hasAlphaChannel()
    target = Path(folder) / f'{uuid.uuid4().hex}{".png" if alpha else ".jpg"}'
    if alpha:
        saved = image.save(str(target), 'PNG')
    else:
        saved = image.convertToFormat(QImage.Format_RGB888).save(
            str(target), 'JPEG', JPEG_QUALITY)
    if not saved:
        raise PictureError(f'could not write {target}')
    return target


class PictureLabel(QLabel):
    """A picture fitted to the space it is given, keeping its shape.

    Holds one decoded copy at MAX_PICTURE_SIDE and rescales that on resize,
    rather than going back to the file. With no picture, or one that will not
    decode, it shows `empty_text` instead of an error: a missing picture in a
    mission copied from a USB stick must not stop a child's mission.
    """

    def __init__(self, empty_text: str = '', parent=None):
        super().__init__(parent)
        self.setObjectName('missionPicture')
        self.setAlignment(Qt.AlignCenter)
        self.setMinimumSize(QSize(120, 68))
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._empty_text = empty_text
        self._source = None
        self.path = None
        self.set_path(None)

    def set_path(self, path) -> None:
        self.path = Path(path) if path else None
        image = read_image(self.path) if self.path else QImage()
        self._source = None if image.isNull() else QPixmap.fromImage(image)
        if self._source is None:
            self.setPixmap(QPixmap())
            self.setText(self._empty_text)
        else:
            self.setText('')
            self._fit()

    @property
    def has_picture(self) -> bool:
        return self._source is not None

    def resizeEvent(self, event):                                    # noqa: N802
        super().resizeEvent(event)
        self._fit()

    def _fit(self):
        if self._source is None:
            return
        self.setPixmap(self._source.scaled(self.size(), Qt.KeepAspectRatio,
                                           Qt.SmoothTransformation))

    def sizeHint(self):                                              # noqa: N802
        return QSize(480, 270)

    def minimumSizeHint(self):                                       # noqa: N802
        # QLabel's own answer is the current pixmap's size. Since _fit sets a
        # pixmap exactly as big as the label, that would let the label grow
        # on every resize and never shrink back.
        return self.minimumSize()


def thumbnail(path, size: QSize = QSize(112, 63)) -> QPixmap:
    """A small pixmap for the mission list. Null pixmap if it will not decode."""
    image = read_image(path, max(size.width(), size.height())) if path else QImage()
    if image.isNull():
        return QPixmap()
    return QPixmap.fromImage(image).scaled(size, Qt.KeepAspectRatio,
                                           Qt.SmoothTransformation)
