"""Acceptance tests for ticket 2: talk to Mastery API and start it when needed.

They use coach.mastery and coach.server from outside, over real connections on free ports and
with real processes. The number in each test name is the acceptance criterion in the ticket.
Expected results come from docs/design.md and from Mastery API's docs/openapi.yaml.
"""

import ctypes
import json
import os
import socket
import subprocess
import sys
import threading
import time
import venv
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from coach import mastery, server
from coach.errors import MasteryError, NotesError
from coach.mastery import MasteryApi, open_topic
from coach.notes import Notes
from coach.server import mastery_server

STRANGE_NAMES = [
    "TCP/IP",
    "C#",
    "%2F",
    "100%25",
    "a?b=c&topic=d",
    "a+b  c",
    "..",
    "../../x",
    "\\ \" ' ;",
    "{0} {topic}",
    "日本語",
    "e\u0301 is not \u00e9",
    "\U0001f600" * 100,
    "x" * 100,
]


# Stand-ins


class StandInApi(ThreadingHTTPServer):
    """Follows Mastery API's contract, but keeps everything in memory."""

    def __init__(self):
        super().__init__(("127.0.0.1", 0), StandInHandler)
        self.requests = []  # (method, path without the query)
        self.topics = {}

    def progress(self, topic):
        categories = [
            {"name": name, "correct": sum(answers), "answered": len(answers), "score": None}
            for name, answers in topic["categories"].items()
        ]
        overall = {"correct": 0, "answered": 0, "score": None}
        return {
            "topic": topic["name"],
            "mastered": False,
            "overall": overall,
            "categories": categories,
        }


class StandInHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlsplit(self.path)
        self.server.requests.append(("GET", url.path))
        names = parse_qs(url.query, keep_blank_values=True).get("topic")
        if url.path != "/progress" or not names:
            return self.reply_error(400, "validation_error")
        topic = self.server.topics.get(names[0].strip().casefold())
        if topic is None:
            return self.reply_error(404, "topic_not_found")
        self.reply(200, self.server.progress(topic))

    def do_POST(self):
        self.server.requests.append(("POST", self.path))
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.headers["Content-Type"] != "application/json":
            return self.reply_error(415, "unsupported_media_type")
        if self.path == "/topics" and set(body) == {"name", "categories"}:
            key = body["name"].strip().casefold()
            if key in self.server.topics:
                return self.reply_error(409, "topic_exists")
            categories = {name: [] for name in body["categories"]}
            self.server.topics[key] = {"name": body["name"], "categories": categories}
            return self.reply(201, body)
        if self.path == "/answers" and set(body) == {"topic", "category", "correct"}:
            topic = self.server.topics[body["topic"].strip().casefold()]
            topic["categories"][body["category"]].append(body["correct"])
            return self.reply(201, body)
        self.reply_error(400, "validation_error")

    def reply_error(self, status, code):
        self.reply(status, {"error": {"code": code, "message": f"The API says {code}."}})

    def reply(self, status, body):
        content = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def log_message(self, *arguments):
        pass  # keep the test output clean


CLOSE = b""  # end the connection without a reply
SILENT = None  # keep the connection open and never reply


class RawServer:
    """Records requests and answers with fixed bytes, so it can break the rules of HTTP."""

    def __init__(self, *replies):
        self.replies = list(replies)
        self.requests = []  # the first line of each
        self.socket = socket.create_server(("127.0.0.1", 0))
        self.server_port = self.socket.getsockname()[1]
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        while True:
            try:
                connection, _ = self.socket.accept()
            except OSError:
                return  # the test is over
            with connection, connection.makefile("rb") as stream:
                try:
                    while self.answer_one(connection, stream):
                        pass
                except OSError:
                    pass  # the client gave up

    def answer_one(self, connection, stream):
        """Answer one request. Return True if the connection stays open for another."""
        first_line = stream.readline()
        if not first_line:
            return False
        length = 0
        while (line := stream.readline()) not in (b"\r\n", b""):
            if line.lower().startswith(b"content-length:"):
                length = int(line.split(b":")[1])
        stream.read(length)
        self.requests.append(first_line.decode().strip())

        reply = self.replies.pop(0) if self.replies else CLOSE
        if reply is SILENT:
            stream.read(1)  # returns when the client leaves
            return False
        connection.sendall(reply)
        return bool(self.replies)


