"""The server of the window: its files, the security checks and the errors."""

import http.client
import json
import re
import socket
from contextlib import closing
from pathlib import Path

import pytest
from window_fakes import MODEL, FakeModel, make_notes, read, reply_to, running_server

from coach.errors import ModelError
from window import server as server_module
from window.data import MESSAGES
from window.server import MAX_BODY_BYTES, CoachServer

PROJECT = Path(__file__).parent.parent
PAGE = PROJECT / "window" / "page"

# From docs/window/design.md, "Security and privacy".
HEADERS = {
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; font-src 'self'; connect-src 'self'; base-uri 'none'; "
        "form-action 'none'; frame-ancestors 'none'"
    ),
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "no-store",
}


@pytest.fixture
def server(tmp_path):
    with running_server(tmp_path) as server:
        yield server


@pytest.fixture
def requests(monkeypatch):
    """The list of requests, without what the test adds after its end."""
    monkeypatch.setattr(server_module, "REQUESTS", {})
    return server_module.REQUESTS


def ask(server, method="GET", path="", body=None, whole_path=None, **headers):
    """Send a request as the page does, except for what the test changes. None leaves a header out."""
    own_address = f"127.0.0.1:{server.server_port}"
    all_headers = {"Host": own_address}
    if method == "POST":
        all_headers["Origin"] = f"http://{own_address}"
    all_headers |= {name.replace("_", "-"): value for name, value in headers.items()}

    connection = http.client.HTTPConnection("127.0.0.1", server.server_port, timeout=10)
    try:
        url = whole_path if whole_path is not None else f"/{server.secret}/{path}"
        connection.putrequest(method, url, skip_host=True, skip_accept_encoding=True)
        if body is not None and "Content-Length" not in all_headers:
            all_headers["Content-Length"] = len(body)
        for name, value in all_headers.items():
            if value is not None:
                connection.putheader(name, value)
        connection.endheaders(body)
        reply = connection.getresponse()
        return reply.status, dict(reply.getheaders()), reply.read()
    finally:
        connection.close()


def assert_error(reply, status, code, message):
    assert reply[0] == status
    assert reply[1]["Content-Type"] == "application/json; charset=utf-8"
    assert json.loads(reply[2]) == {"error": {"code": code, "message": message}}


def assert_forbidden(reply):
    assert_error(reply, 403, "forbidden", "This is not for you.")


def assert_not_found(reply):
    assert_error(reply, 404, "not_found", "This is not there any more.")


@pytest.mark.parametrize(
    "path, file, content_type",
    [
        ("style.css", PAGE / "style.css", "text/css; charset=utf-8"),
        ("app.js", PAGE / "app.js", "text/javascript; charset=utf-8"),
        ("screens.js", PAGE / "screens.js", "text/javascript; charset=utf-8"),
        ("home.js", PAGE / "home.js", "text/javascript; charset=utf-8"),
        ("study.js", PAGE / "study.js", "text/javascript; charset=utf-8"),
        ("run.js", PAGE / "run.js", "text/javascript; charset=utf-8"),
        ("model.js", PAGE / "model.js", "text/javascript; charset=utf-8"),
        ("notes.js", PAGE / "notes.js", "text/javascript; charset=utf-8"),
        ("settings.js", PAGE / "settings.js", "text/javascript; charset=utf-8"),
        ("basics.js", PAGE / "basics.js", "text/javascript; charset=utf-8"),
        ("requests.js", PAGE / "requests.js", "text/javascript; charset=utf-8"),
        ("theme.js", PAGE / "theme.js", "text/javascript; charset=utf-8"),
        ("coach.ico", PAGE / "coach.ico", "image/x-icon"),
        ("sample.md", PROJECT / "notes" / "sample.md", "text/markdown; charset=utf-8"),
        ("fonts/atkinson-400.woff2", PAGE / "fonts" / "atkinson-400.woff2", "font/woff2"),
        ("fonts/atkinson-700.woff2", PAGE / "fonts" / "atkinson-700.woff2", "font/woff2"),
        ("fonts/gabarito.woff2", PAGE / "fonts" / "gabarito.woff2", "font/woff2"),
    ],
)
def test_files(server, path, file, content_type):
    status, headers, content = ask(server, path=path)
    assert (status, headers["Content-Type"]) == (200, content_type)
    assert content == file.read_bytes()


