"""mastery_server with a fake mastery-api folder and a tiny stand-in for the real server."""

import socket
import subprocess
import sys
import time

import pytest

from coach import mastery, server
from coach.errors import MasteryError
from coach.mastery import MasteryApi
from coach.server import mastery_server, stop_server

# Every stand-in ends by itself after a minute, so a failing test cannot leave one behind.

# Answers like Mastery API when it is asked for progress without a topic.
WORKING_SERVER = """
import os
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(400)
        self.end_headers()
        self.wfile.write(b'{"error": {"code": "validation_error", "message": "No topic."}}')

threading.Timer(60, os._exit, [1]).start()
HTTPServer(("127.0.0.1", int(os.environ["STAND_IN_PORT"])), Handler).serve_forever()
"""
SILENT_SERVER = "import time; print('started', flush=True); time.sleep(60)"
BROKEN_SERVER = "raise SystemExit('The database is broken.')"


class FakeApi:
    """is_running() gives the replies in order, and keeps giving the last one."""

    def __init__(self, *replies):
        self.replies = list(replies)

    def is_running(self):
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(reply, BaseException):  # KeyboardInterrupt is not an Exception
            raise reply
        return reply


@pytest.fixture
def log_path(tmp_path):
    return tmp_path / "mastery-api.log"


@pytest.fixture
def install(tmp_path, monkeypatch):
    """Return a function that makes a fake mastery-api folder with the given program."""
    real_popen = subprocess.Popen
    folder = tmp_path / "mastery-api"
    python = folder / ".venv" / "Scripts" / "python.exe"

    def popen_with_our_python(command, **options):
        assert command[0] == python
        assert options["creationflags"] == subprocess.CREATE_NEW_PROCESS_GROUP
        # The fake python.exe is an empty file. Everything else stays as the coach asked.
        return real_popen([sys.executable, *command[1:]], **options)

    def make_folder(program):
        python.parent.mkdir(parents=True)
        python.touch()
        (folder / "mastery").mkdir()
        (folder / "mastery" / "__main__.py").write_text(program)
        monkeypatch.setattr(subprocess, "Popen", popen_with_our_python)
        return folder

    return make_folder


@pytest.fixture
def no_process(monkeypatch):
    """Make the test fail if the coach starts a process."""

    def fail(*arguments, **options):
        pytest.fail("A process was started.")

    monkeypatch.setattr(subprocess, "Popen", fail)


def is_in_use(log_path):
    """Say whether a process still has the log open. Windows does not delete such a file."""
    try:
        log_path.unlink()
    except PermissionError:
        return True
    return False


def wait_until_started(log_path):
    """Wait for the first output. Before that, there may be no second process to stop yet."""
    deadline = time.monotonic() + 5
    while not log_path.read_text():
        assert time.monotonic() < deadline, "The stand-in did not start."
        time.sleep(0.01)


def assert_no_process_left(log_path):
    # In a .venv, python.exe starts a second process, which ends a moment after the first.
    deadline = time.monotonic() + 5
    while is_in_use(log_path):
        assert time.monotonic() < deadline, "The server is still running."
        time.sleep(0.02)


def start_error(api, folder, log_path, on_start=lambda: None):
    """Check that the server does not start, and return the message."""
    with pytest.raises(MasteryError) as caught:
        with mastery_server(api, folder, log_path, on_start):
            pytest.fail("The block ran without a server.")
    return str(caught.value)


def test_starts_a_missing_server_and_stops_it(install, log_path, monkeypatch):
    with socket.socket() as finder:
        finder.bind(("127.0.0.1", 0))
        port = finder.getsockname()[1]
    # The stand-in only finds its port if the process inherits our environment.
    monkeypatch.setenv("STAND_IN_PORT", str(port))
    monkeypatch.setattr(mastery, "MASTERY_URL", f"http://127.0.0.1:{port}")
    api = MasteryApi()

    with mastery_server(api, install(WORKING_SERVER), log_path):
        assert api.is_running() is True
        assert is_in_use(log_path)

    assert "GET /progress" in log_path.read_text()
    assert_no_process_left(log_path)


@pytest.mark.parametrize("error", [ValueError("a bug"), KeyboardInterrupt()])
def test_stops_the_server_after_an_exception(install, log_path, error):
    api = FakeApi(False, False, True)
    with pytest.raises(type(error)):
        with mastery_server(api, install(SILENT_SERVER), log_path):
            wait_until_started(log_path)
            assert is_in_use(log_path)
            raise error
    assert_no_process_left(log_path)


def test_stops_the_server_after_ctrl_c_while_it_starts(install, log_path):
    api = FakeApi(False, KeyboardInterrupt())
    with pytest.raises(KeyboardInterrupt):
        with mastery_server(api, install(SILENT_SERVER), log_path):
            pytest.fail("The block ran without a server.")
    assert_no_process_left(log_path)


def test_no_process_is_left_when_the_block_ends(install, log_path):
    with mastery_server(FakeApi(False, True), install(SILENT_SERVER), log_path):
        wait_until_started(log_path)
    # Checked once, without waiting: the next line of the coach may look at the port again.
    assert not is_in_use(log_path)


@pytest.mark.parametrize("error", [None, ValueError("a bug")])
def test_leaves_a_running_server_alone(no_process, monkeypatch, tmp_path, log_path, error):
    stopped = []
    monkeypatch.setattr(server, "stop_server", stopped.append)
    entered = False
    try:
        with mastery_server(FakeApi(True), tmp_path / "missing", log_path):
            entered = True
            if error:
                raise error
    except ValueError as caught:
        assert caught is error

    assert entered
    assert stopped == []
    assert not log_path.exists()


