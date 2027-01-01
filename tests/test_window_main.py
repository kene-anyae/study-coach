"""Start and end of the window, also with the real one."""

import ctypes
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import warnings
import winreg
from contextlib import closing
from ctypes import wintypes
from pathlib import Path
from types import SimpleNamespace
from urllib.request import urlopen

import pytest
import webview
from playwright.sync_api import expect, sync_playwright
from window_fakes import DAY, MODEL, THEMES, FakeModel, add_notes, set_theme

from window import __main__ as main_module
from window import native
from window.data import Data
from window.study import start_run

PROJECT = Path(__file__).parent.parent
PYTHON = Path(sys.executable).with_name("pythonw.exe")  # the one without a terminal

# The same as `-m window`, but Playwright can look at the page in the real window. WebView2 then
# writes the number of its port into a file. It also has an environment variable for that, and
# ignores it if the program runs as administrator, as on GitHub.
WINDOW_WITH_A_PORT = """
import runpy, webview
webview.settings["REMOTE_DEBUGGING_PORT"] = 0
runpy.run_module("window", run_name="__main__")
"""

# Seconds. WebView2 is slow when it runs for the first time on a computer, and every run on GitHub
# is a first time. There it took 6 to 16 seconds until the page was there. Later it took 1 to 2, and
# rarely up to 24.
SLOW_START = 60

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32")
ntdll = ctypes.WinDLL("ntdll")
kernel32.CreateJobObjectW.restype = wintypes.HANDLE
kernel32.SetInformationJobObject.argtypes = [
    wintypes.HANDLE,
    ctypes.c_int,
    wintypes.LPVOID,
    wintypes.DWORD,
]
kernel32.QueryInformationJobObject.argtypes = [
    wintypes.HANDLE,
    ctypes.c_int,
    wintypes.LPVOID,
    wintypes.DWORD,
    wintypes.LPVOID,
]
kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
ntdll.NtResumeProcess.argtypes = [wintypes.HANDLE]
user32.GetProcessWindowStation.restype = wintypes.HANDLE
user32.GetUserObjectInformationW.argtypes = [
    wintypes.HANDLE,
    ctypes.c_int,
    wintypes.LPVOID,
    wintypes.DWORD,
    wintypes.LPVOID,
]
user32.GetDlgItem.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetDlgItem.restype = wintypes.HWND
user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPVOID]
user32.SendMessageW.restype = ctypes.c_ssize_t
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.ShowWindowAsync.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetDC.argtypes = [wintypes.HWND]
user32.GetDC.restype = wintypes.HDC
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
gdi32.CreateCompatibleDC.restype = wintypes.HDC
gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
gdi32.GetPixel.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
gdi32.DeleteDC.argtypes = [wintypes.HDC]
gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
WINDOW_FOUND = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

WM_GETTEXT = 0x0D
WM_CLOSE = 0x10
WM_GETICON = 0x7F
WM_COMMAND = 0x111
DM_GETDEFID = 0x400
IDYES = 6
IDNO = 7
SW_MINIMIZE = 6


def has_desktop():
    """Say whether windows can be seen here. A Windows service, for example, has no desktop."""
    flags = (wintypes.DWORD * 3)()  # the structure USEROBJECTFLAGS. Its last field says it
    station = user32.GetProcessWindowStation()
    user32.GetUserObjectInformationW(station, 1, flags, ctypes.sizeof(flags), None)
    return bool(flags[2] & 1)


