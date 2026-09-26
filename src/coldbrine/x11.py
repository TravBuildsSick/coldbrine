"""Ask KWin (X11) to pause desktop compositing while a window is open.

On some setups — measured on a GTX 645 with the legacy NVIDIA 470 driver,
KWin 6 on X11, a 3440x1440 screen — the compositor makes every repaint of a
large window cost ~110 ms, so the canvas crawls at a few frames a second
whatever the app draws. With compositing blocked the same repaint is ~12 ms.

_KDE_NET_WM_BLOCK_COMPOSITING is KWin's per-window hint for exactly this: the
compositor is suspended while any window carrying it exists, and comes back
by itself when the window closes (or the hint is cleared). Other window
managers ignore it. Uses libX11 through ctypes so it needs no extra package.
"""
from __future__ import annotations

import ctypes
import ctypes.util

_XA_CARDINAL = 6
_PROP_MODE_REPLACE = 0

_xlib = None
_display = None


def _connect() -> bool:
    global _xlib, _display
    if _display:
        return True
    path = ctypes.util.find_library("X11")
    if not path:
        return False
    xlib = ctypes.CDLL(path)
    xlib.XOpenDisplay.restype = ctypes.c_void_p
    xlib.XOpenDisplay.argtypes = [ctypes.c_char_p]
    xlib.XInternAtom.restype = ctypes.c_ulong
    xlib.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
    xlib.XChangeProperty.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong,
                                     ctypes.c_int, ctypes.c_int, ctypes.c_void_p, ctypes.c_int]
    xlib.XFlush.argtypes = [ctypes.c_void_p]
    display = xlib.XOpenDisplay(None)
    if not display:
        return False
    _xlib, _display = xlib, display
    return True


def set_block_compositing(window_id: int, block: bool) -> bool:
    """Set or clear the hint on a native X11 window. False if X11 isn't available."""
    try:
        if not _connect():
            return False
        atom = _xlib.XInternAtom(_display, b"_KDE_NET_WM_BLOCK_COMPOSITING", 0)
        # Format-32 property data is passed as C longs, whatever their width.
        value = ctypes.c_long(1 if block else 0)
        _xlib.XChangeProperty(_display, window_id, atom, _XA_CARDINAL, 32, _PROP_MODE_REPLACE,
                              ctypes.byref(value), 1)
        _xlib.XFlush(_display)
        return True
    except (OSError, AttributeError):
        return False
