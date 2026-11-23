"""Processes the station starts, and makes sure die with it.

The station owns two children that must not outlive it: the ARM VIEW's RViz
(D-018) and the SIMULATION views' twin Gazebo (D-019). Both are started with
PR_SET_PDEATHSIG, so the kernel signals them when the station goes - even by
SIGKILL, when no Python cleanup runs at all.
"""

import ctypes
import signal

_PR_SET_PDEATHSIG = 1
# Loaded here, not in the child: between fork and exec only async-signal-safe
# work is safe, and the bridge's executor thread exists, so a dlopen there
# could deadlock on a lock that thread held at the fork.
# Not on Windows, where Station Lite (D-069) imports this and starts none
# of these children: there CDLL(None) is an error (TypeError or OSError,
# not checked on Windows; both are taken), and was one at import.
try:
    _libc = ctypes.CDLL(None, use_errno=True)
except (TypeError, OSError):
    _libc = None


def die_with_parent():
    """A Popen preexec_fn. Runs between fork and exec, so: one syscall."""
    _libc.prctl(_PR_SET_PDEATHSIG, signal.SIGTERM)