def use(monkeypatch, stand_in):
    monkeypatch.setattr(mastery, "MASTERY_URL", f"http://127.0.0.1:{stand_in.server_port}")


@pytest.fixture
def stand_in_api(monkeypatch):
    with StandInApi() as api:
        threading.Thread(target=api.serve_forever, args=(0.01,), daemon=True).start()
        use(monkeypatch, api)
        yield api
        api.shutdown()


@pytest.fixture
def raw_server(monkeypatch):
    """Return a function that starts a RawServer and points the client at it."""
    started = []

    def start(*replies):
        started.append(RawServer(*replies))
        use(monkeypatch, started[-1])
        return started[-1]

    yield start
    for raw in started:
        raw.socket.close()


def notes_with(*categories, topic="Biology"):
    return Notes(topic=topic, sections=dict.fromkeys(categories, "Some text."), has_intro=False)


# Criterion 1: exactly the requests in the contract, names unchanged


@pytest.mark.parametrize("name", STRANGE_NAMES, ids=ascii)
def test_criterion_1_strange_topic_and_category_names_arrive_unchanged(stand_in_api, name):
    api = MasteryApi()
    api.create_topic(name, [name, "Other"])
    api.record_answer(name, name, True)
    api.record_answer(name, name, False)
    progress = api.get_progress(name)

    assert progress["topic"] == name
    assert progress["categories"] == [
        {"name": name, "correct": 1, "answered": 2, "score": None},
        {"name": "Other", "correct": 0, "answered": 0, "score": None},
    ]
    assert stand_in_api.requests == [
        ("POST", "/topics"),
        ("POST", "/answers"),
        ("POST", "/answers"),
        ("GET", "/progress"),
    ]


# Criterion 2: nothing that changes data is sent twice, and every failure is a MasteryError

CHANGES = {
    "create_topic": ("Biology", ["Cells"]),
    "record_answer": ("Biology", "Cells", True),
}


@pytest.mark.parametrize("call", CHANGES)
@pytest.mark.parametrize(
    "reply",
    [
        CLOSE,
        SILENT,
        b"HTTP/1.1 201 Created\r\nContent-Length: 50\r\n\r\n{",
        b"HTTP/1.1 201 Cre",
        b"this is not HTTP\r\n\r\n",
        b"HTTP/1.1 307 Moved\r\nLocation: /topics\r\nContent-Length: 0\r\n\r\n",
        b"HTTP/1.1 503 Busy\r\nRetry-After: 0\r\nContent-Length: 0\r\n\r\n",
        b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\n{}",
    ],
    ids=[
        "closed",
        "silent",
        "cut-in-body",
        "cut-in-headers",
        "not-http",
        "redirect",
        "busy",
        "not-201",
    ],
)
def test_criterion_2_a_change_that_fails_is_sent_once(raw_server, monkeypatch, call, reply):
    monkeypatch.setattr(mastery, "TIMEOUT_SECONDS", 0.2)
    raw = raw_server(reply)
    with pytest.raises(MasteryError, match="Run the same command"):
        getattr(MasteryApi(), call)(*CHANGES[call])
    assert len(raw.requests) == 1


def test_criterion_2_a_kept_connection_that_breaks_does_not_repeat_the_answer(raw_server):
    # The first reply keeps the connection open. The second request then gets no reply.
    not_found = b'{"error": {"code": "topic_not_found", "message": "No."}}'
    head = b"HTTP/1.1 404 Not Found\r\nContent-Length: %d\r\n\r\n" % len(not_found)
    raw = raw_server(head + not_found, CLOSE)
    api = MasteryApi()
    assert api.get_progress("Biology") is None
    with pytest.raises(MasteryError, match="Run the same command"):
        api.record_answer("Biology", "Cells", True)
    assert raw.requests == ["GET /progress?topic=Biology HTTP/1.1", "POST /answers HTTP/1.1"]


