"""Ticket 18 from outside: impatient starts, a window closed too early, and broken requests.

The number in the name of each test is the acceptance criterion it belongs to.
"""

import ctypes
import socket
import time
import tkinter
from contextlib import ExitStack
from ctypes import wintypes

import pytest
from playwright.sync_api import expect, sync_playwright
from test_window_main import (
    PROJECT,
    WM_CLOSE,
    WM_GETICON,
    Program,
    assert_all_end_within_2_seconds,
    assert_helpers_end,
    close_window,
    gdi32,
    needs_desktop,
    needs_webview2,
    start_window,
    user32,
    wait_until,
)
from window_fakes import running_server

user32.GetForegroundWindow.restype = wintypes.HWND
user32.LoadImageW.argtypes = [
    wintypes.HINSTANCE,
    wintypes.LPCWSTR,
    wintypes.UINT,
    ctypes.c_int,
    ctypes.c_int,
    wintypes.UINT,
]
user32.LoadImageW.restype = wintypes.HANDLE
user32.DrawIconEx.argtypes = [
    wintypes.HDC,
    ctypes.c_int,
    ctypes.c_int,
    wintypes.HICON,
    ctypes.c_int,
    ctypes.c_int,
    wintypes.UINT,
    wintypes.HBRUSH,
    wintypes.UINT,
]


@pytest.fixture(scope="module")
def five_starts(tmp_path_factory):
    """Start the program five times at the same moment. Return the folder and the five programs."""
    data = tmp_path_factory.mktemp("five") / "data"
    with ExitStack() as programs:
        started = [programs.enter_context(Program(["-m", "window"], data)) for _ in range(5)]
        # The other four must end by themselves. After that, no second window can come any more.
        wait_until(lambda: sum(bool(program.processes()) for program in started) == 1, 20)
        yield data, started


@pytest.fixture
def window(five_starts):
    [program] = [program for program in five_starts[1] if program.processes()]
    return program.wait_for_window()


@needs_desktop
@needs_webview2
def test_2_five_starts_at_once_open_one_window(five_starts, window):
    data, _ = five_starts
    assert user32.IsWindowVisible(wintypes.HWND(window))
    assert not (data / "errors.log").exists()


@needs_desktop
@needs_webview2
def test_1_the_window_has_our_icon(window):
    """Without our icon the window has the one of Python, so it is not enough that there is one."""
    image_icon, from_file = 1, 0x10
    file = str(PROJECT / "window" / "page" / "coach.ico")
    ours = user32.LoadImageW(None, file, image_icon, 32, 32, from_file)
    assert ours
    assert points_of(user32.SendMessageW(window, WM_GETICON, 1, None)) == points_of(ours)


def points_of(icon):
    """Draw an icon and return the colors of its 32 x 32 points."""
    screen = user32.GetDC(None)
    memory = gdi32.CreateCompatibleDC(screen)
    bitmap = gdi32.CreateCompatibleBitmap(screen, 32, 32)
    gdi32.SelectObject(memory, bitmap)
    user32.DrawIconEx(memory, 0, 0, icon, 32, 32, 0, None, 3)  # 3: with its transparent parts
    points = [gdi32.GetPixel(memory, x, y) for y in range(32) for x in range(32)]
    gdi32.DeleteDC(memory)
    gdi32.DeleteObject(bitmap)
    user32.ReleaseDC(None, screen)
    assert len(set(points)) > 2  # something was drawn
    return points


@needs_desktop
@needs_webview2
def test_2_the_next_start_brings_the_window_to_the_front(five_starts, window):
    """Windows lets a program come to the front only if the one in front has started it.

    So this test first puts a window of its own in front, like the desktop of the student.
    """
    data, _ = five_starts
    cover = tkinter.Tk()
    try:
        cover.update()  # only now the window has its final handle
        cover.focus_force()

        def is_in_front(handle):
            cover.update()
            return user32.GetForegroundWindow() == handle

        handle = int(cover.frame(), 16)
        deadline = time.monotonic() + 2
        while not is_in_front(handle):
            if time.monotonic() > deadline:
                pytest.skip("Windows does not let this test put a window in front.")
        with Program(["Study Coach.pyw"], data) as second:
            assert_all_end_within_2_seconds(second)
        wait_until(lambda: is_in_front(window), 2)
    finally:
        cover.destroy()