def test_the_address_itself_is_the_page_with_the_name_of_the_theme(tmp_path):
    with running_server(tmp_path, theme="deep-sea") as server:
        status, headers, content = ask(server)
    assert (status, headers["Content-Type"]) == (200, "text/html; charset=utf-8")
    assert b'<html lang="en" data-theme="deep-sea">' in content
    assert b"{theme}" not in content


def test_the_icon_has_all_four_sizes():
    content = (PAGE / "coach.ico").read_bytes()
    count = content[4]
    # One entry has 16 bytes, and its first one is the width. 0 means 256.
    assert [content[6 + 16 * i] for i in range(count)] == [16, 32, 48, 0]


def test_no_file_is_refused_if_the_program_is_busy(tmp_path):
    """The page loads many files at once. Without one of its scripts, the window stays empty."""
    with CoachServer(tmp_path, data=None, worker=None) as server:  # it does not answer yet
        address = ("127.0.0.1", server.server_port)
        for _ in range(20):
            with closing(socket.create_connection(address, timeout=10)):
                pass


@pytest.mark.parametrize("font", ["atkinson", "gabarito"])
def test_the_license_of_each_font_is_there(font):
    assert "SIL OPEN FONT LICENSE Version 1.1" in (PAGE / "fonts" / f"{font}-OFL.txt").read_text()


@pytest.mark.parametrize(
    "host",
    [None, "", "127.0.0.1", "127.0.0.1:1", "localhost:{port}", "evil.example:{port}"],
)
def test_wrong_host(server, host):
    host = host and host.format(port=server.server_port)
    assert_forbidden(ask(server, Host=host))


@pytest.mark.parametrize(
    "origin",
    ["null", "", "https://127.0.0.1:{port}", "http://localhost:{port}", "http://evil.example"],
)
@pytest.mark.parametrize("method", ["GET", "POST"])
def test_wrong_origin(server, method, origin):
    origin = origin.format(port=server.server_port)
    assert_forbidden(ask(server, method, Origin=origin))


def test_origin_is_needed_only_for_a_post(server, requests):
    requests["POST", "api/test"] = lambda server, body: {}
    assert_forbidden(ask(server, "POST", "api/test", Origin=None))
    assert ask(server, "POST", "api/test")[0] == 200
    assert ask(server, "GET", Origin=None)[0] == 200
    assert ask(server, "GET", Origin=f"http://127.0.0.1:{server.server_port}")[0] == 200


@pytest.mark.parametrize(
    "path", ["/", "/favicon.ico", "//", "/wrong/", "/{secret}", "/{secret}x/", "/x{secret}/"]
)
def test_wrong_secret(server, path):
    assert_not_found(ask(server, whole_path=path.format(secret=server.secret)))


def test_a_secret_with_a_character_that_is_not_ascii(server):
    # http.client refuses to send this.
    request = f"GET /é/ HTTP/1.1\r\nHost: 127.0.0.1:{server.server_port}\r\n\r\n"
    with socket.create_connection(("127.0.0.1", server.server_port), timeout=10) as connection:
        connection.sendall(request.encode("latin-1"))
        assert connection.recv(1000).startswith(b"HTTP/1.0 404 ")


def test_the_secret_is_long_and_always_new(tmp_path):
    with running_server(tmp_path) as one, running_server(tmp_path) as two:
        assert len(one.secret) == 43
        assert one.secret != two.secret


@pytest.mark.parametrize(
    "path",
    [
        "index.html",
        "api/unknown",
        "STYLE.CSS",
        "style.css?a=1",
        "fonts/",
        "fonts/atkinson-OFL.txt",
        "../server.py",
        "%2e%2e/server.py",
        "..\\server.py",
        "C:/Windows/win.ini",
    ],
)
def test_unknown_path(server, path):
    assert_not_found(ask(server, path=path))


def test_a_file_cannot_be_posted(server):
    assert_not_found(ask(server, "POST", "style.css", body=b"x"))


@pytest.mark.parametrize("method", ["PUT", "DELETE", "OPTIONS", "NONSENSE"])
def test_unknown_method(server, method):
    status, headers, content = ask(server, method)
    assert_not_found((status, headers, content))
    assert HEADERS.items() <= headers.items()


