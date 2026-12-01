"""Prepare a private console before calling pywinpty from a windowed process.

winpty-rs 1.0.4 unwraps ShowWindow's 'previously visible' return as an error.
An already hidden console can therefore panic. We allocate/hide our own console
first and never hide a console that belonged to the caller.
"""
import ctypes
import os
from ctypes import wintypes
from threading import Lock

from winpty import Backend, PtyProcess

_console_lock = Lock()


def prepare_console():
    if os.name != 'nt':
        return
    with _console_lock:
        kernel = ctypes.WinDLL('kernel32.dll', use_last_error=True, winmode=0x800)
        kernel.GetConsoleWindow.argtypes = []
        kernel.GetConsoleWindow.restype = wintypes.HWND
        kernel.AllocConsole.argtypes = []
        kernel.AllocConsole.restype = wintypes.BOOL
        if kernel.GetConsoleWindow():
            return
        if not kernel.AllocConsole():
            # AllocConsole also returns ERROR_ACCESS_DENIED when this process
            # already has a console without a visible HWND (e.g. a pseudoconsole).
            if ctypes.get_last_error() == 5:
                return
            raise RuntimeError('Windows не разрешила создать локальный терминал. Вход не начат.')
        user = ctypes.WinDLL('user32.dll', use_last_error=True, winmode=0x800)
        user.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        user.ShowWindow.restype = wintypes.BOOL
        # FALSE means "was already hidden", not failure. Never unwrap it.
        user.ShowWindow(kernel.GetConsoleWindow(), 0)


def spawn_terminal(arguments, **options):
    prepare_console()
    options.setdefault('backend', Backend.ConPTY)
    try:
        return PtyProcess.spawn(arguments, **options)
    except BaseException as error:
        if type(error).__module__ == 'pyo3_runtime' and type(error).__name__ == 'PanicException':
            raise RuntimeError('Не удалось создать локальный терминал Windows. Вход не начат.') from None
        raise
