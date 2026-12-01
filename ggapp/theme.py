"""Windows native dark titlebar integration (DwmSetWindowAttribute)."""
from __future__ import annotations

import ctypes
import sys


def apply_dark_titlebar(widget) -> None:
    """Enable dark DWM window caption bar on Windows 10/11 when a native HWND exists."""
    if sys.platform != 'win32' or widget is None:
        return
    try:
        hwnd = int(widget.winId())
        if not hwnd:
            return
        dwmapi = ctypes.WinDLL('dwmapi')
        dark = ctypes.c_int(1)
        # Attribute 20 on Windows 11 / 20H1+, fallback to attribute 19 on older Windows 10 builds.
        if dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), 20, ctypes.byref(dark), ctypes.sizeof(dark)) != 0:
            dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), 19, ctypes.byref(dark), ctypes.sizeof(dark))
    except Exception:
        pass