def test_every_reply_has_the_headers(server, requests):
    requests["GET", "api/test"] = lambda server, body: {"text": "ü"}
    replies = [
        ask(server),
        ask(server, path="style.css"),
        ask(server, path="api/test"),
        ask(server, path="unknown"),
        ask(server, Host="evil.example"),
        ask(server, "POST", "api/test", body=b"x" * (MAX_BODY_BYTES + 1)),
    ]
    assert [status for status, _, _ in replies] == [200, 200, 200, 404, 403, 413]
    for _, headers, _ in replies:
        assert HEADERS.items() <= headers.items()


def test_the_largest_body(server, requests):
    requests["POST", "api/test"] = lambda server, body: {"bytes": len(body)}
    status, _, content = ask(server, "POST", "api/test", body=b"x" * MAX_BODY_BYTES)
    assert (status, json.loads(content)) == (200, {"bytes": 4_000_000})


@pytest.mark.parametrize("is_sent", [True, False])
def test_a_body_that_is_too_large(server, requests, is_sent):
    requests["POST", "api/test"] = lambda server, body: pytest.fail("The body was read.")
    body = b"x" * 4_000_001 if is_sent else None
    reply = ask(server, "POST", "api/test", body, Content_Length="4000001")
    message = "The notes are too large. Use at most 1,000,000 bytes."
    assert_error(reply, 413, "too_large", message)


@pytest.mark.parametrize("length", ["abc", "-1"])
def test_a_length_that_makes_no_sense(server, length):
    message = "This did not work, and it is not your fault. Close Study Coach and open it again."
    assert_error(ask(server, "POST", "x", Content_Length=length), 400, "invalid", message)


def test_the_checks_come_in_their_order(server):
    """Who does not belong here learns nothing about the next check."""
    too_large = {"Content_Length": "4000001"}
    assert_forbidden(ask(server, "POST", whole_path="/wrong/", Host="evil.example", **too_large))
    assert_forbidden(ask(server, "POST", whole_path="/wrong/", Origin="null", **too_large))
    assert_not_found(ask(server, "POST", whole_path="/wrong/", **too_large))
    assert ask(server, "POST", "unknown", **too_large)[0] == 413


def test_an_error_in_our_code(server, requests, tmp_path):
    def fail(server, body):
        raise ValueError("The Calvin cycle happens in the stroma.")

    requests["GET", "api/test"] = fail
    message = "Something went wrong. What you have answered is saved. Try again."
    assert_error(ask(server, path="api/test"), 500, "internal", message)

    log = (tmp_path / "errors.log").read_text()
    # The function of this test is not our own code, so only the lines of server.py are there.
    line = r"\d{4}-\d\d-\d\d \d\d:\d\d:\d\d ValueError server\.py:\d+ server\.py:\d+\n"
    assert re.fullmatch(line, log)


def test_a_body_that_stops_in_the_middle_does_nothing(server, requests, tmp_path):
    received = []
    requests["POST", "api/test"] = lambda server, body: received.append(body) or {}
    with socket.create_connection(server.server_address, timeout=10) as page:
        own_address = f"127.0.0.1:{server.server_port}"
        page.sendall(
            f"POST /{server.secret}/api/test HTTP/1.1\r\nHost: {own_address}\r\n"
            f"Origin: http://{own_address}\r\nContent-Length: 1000\r\n\r\nabc".encode()
        )
        page.shutdown(socket.SHUT_WR)
        assert page.recv(1000) == b""
    assert received == []
    assert not (tmp_path / "errors.log").exists()


def test_a_body_without_a_length_is_refused(server, requests):
    requests["POST", "api/test"] = lambda server, body: {}
    assert ask(server, "POST", "api/test", Transfer_Encoding="chunked")[0] == 400


def test_an_error_gets_its_reply_even_if_it_cannot_be_logged(server, requests, tmp_path):
    requests["GET", "api/test"] = lambda server, body: 1 / 0
    (tmp_path / "errors.log").mkdir()
    assert ask(server, path="api/test")[0] == 500


def test_no_second_program_can_listen_on_our_port(server):
    assert server.server_address[0] == "127.0.0.1"
    with socket.socket() as other:
        other.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        with pytest.raises(OSError):
            other.bind(("127.0.0.1", server.server_port))


# The requests. What they do in detail is tested with the functions in topics.py.

