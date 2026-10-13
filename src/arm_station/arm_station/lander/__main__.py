"""`python3 -m arm_station.lander`: the game window (app.py).

SIGUSR1 means "come to the front" (launcher.py), and its default action is
to end the process. It is ignored before anything slow is imported, so a
press that arrives while the game is still starting cannot close it; app.main
puts the real handler in once the window exists.
"""

import signal

signal.signal(signal.SIGUSR1, signal.SIG_IGN)

import sys  # noqa: E402

from arm_station.lander.app import main  # noqa: E402

sys.exit(main())