def has_webview2():
    """Say whether Microsoft's WebView2 is installed. It writes its version into the registry."""
    key = r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"
    for root, folder in [
        (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node"),
        (winreg.HKEY_CURRENT_USER, "SOFTWARE"),
    ]:
        try:
            with winreg.OpenKey(root, rf"{folder}\{key}") as opened:
                return bool(winreg.QueryValueEx(opened, "pv")[0])
        except FileNotFoundError:
            pass
    return False


needs_desktop = pytest.mark.skipif(not has_desktop(), reason="There is no desktop for a window.")
needs_webview2 = pytest.mark.skipif(not has_webview2(), reason="WebView2 is not installed.")


class JobLimits(ctypes.Structure):
    """JOBOBJECT_EXTENDED_LIMIT_INFORMATION of Windows. We only need its flags."""

    _fields_ = [
        ("times", ctypes.c_int64 * 2),
        ("flags", wintypes.DWORD),
        ("rest", ctypes.c_size_t * 15),
    ]


class Program:
    """Runs a program inside a job of Windows.

    Every process that the program starts belongs to the job too. Windows ends all of them when
    the job is closed: at the end of the `with` block, and also if pytest itself is killed.
    """

    def __init__(self, command, data, folder=PROJECT):
        self.job = kernel32.CreateJobObjectW(None, None)
        limits = JobLimits(flags=0x2000)  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        assert kernel32.SetInformationJobObject(
            self.job, 9, ctypes.byref(limits), ctypes.sizeof(limits)
        )
        environment = os.environ | {"STUDY_COACH_DATA": str(data)}
        # The program waits until it is in the job. Otherwise it could start a process before.
        create_suspended = 0x4
        self.process = subprocess.Popen(
            [PYTHON, *command], cwd=folder, env=environment, creationflags=create_suspended
        )
        handle = int(self.process._handle)
        if not kernel32.AssignProcessToJobObject(self.job, handle):
            self.process.kill()
            raise ctypes.WinError(ctypes.get_last_error())
        ntdll.NtResumeProcess(handle)

    def __enter__(self):
        return self

    def __exit__(self, *error):
        kernel32.CloseHandle(self.job)
        self.process.wait(5)

    def processes(self):
        """Return the ids of all processes that still run."""
        answer = (ctypes.c_size_t * 101)()  # two numbers of 32 bits, then the ids
        kernel32.QueryInformationJobObject(
            self.job, 3, ctypes.byref(answer), ctypes.sizeof(answer), None
        )
        count = answer[0] >> 32
        return list(answer[1 : 1 + count])

    def windows(self):
        """Return the handles and titles of all windows that can be seen."""
        processes = self.processes()
        found = []

        @WINDOW_FOUND
        def look_at(window, _):
            process = wintypes.DWORD()
            user32.GetWindowThreadProcessId(wintypes.HWND(window), ctypes.byref(process))
            if process.value in processes and user32.IsWindowVisible(wintypes.HWND(window)):
                found.append((window, text_of(window)))
            return True

        user32.EnumWindows(look_at, 0)
        return found

    def wait_for_window(self):
        """Return the handle of its window, which must be the only one."""
        wait_until(self.windows, SLOW_START)
        [(window, title)] = self.windows()
        assert title == "Study Coach"
        return window


def text_of(window):
    text = ctypes.create_unicode_buffer(1000)
    user32.SendMessageW(window, WM_GETTEXT, len(text), text)
    return text.value


def shows_picture(window):
    """Say whether the student sees the picture of the theme in the window, or only one color."""
    screen = user32.GetDC(None)
    memory = gdi32.CreateCompatibleDC(screen)
    bitmap = gdi32.CreateCompatibleBitmap(screen, 800, 400)
    gdi32.SelectObject(memory, bitmap)
    user32.PrintWindow(window, memory, 2)  # 2: also what WebView2 draws
    colors = {gdi32.GetPixel(memory, x, 300) for x in range(50, 800, 5)}
    gdi32.DeleteDC(memory)
    gdi32.DeleteObject(bitmap)
    user32.ReleaseDC(None, screen)
    return len(colors) > 1


def wait_until(condition, seconds):
    """Wait until the function returns something true, and return that."""
    deadline = time.monotonic() + seconds
    while not (result := condition()):
        assert time.monotonic() < deadline, f"This did not happen within {seconds} seconds."
        time.sleep(0.02)
    return result


def assert_all_end_within_2_seconds(program):
    wait_until(lambda: not program.processes(), 2)


def assert_helpers_end(program):
    """The helpers of WebView2 notice by themselves that our program has ended.

    How fast is not up to us. Usually it takes half a second. But if they are still starting, they
    finish that first, and on new machines on GitHub it took 4 to 23 seconds.
    """
    wait_until(lambda: not program.processes(), 60)


def close_window(program, window):
    user32.PostMessageW(window, WM_CLOSE, 0, 0)
    program.process.wait(2)
    assert_helpers_end(program)


def read_message(box):
    return text_of(user32.GetDlgItem(box, 0xFFFF))  # the number of the text in every message box


def read_and_close_message(program):
    """Return the text of the message box that the program shows, and press OK."""
    box = program.wait_for_window()
    text = read_message(box)
    user32.PostMessageW(box, WM_CLOSE, 0, 0)
    assert_all_end_within_2_seconds(program)
    return text


def start_window(command, data):
    """Start the program and return it with its window, as soon as the page can be seen.

    On about 2 of 100 new machines on GitHub, WebView2 itself froze at its start, and the window
    stayed empty for good. Then we do what the student can do: close it and start again.
    """
    for _ in range(3):
        program = Program(command, data)
        window = program.wait_for_window()
        assert read_message(window) == ""  # a message box, and not the window
        try:
            wait_until(lambda: shows_picture(window), SLOW_START)
            return program, window
        except AssertionError:
            warnings.warn("The window stayed empty and was started again.", stacklevel=2)
            program.__exit__()
    pytest.fail("The window stayed empty three times.")


def read_port(file):
    """Return the port of WebView2 as text, or None as long as it does not show the page.

    WebView2 opens the port before there is a page, and Playwright does not wait for one.
    """
    try:
        port = file.read_text().split()[0]
        with urlopen(f"http://127.0.0.1:{port}/json/list", timeout=5) as answer:
            pages = json.load(answer)
    except OSError, IndexError:
        return None
    return port if any(page["title"] == "Study Coach" for page in pages) else None


@needs_desktop
@needs_webview2
def test_the_real_window(tmp_path):
    data = tmp_path / "data"
    port_file = data / "webview" / "EBWebView" / "DevToolsActivePort"

    first, window = start_window(["-c", WINDOW_WITH_A_PORT], data)
    with first:
        assert user32.SendMessageW(window, WM_GETICON, 1, None)
        port = wait_until(lambda: read_port(port_file), 20)

        with sync_playwright() as playwright:
            browser = playwright.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
            [page] = browser.contexts[0].pages
            expect(page.locator("html")).to_have_attribute("data-theme", "late-night")
            expect(page.locator("h1")).to_have_text("Study from your own notes")

            user32.ShowWindowAsync(window, SW_MINIMIZE)
            wait_until(lambda: user32.IsIconic(wintypes.HWND(window)), 5)
            with Program(["Study Coach.pyw"], data) as second:
                assert_all_end_within_2_seconds(second)
            # Whether it is also in front of all others cannot be tested here. Windows allows that
            # only if the second start comes from the student, and not from a test.
            wait_until(lambda: not user32.IsIconic(wintypes.HWND(window)), 5)
            # The window could come back empty, see native.bring_to_front().
            wait_until(lambda: shows_picture(window), 5)

        assert len(first.processes()) > 2  # Python, and WebView2 with its helpers
        close_window(first, window)
    assert not (data / "errors.log").exists()


@needs_desktop
@needs_webview2
def test_nothing_is_left_if_the_program_is_killed(tmp_path):
    program, window = start_window(["Study Coach.pyw"], tmp_path)
    with program:
        process = wintypes.DWORD()
        user32.GetWindowThreadProcessId(wintypes.HWND(window), ctypes.byref(process))
        os.kill(process.value, 9)
        assert_helpers_end(program)


@needs_desktop
@pytest.mark.parametrize("is_damaged", [False, True])
def test_message_if_the_project_is_not_set_up(tmp_path, is_damaged):
    if is_damaged:
        (tmp_path / ".venv" / "Scripts").mkdir(parents=True)
        (tmp_path / ".venv" / "Scripts" / "pythonw.exe").write_bytes(b"x")
    shutil.copy(PROJECT / "Study Coach.pyw", tmp_path)
    (tmp_path / "window").mkdir()
    for name in ["__init__.py", "native.py"]:
        shutil.copy(PROJECT / "window" / name, tmp_path / "window")
    with Program(["Study Coach.pyw"], tmp_path / "data", folder=tmp_path) as program:
        message = read_and_close_message(program)
    assert message == 'Study Coach is not set up yet. Follow "Set it up" in the README.'


@needs_desktop
def test_message_if_the_program_cannot_start(tmp_path):
    (tmp_path / "data").write_text("A file is in the place of the folder.")
    with Program(["-m", "window"], tmp_path / "data") as program:
        message = read_and_close_message(program)
    assert message == (
        "Study Coach could not start. Restart the computer and try again.\n\nFileExistsError"
    )


DAMAGED = (
    "Study Coach cannot read its saved data. Start again without topics and progress? "
    "The old file is kept in the same folder."
)
NEWER = "These data were saved by a newer Study Coach. Please open that one."
LOCKED = (
    "Study Coach cannot open its saved data. Another program is using them, or the folder "
    "cannot be written. Restart the computer and try again."
)


@needs_desktop
def test_a_newer_or_a_locked_file_is_not_touched(tmp_path):
    file = tmp_path / "study.sqlite"
    Data(file).close()
    with closing(sqlite3.connect(file, isolation_level=None)) as other:
        other.execute("PRAGMA user_version = 2")
    content = file.read_bytes()
    with Program(["-m", "window"], tmp_path) as program:
        assert read_and_close_message(program) == NEWER
    assert file.read_bytes() == content

    file.unlink()
    Data(file).close()
    with closing(sqlite3.connect(file, isolation_level=None)) as other:
        other.execute("BEGIN IMMEDIATE")
        with Program(["-m", "window"], tmp_path) as program:
            assert read_and_close_message(program) == LOCKED


@needs_desktop
@needs_webview2
def test_a_damaged_file_is_kept_after_no_and_after_yes(tmp_path):
    file = tmp_path / "study.sqlite"
    file.write_bytes(b"not a database")
    with Program(["-m", "window"], tmp_path) as program:
        box = program.wait_for_window()
        assert read_message(box) == DAMAGED
        assert user32.SendMessageW(box, DM_GETDEFID, 0, None) & 0xFFFF == IDNO  # the Enter key
        user32.PostMessageW(box, WM_COMMAND, IDNO, 0)
        assert_all_end_within_2_seconds(program)
    assert [path.name for path in tmp_path.glob("*.sqlite*")] == ["study.sqlite"]
    assert file.read_bytes() == b"not a database"

    with Program(["-m", "window"], tmp_path) as program:
        user32.PostMessageW(program.wait_for_window(), WM_COMMAND, IDYES, 0)
        wait_until((tmp_path / "webview").exists, SLOW_START)  # the window itself is there
        close_window(program, program.wait_for_window())
    [kept] = tmp_path.glob("study-damaged-*.sqlite")
    assert kept.read_bytes() == b"not a database"
    Data(file).close()  # the new one can be used
    assert not (tmp_path / "errors.log").exists()


@pytest.fixture
def messages(tmp_path, monkeypatch):
    """Use a folder of our own, and collect the message boxes instead of showing them."""
    monkeypatch.setenv("STUDY_COACH_DATA", str(tmp_path / "data"))
    messages = []
    monkeypatch.setattr(native, "show_message", messages.append)
    monkeypatch.setattr(main_module, "make_local_model", FakeModel)
    return messages


def test_an_error_at_the_start_is_shown_and_logged_without_its_message(
    messages, tmp_path, monkeypatch
):
    def fail(*arguments):
        raise LookupError("The Calvin cycle happens in the stroma.")

    monkeypatch.setattr(main_module, "CoachServer", fail)
    main_module.main()

    assert messages == [
        "Study Coach could not start. Restart the computer and try again.\n\nLookupError"
    ]
    log = (tmp_path / "data" / "errors.log").read_text()
    line = r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d LookupError __main__\.py:(\d+) __main__\.py:(\d+)\n"
    last_call, first_call = re.fullmatch(line, log).groups()
    assert int(last_call) > int(first_call)  # show_window() is below main() in the file


def test_a_missing_package_has_its_own_message(messages, monkeypatch):
    def fail(*arguments):
        raise ModuleNotFoundError("No module named 'webview'")

    monkeypatch.setattr(main_module, "show_window", fail)
    main_module.main()
    assert messages == ['A package is missing. Follow "Set it up" in the README again.']


@pytest.mark.parametrize(
    "package", ["webview", "httpx", "ollama", "pydantic", "langchain_core", "langchain_ollama"]
)
def test_a_package_that_only_the_worker_needs_is_missed_before_the_window_opens(
    messages, monkeypatch, package
):
    shown = []
    monkeypatch.setattr(main_module, "show_window", lambda *arguments: shown.append(arguments))
    monkeypatch.setitem(sys.modules, package, None)  # for Python, it is not installed then
    main_module.main()
    assert messages == ['A package is missing. Follow "Set it up" in the README again.']
    assert shown == []


def test_a_damaged_file_that_is_in_use_stays(messages, tmp_path, monkeypatch):
    file = tmp_path / "data" / "study.sqlite"
    file.parent.mkdir()
    file.write_bytes(b"not a database")
    monkeypatch.setattr(native, "ask", lambda question: True)
    with file.open("rb"):
        main_module.main()
    assert messages == [LOCKED]
    assert file.read_bytes() == b"not a database"
    assert "DataFileError" in (tmp_path / "data" / "errors.log").read_text()


@pytest.mark.parametrize("theme", ["late-night", "daylight"])
def test_the_options_of_the_window(messages, tmp_path, monkeypatch, theme):
    """Without opening one. Nobody would notice in the real window if one of them was wrong."""
    (tmp_path / "data").mkdir()
    with closing(Data(tmp_path / "data" / "study.sqlite")) as data:
        set_theme(data, theme)
    shown, started = [], []
    window = SimpleNamespace(events=SimpleNamespace(shown=threading.Event()))
    monkeypatch.setattr(webview, "create_window", lambda *a, **b: shown.append((a, b)) or window)
    monkeypatch.setattr(webview, "start", lambda **options: started.append(options))
    main_module.main()

    assert messages == []
    [((title, address), options)] = shown
    assert title == "Study Coach"
    assert re.fullmatch(r"http://127\.0\.0\.1:\d+/[\w-]{43}/", address)
    assert options["min_size"] == (380, 480)
    assert options["text_select"] and options["zoomable"]
    assert options["background_color"] == THEMES[theme][0]
    storage = str(tmp_path / "data" / "webview")
    assert started == [
        {"icon": str(main_module.ICON), "private_mode": False, "storage_path": storage}
    ]
    # SQLite removes its extra files when the last connection is closed.
    assert [file.name for file in (tmp_path / "data").iterdir()] == ["study.sqlite"]


def test_closing_the_window_while_a_question_is_being_written(messages, tmp_path, monkeypatch):
    model = FakeModel()
    model.may_go_on.clear()
    monkeypatch.setattr(main_module, "make_local_model", lambda: model)
    folder = tmp_path / "data"
    folder.mkdir()
    with closing(Data(folder / "study.sqlite")) as data:
        start_run(data, MODEL, DAY, add_notes(data, Cells=5)[0], "round")

    closed = []
    for name in ["Data", "Worker"]:
        kind = getattr(main_module, name)
        close = kind.close
        monkeypatch.setattr(
            kind, "close", lambda self, name=name, close=close: (closed.append(name), close(self))
        )
    window = SimpleNamespace(events=SimpleNamespace(shown=threading.Event()))
    monkeypatch.setattr(webview, "create_window", lambda *arguments, **options: window)
    # The student closes the window as soon as the model is at work.
    monkeypatch.setattr(
        webview, "start", lambda **options: wait_until(lambda: "write" in model.calls, 5)
    )
    main_module.main()
    assert closed == ["Worker", "Data"]
    assert model.calls[-1] == "free_memory"

    model.may_go_on.set()  # only now the question is ready
    [thread] = [thread for thread in threading.enumerate() if thread.name == "worker"]
    thread.join(5)
    assert not thread.is_alive()
    assert messages == []
    assert not (folder / "errors.log").exists()


def test_a_second_start_shows_nothing(messages, monkeypatch):
    shown = []
    monkeypatch.setattr(main_module, "show_window", lambda *arguments: shown.append(1))
    main_module.main()
    main_module.main()
    assert shown == [1]
    assert messages == []


@pytest.mark.parametrize("size, is_kept", [(100_000, True), (100_001, False)])
def test_a_long_log_is_deleted_at_the_start(messages, tmp_path, monkeypatch, size, is_kept):
    monkeypatch.setattr(main_module, "show_window", lambda *arguments: None)
    log = tmp_path / "data" / "errors.log"
    log.parent.mkdir()
    log.write_bytes(b"x" * size)
    main_module.main()
    assert log.exists() == is_kept
    assert messages == []


def test_the_usual_folder(monkeypatch):
    monkeypatch.delenv("STUDY_COACH_DATA", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", r"C:\Example")
    assert main_module.data_folder() == Path(r"C:\Example\StudyCoach")


@pytest.mark.parametrize(
    "screen, place",
    [
        ((1920, 1080), (410, 120, 1100, 800)),
        ((1366, 768), (133, 20, 1100, 688)),
        ((1024, 600), (20, 20, 984, 520)),
    ],
)
def test_the_window_is_in_the_middle_and_not_larger_than_the_screen(screen, place):
    assert main_module.window_place(*screen) == place
