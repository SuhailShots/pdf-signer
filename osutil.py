"""Small platform differences: opening files and showing them in Finder / Explorer."""
import os
import subprocess
import sys

FILE_MANAGER = "Finder" if sys.platform == "darwin" else "Explorer" if sys.platform == "win32" else "Files"


def reveal(path):
    if sys.platform == "darwin":
        subprocess.run(["open", "-R", path])
    elif sys.platform == "win32":
        subprocess.run(["explorer", "/select,", os.path.normpath(path)])
    else:
        subprocess.run(["xdg-open", os.path.dirname(path)])


def open_file(path):
    if sys.platform == "darwin":
        subprocess.run(["open", path])
    elif sys.platform == "win32":
        os.startfile(path)
    else:
        subprocess.run(["xdg-open", path])


def hard_exit(code):
    """End the process now, skipping interpreter and library shutdown.

    On Windows os._exit still unloads every DLL, and that crashes with an access violation if the
    draw-a-signature window was ever created. TerminateProcess ends the process without unloading.
    """
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes
        kernel32 = ctypes.windll.kernel32
        kernel32.GetCurrentProcess.restype = wintypes.HANDLE
        kernel32.TerminateProcess.argtypes = (wintypes.HANDLE, wintypes.UINT)
        kernel32.TerminateProcess(kernel32.GetCurrentProcess(), code)
    os._exit(code)


def no_window_flags():
    """creationflags that stop a console window flashing up for helper processes on Windows."""
    return 0x08000000 if sys.platform == "win32" else 0      # CREATE_NO_WINDOW