INVALID = "This did not work, and it is not your fault. Close Study Coach and open it again."
SETTINGS = {"kind": "mix", "size": 10, "practice": True, "reviews": True, "theme": "late-night"}
NOTES = {"text": make_notes(Cells=3), "source": "biology.md"}


def post(server, path, fields):
    """Send a JSON object, and return the status and the reply."""
    status, _, content = ask(server, "POST", path, json.dumps(fields).encode())
    return status, json.loads(content)


def get_home(server):
    status, _, content = ask(server, path="api/home")
    assert status == 200
    return json.loads(content)


def test_home_at_the_first_start(server):
    assert get_home(server) == {
        "settings": SETTINGS, "model": MODEL, "current_part": None, "topics": []
    }


def test_settings_twice(server):
    new = {"kind": "typed", "size": 15, "practice": False, "reviews": False, "theme": "deep-sea"}
    for _ in range(2):
        status, home = post(server, "api/settings", new)
        assert (status, home["settings"]) == (200, new)
    assert get_home(server)["settings"] == new
    assert b'data-theme="deep-sea"' in ask(server)[2]  # the next time the page is loaded


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16"])
def test_read_a_file(server, encoding):
    body = "# Größe\r\n".encode(encoding)
    status, _, content = ask(server, "POST", "api/notes/read", body)
    assert (status, json.loads(content)) == (200, {"text": "# Größe\r\n"})


@pytest.mark.parametrize(
    "body, message",
    [
        (b"\xff\x00", "This is not UTF-8 or UTF-16 text. Save the notes as plain text in UTF-8."),
        (b"a\x00b", "This is not UTF-8 or UTF-16 text. Save the notes as plain text in UTF-8."),
        (b"x" * 1_000_001, "The notes are too large. Use at most 1,000,000 bytes."),
        (b"", "This file is empty."),
        (b" \r\n\t\r\n", "This file is empty."),
        ("\n".encode("utf-8-sig"), "This file is empty."),
        ("".encode("utf-16"), "This file is empty."),
    ],
)
def test_a_file_that_cannot_be_read(server, body, message):
    assert_error(ask(server, "POST", "api/notes/read", body), 400, "notes_invalid", message)


def test_the_largest_file(server):
    status, _, content = ask(server, "POST", "api/notes/read", b"x" * 1_000_000)
    assert (status, len(json.loads(content)["text"])) == (200, 1_000_000)


def test_check_save_and_replace_notes(server):
    found = {
        "topic": "Biology",
        "has_title": True,
        "has_intro": False,
        "parts": [{"name": "Cells", "facts": 3}],
        "replaces": None,
    }
    assert post(server, "api/notes/check", NOTES) == (200, found)
    assert get_home(server)["topics"] == []

    status, home = post(server, "api/notes/save", NOTES | {"replace": False})
    assert status == 200
    assert home == get_home(server)
    assert [topic["name"] for topic in home["topics"]] == ["Biology"]

    # The same request again, as after a double click.
    error = {"code": "topic_exists", "message": "You already have notes for this topic."}
    assert post(server, "api/notes/save", NOTES | {"replace": False}) == (409, {"error": error})
    assert get_home(server) == home

    new = {"text": make_notes(Plants=3), "source": None}
    replaces = {"topic_id": 1, "name": "Biology", "removed": ["Cells"], "restarts": []}
    assert post(server, "api/notes/check", new)[1]["replaces"] == replaces
    for _ in range(2):
        status, home = post(server, "api/notes/save", new | {"replace": True})
        assert status == 200
        assert [part["name"] for part in home["topics"][0]["parts"]] == ["Plants"]


@pytest.mark.parametrize("path, more", [("check", {}), ("save", {"replace": True})])
def test_notes_that_cannot_be_used(server, path, more):
    message = "There is no part yet. Each part starts with a line like this: ## Cells"
    fields = {"text": "# Biology", "source": None} | more
    error = {"code": "notes_invalid", "message": message}
    assert post(server, f"api/notes/{path}", fields) == (400, {"error": error})


def test_delete_a_topic_twice(server):
    post(server, "api/notes/save", NOTES | {"replace": False})
    for _ in range(2):
        status, home = post(server, "api/topics/delete", {"topic_id": 1})
        assert (status, home["topics"]) == (200, [])
    assert post(server, "api/topics/delete", {"topic_id": 2**63 - 1})[0] == 200