def test_criterion_2_open_topic_creates_once_when_the_reply_is_lost(raw_server):
    not_found = b'{"error": {"code": "topic_not_found", "message": "No."}}'
    head = b"HTTP/1.1 404 Not Found\r\nContent-Length: %d\r\n\r\n" % len(not_found)
    raw = raw_server(head + not_found, CLOSE)
    with pytest.raises(MasteryError, match="Run the same command"):
        open_topic(MasteryApi(), notes_with("Cells"))
    assert [line.split()[0] for line in raw.requests] == ["GET", "POST"]


def test_criterion_2_the_message_of_the_api_is_shown(stand_in_api):
    api = MasteryApi()
    api.create_topic("Biology", ["Cells"])
    with pytest.raises(MasteryError, match="The API says topic_exists.") as caught:
        api.create_topic("BIOLOGY", ["Cells"])
    assert "Run the same command" in str(caught.value)
    assert caught.value.exit_code == 6


GOOD_PROGRESS = {
    "topic": "Biology",
    "mastered": False,
    "overall": {"correct": 0, "answered": 0, "score": None},
    "categories": [{"name": "Cells", "correct": 0, "answered": 0, "score": None}],
}


@pytest.mark.parametrize(
    "body",
    [
        "",
        "<html>",
        "null",
        "[]",
        "{}",
        '"text"',
        "[" * 100_000,
        json.dumps(GOOD_PROGRESS | {"mastered": "true"}),
        json.dumps(GOOD_PROGRESS | {"mastered": 1}),
        json.dumps(GOOD_PROGRESS | {"overall": None}),
        json.dumps(GOOD_PROGRESS | {"categories": [{"name": "Cells"}]}),
        json.dumps({key: GOOD_PROGRESS[key] for key in ("topic", "overall", "categories")}),
    ],
    ids=lambda body: body[:20] or "empty",
)
def test_criterion_2_progress_with_wrong_fields_is_an_error(body):
    transport = httpx.MockTransport(lambda request: httpx.Response(200, text=body))
    with pytest.raises(MasteryError, match="Run the same command"):
        MasteryApi(transport).get_progress("Biology")


@pytest.mark.parametrize("name", ["x" * 70_000, "a\ud800"], ids=["70000-characters", "surrogate"])
@pytest.mark.parametrize("call", ["get_progress", "create_topic"])
def test_criterion_2_a_name_that_cannot_be_sent_is_a_mastery_error(call, name):
    # "coach/mastery.py: every failure raises MasteryError" (Signatures). load_notes never
    # returns such a name.
    refuse = httpx.MockTransport(lambda request: httpx.Response(400))
    arguments = (name,) if call == "get_progress" else (name, ["Cells"])
    with pytest.raises(MasteryError):
        getattr(MasteryApi(refuse), call)(*arguments)


# Criterion 3: is it really Mastery API?


def test_criterion_3_true_for_mastery_api(stand_in_api):
    assert MasteryApi().is_running() is True
    assert stand_in_api.requests == [("GET", "/progress")]


@pytest.mark.parametrize(
    "reply",
    [
        CLOSE,
        SILENT,
        b"220 mail.example ESMTP\r\n",
        b"HTTP/1.0 404 File not found\r\nContent-Type: text/html\r\n\r\n<html></html>",
        b"HTTP/1.1 302 Found\r\nLocation: /progress\r\nContent-Length: 0\r\n\r\n",
        b"HTTP/1.1 400 Bad Request\r\nContent-Length: 2\r\n\r\n[]",
        b'HTTP/1.1 200 OK\r\n\r\n{"error": {"code": "validation_error", "message": "No."}}',
        b'HTTP/1.1 400 Bad\r\n\r\n{"error": {"code": "bad_request", "message": "No."}}',
    ],
    ids=["closed", "silent", "mail", "files", "redirect", "400-list", "200-code", "other-code"],
)
def test_criterion_3_raises_for_another_program(raw_server, monkeypatch, reply):
    monkeypatch.setattr(mastery, "TIMEOUT_SECONDS", 0.2)
    raw = raw_server(reply)
    with pytest.raises(MasteryError, match=str(raw.server_port)):
        MasteryApi().is_running()