@needs_desktop
@needs_webview2
def test_3_closing_while_the_page_is_loading_leaves_nothing(tmp_path):
    with Program(["-m", "window"], tmp_path) as first:
        user32.PostMessageW(first.wait_for_window(), WM_CLOSE, 0, 0)
        first.process.wait(2)
        # The next start works at once, also if helpers of the first one are still there.
        second, window = start_window(["-m", "window"], tmp_path)
        with second:
            close_window(second, window)
        assert_helpers_end(first)
    assert not (tmp_path / "errors.log").exists()


@pytest.fixture
def server(tmp_path):
    with running_server(tmp_path) as server:
        yield server


def connect(server):
    return socket.create_connection(("127.0.0.1", server.server_port), timeout=5)


def send(server, request):
    """Send bytes as they are, and return everything that comes back."""
    with connect(server) as connection:
        connection.sendall(request)
        reply = b""
        while piece := connection.recv(65_536):
            reply += piece
        return reply


def page_request(server):
    return (
        f"GET /{server.secret}/ HTTP/1.1\r\nHost: 127.0.0.1:{server.server_port}\r\n\r\n"
    ).encode()


# The tests of the server use Python's HTTP client, which refuses to send most of these.
@pytest.mark.parametrize(
    "request_text, status",
    [
        ("GET {path} HTTP/1.0\r\n\r\n", 403),
        ("GET {path} HTTP/1.1\r\nHost: evil.example\r\nHost: {host}\r\n\r\n", 403),
        ("HEAD {path} HTTP/1.1\r\nHost: {host}\r\n\r\n", 404),
        ("GET http://{host}{path} HTTP/1.1\r\nHost: {host}\r\n\r\n", 404),
        ("GET {path}%2e%2e%2fserver.py HTTP/1.1\r\nHost: {host}\r\n\r\n", 404),
        ("GET {path} HTTP/2.0\r\nHost: {host}\r\n\r\n", 404),
        ("GET {path}" + "a" * 70_000 + " HTTP/1.1\r\nHost: {host}\r\n\r\n", 404),
        ("GET {path} HTTP/1.1\r\nHost: {host}\r\nX: " + "a" * 70_000 + "\r\n\r\n", 404),
        ("\x16\x03\x01\x02\x00\n\n", 404),
        (
            "POST {path} HTTP/1.1\r\nHost: {host}\r\nOrigin: http://{host}\r\n"
            "Content-Length: " + "9" * 5000 + "\r\n\r\n",
            400,
        ),
    ],
    ids=[
        "no host",
        "two hosts",
        "HEAD",
        "whole address",
        "encoded path",
        "HTTP 2",
        "long path",
        "long header",
        "not HTTP",
        "huge length",
    ],
)
def test_5_a_broken_request_gets_an_error_of_ours(server, tmp_path, request_text, status):
    host = f"127.0.0.1:{server.server_port}"
    text = request_text.format(path=f"/{server.secret}/", host=host)
    reply = send(server, text.encode("latin-1"))
    assert reply.startswith(f"HTTP/1.0 {status} ".encode())
    assert b'\r\n\r\n{"error": {"code": ' in reply
    assert server.secret.encode() not in reply

    assert send(server, page_request(server)).startswith(b"HTTP/1.0 200 ")
    assert not (tmp_path / "errors.log").exists()


def test_5_clients_that_never_finish_do_not_stop_the_page(server):
    with ExitStack() as clients:
        for _ in range(50):
            clients.enter_context(connect(server))
            clients.enter_context(connect(server)).sendall(page_request(server)[:-2])
        assert send(server, page_request(server)).startswith(b"HTTP/1.0 200 ")


def test_6_high_contrast_has_no_picture_and_one_plain_color(server):
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="msedge")
        page = browser.new_page()
        for setting in [{"contrast": "more"}, {"contrast": "null", "forced_colors": "active"}]:
            page.emulate_media(**setting)
            page.goto(server.url)
            expect(page.locator("h1")).to_have_text("What do you want to study?")
            expect(page.locator("#scene")).to_be_hidden()
            expect(page.locator("body")).to_have_css("--card", "#12141f")
            expect(page.locator("body")).to_have_css("--over", "#12141f")
        browser.close()
