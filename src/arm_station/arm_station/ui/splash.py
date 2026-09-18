"""The screen students see while the stack comes up.

Deliberately static. The windows appear immediately and show this, so the app
is never a blank screen waiting on controllers that take seconds to activate.
"""

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import QFrame, QLabel, QVBoxLayout, QWidget


class SplashScreen(QWidget):

    def __init__(self, message='Loading Program...', parent=None):
        super().__init__(parent)
        self.setObjectName('splash')

        title = QLabel('ARM STATION')
        title.setObjectName('splashTitle')
        title.setAlignment(Qt.AlignCenter)

        rule = QFrame()
        rule.setObjectName('splashRule')
        rule.setFrameShape(QFrame.HLine)

        headline = QLabel('PLEASE WAIT')
        headline.setObjectName('splashHeadline')
        headline.setAlignment(Qt.AlignCenter)

        self._message = QLabel(message)
        self._message.setObjectName('splashMessage')
        self._message.setAlignment(Qt.AlignCenter)

        layout = QVBoxLayout(self)
        layout.addStretch(1)
        layout.addWidget(title)
        layout.addSpacing(20)
        layout.addWidget(rule)
        layout.addSpacing(20)
        layout.addWidget(headline)
        layout.addSpacing(8)
        layout.addWidget(self._message)
        layout.addStretch(1)

    def set_message(self, text: str) -> None:
        self._message.setText(text)