def test_criterion_3_the_message_names_port_8000():
    transport = httpx.MockTransport(lambda request: httpx.Response(404))
    with pytest.raises(MasteryError, match="8000"):
        MasteryApi(transport).is_running()


# Criterion 4: opening the topic


def test_criterion_4_creates_a_missing_topic(stand_in_api):
    progress, is_new = open_topic(MasteryApi(), notes_with("TCP/IP", "C#", topic="Net %2F"))
    assert is_new is True
    assert progress["topic"] == "Net %2F"
    assert [category["name"] for category in progress["categories"]] == ["TCP/IP", "C#"]
    assert stand_in_api.requests == [
        ("GET", "/progress"),
        ("POST", "/topics"),
        ("GET", "/progress"),
    ]


@pytest.mark.parametrize(
    "categories",
    [("Straße", "Cells"), ("Cells", "Straße"), ("CELLS", "STRASSE"), ("  cells ", "\tstraße")],
    ids=["same", "order", "case", "spacing"],
)
def test_criterion_4_accepts_the_same_categories(stand_in_api, categories):
    api = MasteryApi()
    api.create_topic("Biology", ["Straße", "Cells"])
    api.record_answer("Biology", "Cells", True)
    stand_in_api.requests.clear()

    progress, is_new = open_topic(api, notes_with(*categories, topic="bioLOGY"))
    assert is_new is False
    # Existing results, and the names as first created
    assert progress["topic"] == "Biology"
    assert [(c["name"], c["answered"]) for c in progress["categories"]] == [
        ("Straße", 0),
        ("Cells", 1),
    ]
    assert stand_in_api.requests == [("GET", "/progress")]


@pytest.mark.parametrize(
    "categories, only_in_notes, only_in_topic",
    [
        (("Cells", "Plants"), "Plants", "Genetics"),
        (("Cells",), "(none)", "Genetics"),
        (("Cells", "Genetics", "Plants", "C#"), "Plants, C#", "(none)"),
    ],
)
def test_criterion_4_different_categories_change_nothing(
    stand_in_api, categories, only_in_notes, only_in_topic
):
    api = MasteryApi()
    api.create_topic("Biology", ["Cells", "Genetics"])
    stand_in_api.requests.clear()

    with pytest.raises(NotesError) as caught:
        open_topic(api, notes_with(*categories, topic="biology"))
    assert str(caught.value) == (
        'The headings in your notes do not match the topic "Biology" in Mastery API.\n'
        f"  Only in your notes: {only_in_notes}\n"
        f"  Only in the topic:  {only_in_topic}\n"
        "A topic cannot be changed after it is created. You can either\n"
        "  - change the ## headings back, or\n"
        "  - give the notes a new # heading. That starts a new topic from zero."
    )
    assert caught.value.exit_code == 3
    assert stand_in_api.requests == [("GET", "/progress")]


# Criteria 5 and 6: a mastery-api folder with a real .venv and a stand-in program

PROGRAM_START = """
import os, socket, threading, time

# A failing test must not leave this process behind.
safety = threading.Timer(40, os._exit, [1])
safety.daemon = True
safety.start()
address = ("127.0.0.1", int(os.environ["QA_PORT"]))

def serve(*first_replies):
    replies = list(first_replies)
    listener = socket.create_server(address)
    while True:
        connection = listener.accept()[0]
        with connection:
            request = connection.recv(10000)
            if request:
                print(request.decode().splitlines()[0], flush=True)
                connection.sendall(replies.pop(0) if replies else MASTERY_API)

MASTERY_API = (
    b"HTTP/1.1 400 Bad Request\\r\\nConnection: close\\r\\n\\r\\n"
    b'{"error": {"code": "validation_error", "message": "No topic."}}'
)
BUSY = b"HTTP/1.1 503 Busy\\r\\nConnection: close\\r\\n\\r\\n"
"""
WORKS = "serve()"
BUSY_AT_FIRST = "serve(BUSY)"
ENDS_AT_FIRST_REQUEST = """
listener = socket.create_server(address)
while True:
    if listener.accept()[0].recv(1):
        os._exit(3)
"""
NEVER_LISTENS = "time.sleep(40)"
NEVER_REPLIES = "listener = socket.create_server(address); time.sleep(40)"