@pytest.mark.parametrize(
    "path, right, wrong",
    [
        ("settings", SETTINGS, {"kind": "essay"}),
        ("settings", SETTINGS, {"kind": ["mix"]}),
        ("settings", SETTINGS, {"kind": None}),
        ("settings", SETTINGS, {"size": 7}),
        ("settings", SETTINGS, {"size": "10"}),
        ("settings", SETTINGS, {"size": True}),
        ("settings", SETTINGS, {"size": 10.0}),
        ("settings", SETTINGS, {"practice": 1}),
        ("settings", SETTINGS, {"reviews": None}),
        ("settings", SETTINGS, {"theme": "Ember"}),
        ("settings", SETTINGS, {"theme": ["ember"]}),
        ("settings", SETTINGS, {"more": 1}),
        ("notes/check", NOTES, {"text": None}),
        ("notes/check", NOTES, {"text": ["# A"]}),
        ("notes/check", NOTES, {"source": False}),
        ("notes/check", NOTES, {"replace": False}),
        ("notes/save", NOTES | {"replace": False}, {"replace": "false"}),
        ("notes/save", NOTES | {"replace": False}, {"replace": 0}),
        ("notes/save", NOTES | {"replace": False}, {"replace": None}),
        ("notes/save", NOTES | {"replace": False}, {"text": 1}),
        ("topics/delete", {"topic_id": 1}, {"topic_id": True}),
        ("topics/delete", {"topic_id": 1}, {"topic_id": "1"}),
        ("topics/delete", {"topic_id": 1}, {"topic_id": 1.0}),
        ("topics/delete", {"topic_id": 1}, {"topic_id": 0}),
        ("topics/delete", {"topic_id": 1}, {"topic_id": 2**63}),
    ],
)
def test_a_wrong_field_changes_nothing(server, path, right, wrong):
    post(server, "api/notes/save", {"text": "# A\n## B\n- One fact here.", "source": None,
                                    "replace": False})
    before = get_home(server)
    error = {"error": {"code": "invalid", "message": INVALID}}
    assert post(server, f"api/{path}", right | wrong) == (400, error)

    [name] = wrong
    if name in right:
        without = {key: value for key, value in right.items() if key != name}
        assert post(server, f"api/{path}", without) == (400, error)
    assert get_home(server) == before


@pytest.mark.parametrize(
    "body",
    [b"", b"{", b"null", b"[]", b'["topic_id"]', b'"topic_id"', b"\xff", b"1", b"[" * 1_000_000],
)
def test_a_body_that_is_not_a_json_object(server, body, tmp_path):
    assert_error(ask(server, "POST", "api/topics/delete", body), 400, "invalid", INVALID)
    assert not (tmp_path / "errors.log").exists()


def test_a_request_while_the_disk_is_full(server):
    with server.data.transaction() as connection:
        connection.execute(
            "CREATE TRIGGER full BEFORE INSERT ON facts BEGIN SELECT RAISE(ABORT, 'full'); END"
        )
    status, reply = post(server, "api/notes/save", NOTES | {"replace": False})
    message = "This could not be saved. Your disk may be full. Make some room and try again."
    assert (status, reply) == (500, {"error": {"code": "not_saved", "message": message}})
    assert read(server.data, "SELECT * FROM topics") == []


# A run and the model. What they do in detail is tested with study.py and worker.py.


def get(server, path):
    status, _, content = ask(server, path=path)
    assert status == 200
    return json.loads(content)


def add_part(server):
    """Save notes with one part of 11 facts. Return its id."""
    home = post(server, "api/notes/save", NOTES | {"text": make_notes(Cells=11), "replace": False})
    return home[1]["topics"][0]["parts"][0]["id"]


def let_worker_finish(server):
    while server.worker.step() == 0:
        pass


def start(server, type="round", **settings):
    """Start a run whose questions are all written. Return the first one."""
    post(server, "api/settings", SETTINGS | settings)
    assert post(server, "api/start", {"part_id": add_part(server), "type": type})[0] == 200
    let_worker_finish(server)
    return get(server, "api/study")["run"]["question"]


