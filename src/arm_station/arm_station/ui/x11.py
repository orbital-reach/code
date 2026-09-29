"""Just enough Xlib to adopt another program's window. D-018.

The arm view is the real `rviz2`, running as its own process, with its window
moved inside ours. That is an X11 operation - Wayland has no cross-process
window adoption at all (D-012) - so this module is the one place the station
talks to X directly, through ctypes on libX11. No python-xlib: it is not
installed on the station host, and the six calls below do not justify a
package.

**Four things here were learned the hard way (2026-09-29, on the OptiPlex under
GNOME's XWayland), and each one fails silently:**

- Match on WM_CLASS as well as the title. Mutter's frame window carries the
  SAME title as the client inside it, and adopting the frame instead moves
  Mutter's decorations into the panel.
- Withdraw before reparenting. Reparent a window Mutter still manages and
  Mutter's unmanage step puts it straight back on the root with a new frame -
  the move is visible in the X tree for a moment and then undone.
- Search two levels deep. A managed window is a child of its frame, not of
  the root, so a root-only search finds nothing once Mutter has it.
- Install an error handler. Xlib's default one calls exit(), so a BadWindow
  from an RViz that died between two calls would take the whole station down.
"""

import ctypes
import ctypes.util

_Window = ctypes.c_ulong


class X11Unavailable(RuntimeError):
    """No libX11, or no X server to talk to."""


class _ClassHint(ctypes.Structure):
    _fields_ = [('res_name', ctypes.c_void_p), ('res_class', ctypes.c_void_p)]


_ERROR_HANDLER = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)
# Module-level so ctypes never frees it while Xlib still holds the pointer.
_ignore_errors = _ERROR_HANDLER(lambda display, event: 0)


def _load():
    path = ctypes.util.find_library('X11') or 'libX11.so.6'
    try:
        lib = ctypes.cdll.LoadLibrary(path)
    except OSError as error:
        raise X11Unavailable(f'libX11 not loadable ({error})') from error

    vp, win = ctypes.c_void_p, _Window
    lib.XOpenDisplay.restype = vp
    lib.XOpenDisplay.argtypes = [ctypes.c_char_p]
    lib.XCloseDisplay.argtypes = [vp]
    lib.XDefaultRootWindow.restype = win
    lib.XDefaultRootWindow.argtypes = [vp]
    lib.XDefaultScreen.argtypes = [vp]
    lib.XQueryTree.argtypes = [vp, win, ctypes.POINTER(win), ctypes.POINTER(win),
                               ctypes.POINTER(ctypes.POINTER(win)),
                               ctypes.POINTER(ctypes.c_uint)]
    lib.XFetchName.argtypes = [vp, win, ctypes.POINTER(ctypes.c_void_p)]
    lib.XGetClassHint.argtypes = [vp, win, ctypes.POINTER(_ClassHint)]
    lib.XFree.argtypes = [vp]
    lib.XWithdrawWindow.argtypes = [vp, win, ctypes.c_int]
    lib.XReparentWindow.argtypes = [vp, win, win, ctypes.c_int, ctypes.c_int]
    lib.XMapWindow.argtypes = [vp, win]
    lib.XMoveResizeWindow.argtypes = [vp, win, ctypes.c_int, ctypes.c_int,
                                      ctypes.c_uint, ctypes.c_uint]
    lib.XSync.argtypes = [vp, ctypes.c_int]
    lib.XFlush.argtypes = [vp]
    lib.XSetErrorHandler.argtypes = [_ERROR_HANDLER]
    lib.XSetErrorHandler.restype = vp
    return lib


class X11:
    """One connection to the X server, separate from Qt's own."""

    def __init__(self):
        self._lib = _load()
        self._display = self._lib.XOpenDisplay(None)
        if not self._display:
            raise X11Unavailable('XOpenDisplay failed - is DISPLAY set, and XAUTHORITY?')
        self._lib.XSetErrorHandler(_ignore_errors)
        self.root = self._lib.XDefaultRootWindow(self._display)

    def close(self) -> None:
        if self._display:
            self._lib.XCloseDisplay(self._display)
            self._display = None

    # --- looking ------------------------------------------------------------

    def _query(self, window):
        root, parent = _Window(), _Window()
        children = ctypes.POINTER(_Window)()
        count = ctypes.c_uint()
        if not self._lib.XQueryTree(self._display, window, ctypes.byref(root),
                                    ctypes.byref(parent), ctypes.byref(children),
                                    ctypes.byref(count)):
            return None, []
        found = [children[i] for i in range(count.value)]
        if children:
            self._lib.XFree(children)
        return parent.value, found

    def _take_string(self, pointer) -> str | None:
        if not pointer:
            return None
        text = ctypes.cast(pointer, ctypes.c_char_p).value
        self._lib.XFree(pointer)
        return text.decode('utf-8', 'replace') if text is not None else None

    def title(self, window) -> str | None:
        pointer = ctypes.c_void_p()
        if not self._lib.XFetchName(self._display, window, ctypes.byref(pointer)):
            return None
        return self._take_string(pointer.value)

    def wm_class(self, window) -> str | None:
        hint = _ClassHint()
        if not self._lib.XGetClassHint(self._display, window, ctypes.byref(hint)):
            return None
        self._take_string(hint.res_name)
        return self._take_string(hint.res_class)

    def parent(self, window):
        return self._query(window)[0]

    def find(self, title: str, wm_class: str, depth: int = 2, under=None):
        """The window with this exact title AND class, or None. See the top."""
        for window in self._query(self.root if under is None else under)[1]:
            if self.title(window) == title and self.wm_class(window) == wm_class:
                return window
            if depth > 1:
                hit = self.find(title, wm_class, depth - 1, window)
                if hit is not None:
                    return hit
        return None

    # --- moving -------------------------------------------------------------

    def withdraw(self, window) -> None:
        """Ask the window manager to let go of it (ICCCM 4.1.4)."""
        self._lib.XWithdrawWindow(self._display, window,
                                  self._lib.XDefaultScreen(self._display))
        self._lib.XSync(self._display, 0)

    def adopt(self, window, host, width: int, height: int) -> None:
        self._lib.XReparentWindow(self._display, window, host, 0, 0)
        self._lib.XMoveResizeWindow(self._display, window, 0, 0,
                                    max(int(width), 1), max(int(height), 1))
        self._lib.XMapWindow(self._display, window)
        self._lib.XSync(self._display, 0)

    def resize(self, window, width: int, height: int) -> None:
        self._lib.XMoveResizeWindow(self._display, window, 0, 0,
                                    max(int(width), 1), max(int(height), 1))
        self._lib.XFlush(self._display)