class QuickTransport(httpx.HTTPTransport):
    """A real connection, but a closed port is noticed at once. Windows needs 2 seconds."""

    def handle_request(self, request):
        try:
            socket.create_connection((request.url.host, request.url.port), 0.1).close()
        except OSError as error:
            raise httpx.ConnectError("refused", request=request) from error
        return super().handle_request(request)


@pytest.fixture
def port(monkeypatch):
    with socket.socket() as finder:
        finder.bind(("127.0.0.1", 0))
        number = finder.getsockname()[1]
    monkeypatch.setattr(mastery, "MASTERY_URL", f"http://127.0.0.1:{number}")
    monkeypatch.setenv("QA_PORT", str(number))
    return number


@pytest.fixture
def install(port, tmp_path):
    """Return a function that makes a mastery-api folder with the given program."""

    def make_folder(program):
        folder = tmp_path / "mastery api é"
        venv.create(folder / ".venv", with_pip=False)
        (folder / "mastery").mkdir()
        (folder / "mastery" / "__main__.py").write_text(PROGRAM_START + program)
        return folder

    return make_folder


@pytest.fixture
def log(tmp_path):
    return tmp_path / "mastery-api.log"


def assert_nothing_left(log):
    """Windows does not delete a file that a process still writes to."""
    deadline = time.monotonic() + 3
    while True:
        try:
            log.unlink(missing_ok=True)
            return
        except PermissionError:
            assert time.monotonic() < deadline, "The server is still running."
            time.sleep(0.02)


def start_error(folder, log):
    """Check that the server does not start, and return the message."""
    with pytest.raises(MasteryError) as caught:
        with mastery_server(MasteryApi(QuickTransport()), folder, log):
            pytest.fail("The block ran without a server.")
    return str(caught.value)


def test_criterion_5_starts_waits_and_stops(install, log):
    api = MasteryApi(QuickTransport())
    with mastery_server(api, install(WORKS), log):
        assert api.is_running() is True
    assert "GET /progress" in log.read_text()
    assert_nothing_left(log)
    assert api.is_running() is False


def test_criterion_5_stops_after_an_exception(install, log):
    error = ValueError("a bug")
    with pytest.raises(ValueError) as caught:
        with mastery_server(MasteryApi(QuickTransport()), install(WORKS), log):
            raise error
    assert caught.value is error
    assert_nothing_left(log)


def press_ctrl_c(folder, log):
    """Runs in a process with its own hidden console, see the next test."""
    mastery.MASTERY_URL = f"http://127.0.0.1:{os.environ['QA_PORT']}"
    api = MasteryApi(QuickTransport())
    kernel32 = ctypes.windll.kernel32
    kernel32.SetConsoleCtrlHandler(None, False)  # the parent may have switched Ctrl+C off
    try:
        with mastery_server(api, Path(folder), Path(log)):
            try:
                kernel32.GenerateConsoleCtrlEvent(0, 0)  # Ctrl+C for everything in the console
                time.sleep(10)
            except KeyboardInterrupt:
                time.sleep(0.3)  # time for the server to stop, if it got the Ctrl+C too
                print("inside:", api.is_running())
                raise
    except KeyboardInterrupt:
        print("after:", api.is_running())