def test_a_whole_round(server):
    part_id = add_part(server)
    assert get(server, "api/study")["stage"] == "none"

    status, study = post(server, "api/open", {"part_id": part_id})
    assert (status, study["stage"], study["part"]["name"]) == (200, "notes", "Cells")
    status, study = post(server, "api/start", {"part_id": part_id, "type": "round"})
    assert (status, study["stage"], study["run"]["waiting"]) == (200, "question", "question")

    kinds = []
    while study["stage"] == "question":
        let_worker_finish(server)
        question = get(server, "api/study")["run"]["question"]
        kinds.append(question["kind"])
        status, study = post(
            server, "api/answer", {"question_id": question["id"]} | reply_to(question)
        )
        assert status == 200
        if question["kind"] == "typed":
            assert study["run"]["waiting"] == "grade"
            let_worker_finish(server)
        graded = get(server, "api/study")["run"]["question"]
        assert (graded["state"], graded["correct"]) == ("graded", True)
        status, study = post(server, "api/next", {"question_id": question["id"]})
        assert status == 200

    assert kinds == ["choice"] * 5 + ["typed"] * 5
    assert (study["result"]["right"], study["result"]["passed"]) == (10, True)
    [topic] = get_home(server)["topics"]
    assert topic["parts"][0]["mastered"]


def test_undo_and_i_do_not_know(server):
    question = {"question_id": start(server)["id"]}
    for _ in range(2):  # the second time there is nothing to do
        study = post(server, "api/answer", question | {"dont_know": True})[1]
        assert (study["run"]["question"]["dont_know"], study["run"]["marks"][0]) == (True, "wrong")
    for _ in range(2):
        study = post(server, "api/undo", question)[1]
        assert study["run"]["question"]["state"] == "open"


def test_the_student_changes_a_grade(server):
    question = {"question_id": start(server, kind="typed")["id"]}
    post(server, "api/answer", question | {"text": "something else"})
    let_worker_finish(server)
    assert get(server, "api/study")["run"]["marks"][0] == "wrong"
    for correct, mark in [(True, "right"), (True, "right"), (False, "wrong")]:
        status, study = post(server, "api/grade", question | {"correct": correct})
        assert (status, study["run"]["marks"][0]) == (200, mark)


def test_an_answer_with_half_a_smiley_is_no_error(server, tmp_path):
    question = {"question_id": start(server, kind="typed")["id"]}
    status, study = post(server, "api/answer", question | {"text": "a \ud83d b"})
    assert (status, study["run"]["waiting"]) == (200, "grade")
    assert not (tmp_path / "errors.log").exists()


@pytest.mark.parametrize(
    "path, fields, status, code",
    [
        ("open", {"part_id": 99}, 404, "not_found"),
        ("start", {"part_id": 99, "type": "round"}, 404, "not_found"),
        ("start", {"part_id": 1, "type": "exam"}, 400, "invalid"),
        ("answer", {"question_id": 99, "option": 1}, 404, "not_found"),
        ("answer", {"question_id": 1, "option": 4}, 400, "invalid"),
        ("answer", {"question_id": 1, "text": "right"}, 400, "invalid"),
        ("answer", {"question_id": 1, "dont_know": False}, 400, "invalid"),
        ("answer", {"question_id": 2, "option": 1}, 409, "not_now"),
        ("undo", {"question_id": 2}, 409, "not_now"),
        ("grade", {"question_id": 1, "correct": True}, 409, "not_now"),
        ("next", {"question_id": 1}, 409, "not_now"),
    ],
)
def test_what_a_run_refuses(server, path, fields, status, code):
    start(server)
    before = get(server, "api/study")
    reply = post(server, f"api/{path}", fields)
    assert (reply[0], reply[1]["error"]["code"]) == (status, code)
    assert get(server, "api/study") == before


@pytest.mark.parametrize("text, code", [(" \n ", "empty_answer"), ("a" * 2001, "answer_too_long")])
def test_an_answer_that_is_empty_or_too_long(server, text, code):
    question = {"question_id": start(server, kind="typed")["id"]}
    reply = post(server, "api/answer", question | {"text": text})
    assert (reply[0], reply[1]["error"]["code"]) == (400, code)


