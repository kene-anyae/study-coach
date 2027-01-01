"""The few calls to Windows that Python does not have itself.

`Study Coach.pyw` also imports this file, before it knows whether .venv is there. So only the
standard library can be used here.
"""

import ctypes
from ctypes import wintypes

ERROR_ALREADY_EXISTS = 183
INFINITE = 0xFFFFFFFF
ANY_PROCESS = 0xFFFFFFFF
SW_RESTORE = 9
MB_YESNO = 0x4
MB_ICONERROR = 0x10
MB_ICONWARNING = 0x30
MB_DEFBUTTON2 = 0x100
MB_SETFOREGROUND = 0x10000
IDYES = 6

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
user32 = ctypes.WinDLL("user32", use_last_error=True)
shell32 = ctypes.WinDLL("shell32")

# ctypes takes every argument and every result for a number of 32 bits, if we do not say more.
# A handle has 64.
kernel32.CreateEventW.argtypes = [
    wintypes.LPVOID,
    wintypes.BOOL,
    wintypes.BOOL,
    wintypes.LPCWSTR,
]
kernel32.CreateEventW.restype = wintypes.HANDLE
kernel32.SetEvent.argtypes = [wintypes.HANDLE]
kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
user32.AllowSetForegroundWindow.argtypes = [wintypes.DWORD]
user32.IsIconic.argtypes = [wintypes.HWND]
user32.ShowWindowAsync.argtypes = [wintypes.HWND, ctypes.c_int]
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.MessageBoxW.argtypes = [
    wintypes.HWND,
    wintypes.LPCWSTR,
    wintypes.LPCWSTR,
    wintypes.UINT,
]


def claim(name: str) -> int | None:
    """Create a named event of Windows and return it, if no other program has it yet.

    Otherwise tell that program to come to the front, and return None. Windows removes the event
    when its program ends, also after a crash.
    """
    event = kernel32.CreateEventW(None, False, False, name)
    error = ctypes.get_last_error()
    if not event:
        raise ctypes.WinError(error)
    if error != ERROR_ALREADY_EXISTS:
        return event

    # Windows lets a program come to the front only if the one in front allows it. That is us,
    # because the student has just started us.
    user32.AllowSetForegroundWindow(ANY_PROCESS)
    kernel32.SetEvent(event)
    return None


def wait_for(event: int) -> None:
    """Wait until another program has set the event. After that it is not set any more."""
    kernel32.WaitForSingleObject(event, INFINITE)


def bring_to_front(window: int) -> None:
    if user32.IsIconic(window):  # minimized
        # Not ShowWindow(): it restores the window in the middle of our call, and then WebView2
        # cannot show its page again. The window would come back empty.
        user32.ShowWindowAsync(window, SW_RESTORE)
    user32.SetForegroundWindow(window)


def use_own_taskbar_button() -> None:
    """Without this, the taskbar shows the window under Python, with Python's icon."""
    shell32.SetCurrentProcessExplicitAppUserModelID(ctypes.c_wchar_p("StudyCoach"))


def show_message(text: str) -> None:
    """Show a message box and wait until it is closed."""
    user32.MessageBoxW(None, text, "Study Coach", MB_ICONERROR | MB_SETFOREGROUND)


def ask(question: str) -> bool:
    """Show a message box with Yes and No, and return whether the answer is Yes."""
    # The Enter key means No, because Yes changes something.
    style = MB_YESNO | MB_DEFBUTTON2 | MB_ICONWARNING | MB_SETFOREGROUND
    return user32.MessageBoxW(None, question, "Study Coach", style) == IDYES