def test_on_start_is_called_once_just_before_the_process_starts(install, log_path, monkeypatch):
    folder = install(SILENT_SERVER)
    start_process = subprocess.Popen
    events = []

    def note_and_start(*arguments, **options):
        events.append("process")
        return start_process(*arguments, **options)

    monkeypatch.setattr(subprocess, "Popen", note_and_start)
    # The second check fails, so the coach has to ask again. That must not count as a new start.
    api = FakeApi(False, False, True)
    with mastery_server(api, folder, log_path, on_start=lambda: events.append("on_start")):
        wait_until_started(log_path)
    assert events == ["on_start", "process"]
    assert_no_process_left(log_path)


def test_on_start_is_not_called_when_a_server_already_runs(no_process, tmp_path, log_path):
    calls = []
    with mastery_server(FakeApi(True), tmp_path, log_path, on_start=lambda: calls.append(1)):
        pass
    assert calls == []


def test_on_start_is_not_called_when_starting_is_refused(install, tmp_path, log_path):
    calls = []

    def on_start():
        calls.append(1)

    other_program = FakeApi(MasteryError("Another program is using port 8000."))
    start_error(other_program, tmp_path, log_path, on_start)
    start_error(FakeApi(False), tmp_path / "missing", log_path, on_start)
    # The path of the log is a folder, so the log cannot be written.
    start_error(FakeApi(False), install(SILENT_SERVER), tmp_path, on_start)
    assert calls == []


def test_does_not_start_when_another_program_uses_the_port(no_process, tmp_path, log_path):
    api = FakeApi(MasteryError("Another program is using port 8000."))
    assert "8000" in start_error(api, tmp_path, log_path)


def test_missing_folder(no_process, tmp_path, log_path):
    folder = tmp_path / "mastery-api"
    message = start_error(FakeApi(False), folder, log_path)
    assert str(folder / ".venv") in message
    assert f'git clone https://github.com/kene-anyae/mastery-api "{folder}"' in message
    assert r".venv\Scripts\python -m pip install -r requirements.txt" in message


def test_missing_venv(no_process, tmp_path, log_path):
    message = start_error(FakeApi(False), tmp_path, log_path)
    assert str(tmp_path / ".venv") in message
    assert "python -m venv .venv" in message
    # The project is already there, and Git refuses to clone into a folder with files.
    assert "git clone" not in message


def test_server_that_ends_at_once(install, log_path):
    message = start_error(FakeApi(False), install(BROKEN_SERVER), log_path)
    assert str(log_path) in message
    # Not "did not answer within 15 seconds": the coach must notice the end, not wait.
    assert "ended" in message
    assert "The database is broken." in log_path.read_text()
    assert_no_process_left(log_path)


def test_server_that_never_answers(install, log_path, monkeypatch):
    monkeypatch.setattr(server, "START_SECONDS", 0.2)
    message = start_error(FakeApi(False), install(SILENT_SERVER), log_path)
    assert str(log_path) in message
    assert "0.2 seconds" in message
    assert_no_process_left(log_path)


def test_server_that_answers_wrongly(install, log_path, monkeypatch):
    monkeypatch.setattr(server, "START_SECONDS", 0.2)
    api = FakeApi(False, MasteryError("Another program is using port 8000."))
    message = start_error(api, install(SILENT_SERVER), log_path)
    assert str(log_path) in message
    assert "8000" in message
    assert_no_process_left(log_path)


def test_wrong_reply_while_the_server_is_starting(install, log_path):
    api = FakeApi(False, MasteryError("Another program is using port 8000."), True)
    with mastery_server(api, install(SILENT_SERVER), log_path):
        wait_until_started(log_path)
    assert_no_process_left(log_path)


def test_only_the_last_reason_is_reported(install, log_path, monkeypatch):
    monkeypatch.setattr(server, "START_SECONDS", 0.3)
    api = FakeApi(False, MasteryError("Another program is using port 8000."), False)
    message = start_error(api, install(SILENT_SERVER), log_path)
    assert "0.3 seconds" in message
    assert "8000" not in message
    assert_no_process_left(log_path)


def test_python_that_cannot_be_started(tmp_path, log_path):
    # An empty python.exe exists, but Windows cannot run it.
    python = tmp_path / ".venv" / "Scripts" / "python.exe"
    python.parent.mkdir(parents=True)
    python.touch()
    assert str(log_path) in start_error(FakeApi(False), tmp_path, log_path)


def test_log_that_cannot_be_written(install, tmp_path):
    # The path is a folder, so no log file can be created there.
    assert str(tmp_path) in start_error(FakeApi(False), install(SILENT_SERVER), tmp_path)


def test_the_log_is_replaced_at_every_start(install, log_path):
    log_path.write_text("from last time")
    start_error(FakeApi(False), install(BROKEN_SERVER), log_path)
    assert "from last time" not in log_path.read_text()


def test_kills_a_server_that_does_not_stop():
    class StubbornProcess:
        def __init__(self):
            self.calls = []

        def terminate(self):
            self.calls.append("terminate")

        def wait(self, seconds):
            self.calls.append(f"wait {seconds}")
            raise subprocess.TimeoutExpired("mastery", seconds)

        def kill(self):
            self.calls.append("kill")

    process = StubbornProcess()
    stop_server(process)
    assert process.calls == ["terminate", "wait 5", "kill"]