def test_criterion_5_ctrl_c_stops_the_server_only_at_the_end(install, log):
    code = "import sys, test_acceptance_mastery as t; t.press_ctrl_c(*sys.argv[1:])"
    here = Path(__file__).parent
    result = subprocess.run(
        [sys.executable, "-c", code, install(WORKS), log],
        env=os.environ | {"PYTHONPATH": os.pathsep.join([str(here), str(here.parent)])},
        creationflags=subprocess.CREATE_NO_WINDOW,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.stdout.splitlines() == ["inside: True", "after: False"], result.stderr
    assert_nothing_left(log)


@pytest.mark.parametrize("error", [None, ValueError("a bug")], ids=["normal", "bug"])
def test_criterion_5_leaves_a_running_server_alone(stand_in_api, tmp_path, log, error):
    api = MasteryApi()
    try:
        with mastery_server(api, tmp_path / "missing", log):
            if error:
                raise error
    except ValueError as caught:
        assert caught is error
    assert api.is_running() is True
    assert not log.exists()


def test_criterion_5_repeats_the_check_until_it_succeeds(install, log):
    # "The coach repeats the check until it succeeds. It gives up after 15 seconds, or as soon as
    # the process ends." One wrong reply is neither.
    with mastery_server(MasteryApi(QuickTransport()), install(BUSY_AT_FIRST), log):
        pass
    assert_nothing_left(log)


@pytest.mark.parametrize("has_folder", [False, True], ids=["no-folder", "no-venv"])
def test_criterion_6_not_installed(port, tmp_path, log, has_folder):
    folder = tmp_path / "mastery-api"
    if has_folder:
        folder.mkdir()
    message = start_error(folder, log)
    assert str(folder) in message
    assert "python -m venv .venv" in message
    assert r".venv\Scripts\python -m pip install -r requirements.txt" in message


def test_criterion_6_server_that_ends_at_once(install, log):
    # The wrong folder: it has a .venv, but Python finds no Mastery API in it.
    folder = install("")
    (folder / "mastery" / "__main__.py").unlink()
    assert str(log) in start_error(folder, log)
    assert "mastery" in log.read_text()  # Python says what it could not run
    assert_nothing_left(log)


def test_criterion_6_server_that_ends_at_the_first_request(install, log):
    assert str(log) in start_error(install(ENDS_AT_FIRST_REQUEST), log)
    assert_nothing_left(log)


def test_criterion_6_server_that_never_listens(install, log, monkeypatch):
    monkeypatch.setattr(server, "START_SECONDS", 0.3)
    assert str(log) in start_error(install(NEVER_LISTENS), log)
    assert_nothing_left(log)


def test_criterion_6_server_that_never_replies_is_given_up_in_time(install, log, monkeypatch):
    # "It gives up after 15 seconds", also when one check alone could take 15 seconds more.
    monkeypatch.setattr(server, "START_SECONDS", 0.8)
    monkeypatch.setattr(mastery, "TIMEOUT_SECONDS", 2)
    folder = install(NEVER_REPLIES)
    started = time.monotonic()
    assert str(log) in start_error(folder, log)
    assert_nothing_left(log)
    assert time.monotonic() - started < 1.9


@pytest.mark.parametrize("problem", ["missing-folder", "read-only"])
def test_criterion_6_log_that_cannot_be_written(install, tmp_path, problem):
    log = tmp_path / "missing" / "mastery-api.log"
    if problem == "read-only":
        log = tmp_path / "read-only.log"
        log.touch()
        log.chmod(0o400)
    assert str(log) in start_error(install(WORKS), log)
    assert MasteryApi(QuickTransport()).is_running() is False


# Criterion 7: proxy settings


@pytest.mark.parametrize("scheme", ["http", "socks5"])
def test_criterion_7_proxy_settings_are_ignored(stand_in_api, monkeypatch, scheme):
    proxy = RawServer(CLOSE)
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
        monkeypatch.setenv(name, f"{scheme}://127.0.0.1:{proxy.server_port}")
    monkeypatch.delenv("NO_PROXY", raising=False)

    api = MasteryApi()
    assert api.is_running() is True
    open_topic(api, notes_with("Cells"))
    api.record_answer("Biology", "Cells", True)
    proxy.socket.close()
    assert proxy.requests == []
    assert len(stand_in_api.requests) == 5
