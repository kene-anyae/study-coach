import json
import socket
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs

import httpx
import pytest

from coach import mastery
from coach.errors import MasteryError, NotesError
from coach.mastery import MasteryApi, open_topic
from coach.notes import Notes

NAMES = ["TCP/IP", "C#", "a+b = c?", "100% & more", "%2F", "Zoë 🌱"]

# The replies below are copied from Mastery API's docs/openapi.yaml.
PROGRESS = {
    "topic": "Biology",
    "mastered": False,
    "overall": {"correct": 27, "answered": 29, "score": 93.1},
    "categories": [
        {"name": "Cells", "correct": 19, "answered": 20, "score": 95.0},
        {"name": "Genetics", "correct": 8, "answered": 9, "score": 88.8},
    ],
}
NEW_PROGRESS = {
    "topic": "Biology",
    "mastered": False,
    "overall": {"correct": 0, "answered": 0, "score": None},
    "categories": [
        {"name": "Cells", "correct": 0, "answered": 0, "score": None},
        {"name": "Genetics", "correct": 0, "answered": 0, "score": None},
    ],
}
TOPIC = {"name": "Biology", "categories": ["Cells", "Genetics"]}
ANSWER = {"topic": "Biology", "category": "Cells", "correct": True}


def error_reply(status, code, message):
    return httpx.Response(status, json={"error": {"code": code, "message": message}})


def no_topic_parameter():
    return error_reply(400, "validation_error", "Query parameter 'topic' is required.")


def topic_not_found():
    return error_reply(404, "topic_not_found", "Topic 'Biology' does not exist.")


class FakeServer(httpx.MockTransport):
    """Gives the replies in order and remembers the requests. Raises a reply that is an error.

    One request more than there are replies makes the test fail.
    """

    def __init__(self, *replies):
        super().__init__(self.answer)
        self.replies = list(replies)
        self.requests = []

    def answer(self, request):
        self.requests.append(request)
        assert self.replies, f"Unexpected request: {request.method} {request.url}"
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    def sent(self):
        return [(request.method, request.url.path) for request in self.requests]


def mastery_error_from(function, *arguments):
    """Call the function, check that it raises MasteryError, and return the message."""
    with pytest.raises(MasteryError) as caught:
        function(*arguments)
    return str(caught.value)


# The three requests


@pytest.mark.parametrize("name", NAMES)
def test_get_progress_sends_the_request_in_the_contract(name):
    server = FakeServer(httpx.Response(200, json=PROGRESS))
    assert MasteryApi(server).get_progress(name) == PROGRESS

    [request] = server.requests
    assert request.method == "GET"
    assert str(request.url).startswith("http://127.0.0.1:8000/progress?topic=")
    # parse_qs decodes the address in the same way as Mastery API.
    assert parse_qs(request.url.query.decode("ascii")) == {"topic": [name]}
    assert request.extensions["timeout"]["read"] == 15


def test_get_progress_accepts_a_topic_without_answers():
    server = FakeServer(httpx.Response(200, json=NEW_PROGRESS))
    assert MasteryApi(server).get_progress("Biology") == NEW_PROGRESS


def test_get_progress_returns_none_if_the_topic_does_not_exist():
    assert MasteryApi(FakeServer(topic_not_found())).get_progress("Biology") is None


def test_create_topic_sends_the_request_in_the_contract():
    server = FakeServer(httpx.Response(201, json=TOPIC))
    MasteryApi(server).create_topic("TCP/IP", NAMES)

    [request] = server.requests
    assert (request.method, str(request.url)) == ("POST", "http://127.0.0.1:8000/topics")
    assert request.headers["Content-Type"] == "application/json"
    assert json.loads(request.content) == {"name": "TCP/IP", "categories": NAMES}


@pytest.mark.parametrize("correct", [True, False])
def test_record_answer_sends_the_request_in_the_contract(correct):
    server = FakeServer(httpx.Response(201, json=ANSWER))
    MasteryApi(server).record_answer("TCP/IP", "C#", correct)

    [request] = server.requests
    assert (request.method, str(request.url)) == ("POST", "http://127.0.0.1:8000/answers")
    assert request.headers["Content-Type"] == "application/json"
    body = json.loads(request.content)
    assert body == {"topic": "TCP/IP", "category": "C#", "correct": correct}
    # In Python 1 == True, but Mastery API refuses a 1.
    assert isinstance(body["correct"], bool)


# Failures

CALLS = {
    "get_progress": ("Biology",),
    "create_topic": ("Biology", ["Cells"]),
    "record_answer": ("Biology", "Cells", True),
}


