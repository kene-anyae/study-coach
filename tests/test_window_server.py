"""The server of the window: its files, the security checks and the errors."""

import http.client
import json
import re
import socket
from pathlib import Path

import pytest
from window_fakes import running_server

from window import server as server_module
from window.server import MAX_BODY_BYTES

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
    requests["POST", "api/test"] = lambda body: {}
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
    requests["GET", "api/test"] = lambda body: {"text": "ü"}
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
    requests["POST", "api/test"] = lambda body: {"bytes": len(body)}
    status, _, content = ask(server, "POST", "api/test", body=b"x" * MAX_BODY_BYTES)
    assert (status, json.loads(content)) == (200, {"bytes": 4_000_000})


@pytest.mark.parametrize("is_sent", [True, False])
def test_a_body_that_is_too_large(server, requests, is_sent):
    requests["POST", "api/test"] = lambda body: pytest.fail("The body was read.")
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
    def fail(body):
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
    requests["POST", "api/test"] = lambda body: received.append(body) or {}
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
    requests["POST", "api/test"] = lambda body: {}
    assert ask(server, "POST", "api/test", Transfer_Encoding="chunked")[0] == 400


def test_an_error_gets_its_reply_even_if_it_cannot_be_logged(server, requests, tmp_path):
    requests["GET", "api/test"] = lambda body: 1 / 0
    (tmp_path / "errors.log").mkdir()
    assert ask(server, path="api/test")[0] == 500


def test_no_second_program_can_listen_on_our_port(server):
    assert server.server_address[0] == "127.0.0.1"
    with socket.socket() as other:
        other.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        with pytest.raises(OSError):
            other.bind(("127.0.0.1", server.server_port))