@pytest.mark.parametrize(
    "path, right, wrong",
    [
        ("open", {"part_id": 1}, {"part_id": "1"}),
        ("start", {"part_id": 1, "type": "round"}, {"type": None}),
        ("start", {"part_id": 1, "type": "round"}, {"part_id": True}),
        ("answer", {"question_id": 1}, {}),  # no answer at all
        ("answer", {"question_id": 1, "option": 1}, {"text": "right"}),  # two of them
        ("answer", {"question_id": 1, "option": 1}, {"option": True}),
        ("answer", {"question_id": 1, "option": 1}, {"option": None}),
        ("answer", {"question_id": 1, "option": 1}, {"question_id": 2**63}),
        ("answer", {"question_id": 1, "option": 1}, {"more": 1}),
        ("answer", {"question_id": 1, "dont_know": True}, {"dont_know": 1}),
        ("undo", {"question_id": 1}, {"question_id": 1.0}),
        ("grade", {"question_id": 1, "correct": True}, {"correct": "true"}),
        ("next", {"question_id": 1}, {"question_id": None}),
        ("model/check", {}, {"more": 1}),
        ("model/download", {}, {"more": 1}),
        ("model/stop", {}, {"more": 1}),
    ],
)
def test_a_wrong_field_in_a_run_changes_nothing(server, path, right, wrong):
    start(server)
    before = get(server, "api/study")
    reply = post(server, f"api/{path}", right | wrong)
    assert reply == (400, {"error": {"code": "invalid", "message": INVALID}})
    assert get(server, "api/study") == before


@pytest.mark.parametrize(
    "path, fields",
    [
        ("settings", SETTINGS),
        ("notes/save", NOTES | {"replace": True}),
        ("open", {"part_id": 1}),
        ("start", {"part_id": 1, "type": "round"}),
        ("answer", {"question_id": 1, "dont_know": True}),
        ("next", {"question_id": 1}),
        ("model/check", {}),
    ],
)
def test_these_requests_wake_the_worker(server, monkeypatch, path, fields):
    """Otherwise the student would wait for up to 5 seconds more."""
    question = {"question_id": start(server)["id"]}
    if path == "next":
        post(server, "api/answer", question | {"dont_know": True})
    woken = []
    monkeypatch.setattr(server.worker, "wake", lambda: woken.append(path))
    assert post(server, f"api/{path}", fields)[0] == 200
    assert woken == [path]


def test_the_page_is_told_that_no_good_question_was_found(tmp_path):
    model = FakeModel()
    with running_server(tmp_path, model=model) as server:
        model.bad_questions = 3
        post(server, "api/start", {"part_id": add_part(server), "type": "round"})
        let_worker_finish(server)
        assert get(server, "api/study")["run"]["stuck"]

        assert post(server, "api/model/check", {}) == (200, MODEL)  # "Try again"
        let_worker_finish(server)
        run = get(server, "api/study")["run"]
        assert (run["stuck"], run["waiting"]) == (False, None)


def test_the_next_question_can_be_one_that_will_not_come(tmp_path):
    model = FakeModel()
    with running_server(tmp_path, model=model) as server:
        post(server, "api/start", {"part_id": add_part(server), "type": "round"})
        server.worker.step()
        model.bad_questions = 3
        let_worker_finish(server)
        question = {"question_id": get(server, "api/study")["run"]["question"]["id"]}
        _, study = post(server, "api/answer", question | {"dont_know": True})
        assert study["run"]["stuck"] is False  # there is a question on the screen
        _, study = post(server, "api/next", question)
        assert (study["run"]["waiting"], study["run"]["stuck"]) == ("question", True)


def test_the_model_is_downloaded(tmp_path):
    model = FakeModel()
    model.problems["check"] = ModelError("", "missing")
    with running_server(tmp_path, model=model) as server:
        assert get(server, "api/model")["state"] == "missing"
        for _ in range(2):  # the second time there is nothing to do
            status, shown = post(server, "api/model/download", {})
            assert (status, shown["state"], shown["done"]) == (200, "downloading", 0)
        for _ in range(2):
            status, shown = post(server, "api/model/stop", {})
            assert (status, shown["state"]) == (200, "missing")

        post(server, "api/model/download", {})
        let_worker_finish(server)
        assert get(server, "api/model") == MODEL
        assert get_home(server)["model"] == MODEL


def test_every_error_has_a_status_and_a_message():
    with_a_message = set(MESSAGES) | {"notes_invalid"}  # this one brings its own
    assert set(server_module.STATUS) == with_a_message