@pytest.mark.parametrize("name", CALLS)
@pytest.mark.parametrize(
    "failure, words",
    [
        (httpx.ConnectError("refused"), "lost"),
        (httpx.ReadError("reset"), "lost"),
        (httpx.RemoteProtocolError("closed without a reply"), "lost"),
        (httpx.ReadTimeout("too slow"), "15 seconds"),
        (error_reply(500, "internal_error", "Something went wrong."), "Something went wrong."),
        (error_reply(400, "validation_error", "Bad name."), "Bad name."),
        (error_reply(404, "not_found", "This path does not exist."), "This path does not exist."),
        (error_reply(409, "topic_exists", "Topic already exists."), "Topic already exists."),
        (error_reply(415, "unsupported_media_type", "Not JSON."), "Not JSON."),
        (httpx.Response(307, headers={"Location": "/elsewhere"}), "307"),
        (httpx.Response(503, text="<html>Busy</html>"), "503"),
        (httpx.Response(500, json=["not", "an", "error"]), "500"),
        (httpx.Response(204), "204"),
    ],
)
def test_a_failed_request_is_reported_and_never_sent_again(name, failure, words):
    server = FakeServer(failure)
    message = mastery_error_from(getattr(MasteryApi(server), name), *CALLS[name])

    assert words in message
    assert "Run the same command" in message
    assert len(server.requests) == 1


def test_record_answer_reports_a_missing_category():
    message = "Topic 'Biology' has no category 'Plants'."
    server = FakeServer(error_reply(404, "category_not_found", message))
    assert message in mastery_error_from(
        MasteryApi(server).record_answer, "Biology", "Plants", True
    )


@pytest.mark.parametrize(
    "reply",
    [
        httpx.Response(200, text="not JSON"),
        httpx.Response(200, json=[]),
        httpx.Response(200, json=TOPIC),
        httpx.Response(200, json=PROGRESS | {"mastered": "yes"}),
        httpx.Response(200, json=PROGRESS | {"categories": [{"name": "Cells"}]}),
    ],
    ids=["not JSON", "a list", "another object", "mastered is text", "category without counts"],
)
def test_get_progress_refuses_a_reply_with_the_wrong_fields(reply):
    message = mastery_error_from(MasteryApi(FakeServer(reply)).get_progress, "Biology")
    assert "Run the same command" in message


# Is it really Mastery API?


def test_is_running_is_true_for_mastery_api():
    server = FakeServer(no_topic_parameter())
    assert MasteryApi(server).is_running() is True

    [request] = server.requests
    assert (request.method, str(request.url)) == ("GET", "http://127.0.0.1:8000/progress")


def test_is_running_is_false_when_the_connection_is_refused():
    assert MasteryApi(FakeServer(httpx.ConnectError("refused"))).is_running() is False


@pytest.mark.parametrize(
    "reply",
    [
        httpx.Response(200, json=PROGRESS),
        httpx.Response(404, text="<html>Not found</html>"),
        httpx.Response(400, text="Bad request"),
        httpx.Response(400, json={"detail": "Bad request"}),
        httpx.Response(400, json={"error": "validation_error"}),
        error_reply(400, "invalid_json", "Request body is not valid JSON."),
        error_reply(422, "validation_error", "Query parameter 'topic' is required."),
        httpx.Response(302, headers={"Location": "/login"}),
        httpx.RemoteProtocolError("this is not HTTP"),
        httpx.ReadError("reset"),
        httpx.ReadTimeout("too slow"),
        httpx.ConnectTimeout("too slow"),
    ],
)
def test_is_running_raises_for_another_program(reply):
    server = FakeServer(reply)
    assert "8000" in mastery_error_from(MasteryApi(server).is_running)
    assert len(server.requests) == 1


@pytest.mark.parametrize("status", [301, 302, 307, 308])
@pytest.mark.parametrize(
    "name, words",
    [
        ("is_running", "Another program is using http://127.0.0.1:8000"),
        ("get_progress", "Run the same command"),
        ("create_topic", "Run the same command"),
        ("record_answer", "Run the same command"),
    ],
)
def test_a_redirect_to_an_address_without_http_is_reported(name, words, status):
    # httpx raises InvalidURL for this address, although it does not follow the redirect.
    server = FakeServer(httpx.Response(status, headers={"Location": "localhost:3000"}))
    call = getattr(MasteryApi(server), name)

    assert words in mastery_error_from(call, *CALLS.get(name, ()))
    assert len(server.requests) == 1


def test_is_running_does_not_wait_for_a_body_that_never_ends():
    def endless_body():
        pytest.fail("The body was read.")
        yield b""

    server = FakeServer(httpx.Response(200, content=endless_body()))
    assert "8000" in mastery_error_from(MasteryApi(server).is_running)


# With a real connection, because the fake server above replaces the part that uses proxies


@pytest.fixture
def local_server(monkeypatch):
    """Run a small server on a free port. It saves nothing and never answers a POST."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = no_topic_parameter().content
            self.send_response(400)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            self.server.posts += 1  # returning without a reply closes the connection

        def log_message(self, *arguments):
            pass  # keep the test output clean

    with HTTPServer(("127.0.0.1", 0), Handler) as server:
        server.posts = 0
        monkeypatch.setattr(mastery, "MASTERY_URL", f"http://127.0.0.1:{server.server_port}")
        threading.Thread(target=server.serve_forever, args=(0.01,)).start()
        yield server
        server.shutdown()


def test_proxy_settings_are_ignored(local_server, monkeypatch):
    # The proxy is a port where nothing listens, so using it could not work.
    with socket.socket() as unused:
        unused.bind(("127.0.0.1", 0))
        proxy = f"http://127.0.0.1:{unused.getsockname()[1]}"
        for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
            monkeypatch.setenv(name, proxy)
        monkeypatch.delenv("NO_PROXY", raising=False)

        assert MasteryApi().is_running() is True


def test_an_answer_is_sent_once_when_the_connection_breaks(local_server):
    message = mastery_error_from(MasteryApi().record_answer, "Biology", "Cells", True)
    assert "lost" in message
    assert local_server.posts == 1


def test_is_running_gives_up_when_nobody_answers(monkeypatch):
    # This program accepts connections and then stays silent.
    with socket.create_server(("127.0.0.1", 0)) as silent:
        monkeypatch.setattr(mastery, "MASTERY_URL", f"http://127.0.0.1:{silent.getsockname()[1]}")
        monkeypatch.setattr(mastery, "TIMEOUT_SECONDS", 0.1)
        assert "Another program" in mastery_error_from(MasteryApi().is_running)


# Opening the topic


def notes_with(*categories, topic="Biology"):
    return Notes(topic, dict.fromkeys(categories, "Some text."), has_intro=False)


def test_open_topic_creates_a_missing_topic():
    server = FakeServer(
        topic_not_found(),
        httpx.Response(201, json=TOPIC),
        httpx.Response(200, json=NEW_PROGRESS),
    )
    result = open_topic(MasteryApi(server), notes_with("Cells", "Genetics"))

    assert result == (NEW_PROGRESS, True)
    assert server.sent() == [("GET", "/progress"), ("POST", "/topics"), ("GET", "/progress")]
    assert json.loads(server.requests[1].content) == TOPIC


@pytest.mark.parametrize(
    "categories",
    [
        ("Cells", "Genetics"),
        ("Genetics", "Cells"),
        ("CELLS", "genetics"),
        ("  Cells ", "Genetics\t"),
    ],
    ids=["same", "other order", "other case", "other spacing"],
)
def test_open_topic_continues_with_the_same_categories(categories):
    server = FakeServer(httpx.Response(200, json=PROGRESS))
    result = open_topic(MasteryApi(server), notes_with(*categories, topic="biology"))

    assert result == (PROGRESS, False)
    assert server.sent() == [("GET", "/progress")]


def test_open_topic_compares_letters_like_mastery_api():
    # casefold() turns "ß" into "ss". lower() does not.
    categories = [{"name": "STRASSE", "correct": 0, "answered": 0, "score": None}]
    server = FakeServer(httpx.Response(200, json=NEW_PROGRESS | {"categories": categories}))
    assert open_topic(MasteryApi(server), notes_with("Straße"))[1] is False


def test_open_topic_explains_different_categories_and_changes_nothing():
    server = FakeServer(httpx.Response(200, json=PROGRESS))
    with pytest.raises(NotesError) as caught:
        open_topic(MasteryApi(server), notes_with("Cells", "Plants", topic="biology"))

    assert str(caught.value) == (
        'The headings in your notes do not match the topic "Biology" in Mastery API.\n'
        "  Only in your notes: Plants\n"
        "  Only in the topic:  Genetics\n"
        "A topic cannot be changed after it is created. You can either\n"
        "  - change the ## headings back, or\n"
        "  - give the notes a new # heading. That starts a new topic from zero."
    )
    assert server.sent() == [("GET", "/progress")]


@pytest.mark.parametrize(
    "categories, only_in_notes, only_in_topic",
    [
        (("Cells",), "(none)", "Genetics"),
        (("Cells", "Genetics", "Plants", "Animals"), "Plants, Animals", "(none)"),
    ],
)
def test_open_topic_names_every_difference(categories, only_in_notes, only_in_topic):
    server = FakeServer(httpx.Response(200, json=PROGRESS))
    with pytest.raises(NotesError) as caught:
        open_topic(MasteryApi(server), notes_with(*categories))

    lines = str(caught.value).splitlines()
    assert lines[1] == f"  Only in your notes: {only_in_notes}"
    assert lines[2] == f"  Only in the topic:  {only_in_topic}"


def test_open_topic_stops_if_the_topic_cannot_be_created():
    server = FakeServer(
        topic_not_found(), error_reply(500, "internal_error", "Something went wrong.")
    )
    message = mastery_error_from(open_topic, MasteryApi(server), notes_with("Cells"))
    assert "Something went wrong." in message


def test_open_topic_stops_if_the_new_topic_is_gone():
    server = FakeServer(topic_not_found(), httpx.Response(201, json=TOPIC), topic_not_found())
    message = mastery_error_from(open_topic, MasteryApi(server), notes_with("Cells"))
    assert "Run the same command" in message
