"""Answers the requests of the page: the security checks, the files, the requests, the errors.

The contract is docs/window/api.md, and the reasons for the checks are in docs/window/design.md.
"""

import json
import secrets
import socket
import traceback
from collections.abc import Callable
from contextlib import suppress
from datetime import date, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from window.data import Data, RequestError
from window.topics import (
    check_notes,
    delete_topic,
    get_home,
    get_theme,
    read_file,
    save_notes,
    save_settings,
)

PROJECT = Path(__file__).parent.parent
PAGE = PROJECT / "window" / "page"

MAX_BODY_BYTES = 4_000_000
MAX_ID = 2**63 - 1  # the largest number that SQLite can save

HEADERS = {
    # The page can load only our own files. So even if text from the notes became a script by
    # mistake, the browser would not run it. Styles in the HTML are allowed: the bars need them.
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data:; font-src 'self'; connect-src 'self'; base-uri 'none'; "
        "form-action 'none'; frame-ancestors 'none'"
    ),
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "no-store",
}

HTML = "text/html; charset=utf-8"
CSS = "text/css; charset=utf-8"
SCRIPT = "text/javascript; charset=utf-8"
FONT = "font/woff2"

# Every file that can be asked for. A path from a request is only looked up here and never opened,
# so no request can reach another file.
FILES = {
    "": (PAGE / "index.html", HTML),
    "style.css": (PAGE / "style.css", CSS),
    "app.js": (PAGE / "app.js", SCRIPT),
    "screens.js": (PAGE / "screens.js", SCRIPT),
    "home.js": (PAGE / "home.js", SCRIPT),
    "notes.js": (PAGE / "notes.js", SCRIPT),
    "settings.js": (PAGE / "settings.js", SCRIPT),
    "basics.js": (PAGE / "basics.js", SCRIPT),
    "requests.js": (PAGE / "requests.js", SCRIPT),
    "theme.js": (PAGE / "theme.js", SCRIPT),
    "coach.ico": (PAGE / "coach.ico", "image/x-icon"),
    "sample.md": (PROJECT / "notes" / "sample.md", "text/markdown; charset=utf-8"),
    "fonts/atkinson-400.woff2": (PAGE / "fonts" / "atkinson-400.woff2", FONT),
    "fonts/atkinson-700.woff2": (PAGE / "fonts" / "atkinson-700.woff2", FONT),
    "fonts/gabarito.woff2": (PAGE / "fonts" / "gabarito.woff2", FONT),
}

# The status for the code of each error. The messages are in data.py.
STATUS = {
    "invalid": 400,
    "notes_invalid": 400,
    "empty_answer": 400,
    "answer_too_long": 400,
    "forbidden": 403,
    "not_found": 404,
    "topic_exists": 409,
    "not_now": 409,
    "too_large": 413,
    "not_saved": 500,
    "internal": 500,
}

# What the page gets to know about Ollama. Later, this comes from the worker.
MODEL = {"state": "ready", "title": None, "text": None, "done": None, "total": None}


class CoachServer(ThreadingHTTPServer):
    """Listens only on this computer, on a free port that Windows chooses."""

    # With Python's usual value, a second program could listen on our port and get our requests.
    allow_reuse_address = False
    # The page loads many files at once. With the usual 5, Windows refuses some of them if the
    # computer is busy. Without one of its scripts, the window stays empty.
    request_queue_size = 64

    def __init__(self, folder: Path, data: Data) -> None:
        """`folder` gets errors.log."""
        super().__init__(("127.0.0.1", 0), Handler)
        self.folder = folder
        self.data = data
        self.host = f"127.0.0.1:{self.server_port}"
        # Only the page knows it, so no other program and no web page can use this server.
        self.secret = secrets.token_urlsafe(32)
        self.url = f"http://{self.host}/{self.secret}/"

    def handle_error(self, request: object, client_address: object) -> None:
        """Do nothing. Our own errors are handled in `Handler.answer`.

        What arrives here is a connection that broke off, for example because the window closed.
        """


class Handler(BaseHTTPRequestHandler):
    """Answers one request. Each one runs in its own thread and has its own connection."""

    server: CoachServer

    def answer(self) -> None:
        try:
            reply = self.find_reply()
        except RequestError as error:
            reply = error_reply(error)
        except ConnectionError:
            raise  # the page is gone, see handle_error()
        except Exception as error:
            log_error(self.server.folder, error)
            reply = error_reply(RequestError("internal"))
        self.send_reply(*reply)
        if reply[0] == STATUS["too_large"]:
            self.throw_away_body()

    do_GET = do_POST = answer

    def find_reply(self) -> tuple[int, str, bytes]:
        """Return the status, the type and the content of the reply."""
        path = self.check_sender()
        body = self.read_body()

        if self.command == "GET" and path in FILES:
            file, content_type = FILES[path]
            content = file.read_bytes()
            if path == "":
                content = content.replace(b"{theme}", get_theme(self.server.data).encode())
            return 200, content_type, content

        function = REQUESTS.get((self.command, path))
        if function is None:
            raise RequestError("not_found")
        return json_reply(200, function(self.server, body))

    def check_sender(self) -> str:
        """Refuse everybody except our own page. Return the path without the secret."""
        # Another name here means that a web page pointed its own address at this computer.
        if self.headers.get("Host") != self.server.host:
            raise RequestError("forbidden")

        # The browser adds the address of the page that asks, always for a POST.
        origin = self.headers.get("Origin")
        if origin is None and self.command == "POST":
            raise RequestError("forbidden")
        if origin is not None and origin != f"http://{self.server.host}":
            raise RequestError("forbidden")

        secret, slash, path = self.path.removeprefix("/").partition("/")
        # Unlike ==, this takes equally long for every wrong secret, so the time tells nothing.
        # It compares bytes, because it refuses text with characters such as "é".
        is_right = secrets.compare_digest(secret.encode(), self.server.secret.encode())
        if not (is_right and slash):
            raise RequestError("not_found")
        return path

    def read_body(self) -> bytes:
        """Return the body. If it is too large, nothing of it is read."""
        if "Transfer-Encoding" in self.headers:  # a body without a length. Our page sends none
            raise RequestError("invalid")
        try:
            length = int(self.headers.get("Content-Length", 0))
        except ValueError:
            raise RequestError("invalid") from None
        if length < 0:  # read() would take this for "everything", without an end
            raise RequestError("invalid")
        if length > MAX_BODY_BYTES:
            raise RequestError("too_large")
        body = self.rfile.read(length)
        if len(body) < length:
            raise ConnectionAbortedError("The page has stopped in the middle of the body.")
        return body

    def throw_away_body(self) -> None:
        """Read a body that is too large in small pieces, until the page closes the connection.

        A browser looks at our reply only when it has sent everything. If we closed the connection
        before that, the page would get no reply at all.
        """
        self.connection.shutdown(socket.SHUT_WR)  # our reply is complete
        while self.rfile.read(65_536):
            pass

    def send_reply(self, status: int, content_type: str, content: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        for name, value in HEADERS.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(content)

    def send_error(self, code: int, message: str | None = None, explain: str | None = None) -> None:
        """Replace the HTML page that Python sends for another method or a broken request."""
        self.send_reply(*error_reply(RequestError("not_found")))

    def log_message(self, format: str, *args: object) -> None:
        """Write nothing. The paths contain the secret."""


def json_reply(status: int, content: dict) -> tuple[int, str, bytes]:
    return status, "application/json; charset=utf-8", json.dumps(content).encode()


def error_reply(error: RequestError) -> tuple[int, str, bytes]:
    content = {"error": {"code": error.code, "message": str(error)}}
    return json_reply(STATUS[error.code], content)


def log_error(folder: Path, error: Exception) -> None:
    """Add a line to errors.log: the time, the type of the error, and the lines of our own code.

    The message of the error is left out, because it can contain notes.
    """
    words = [f"{datetime.now():%Y-%m-%d %H:%M:%S}", type(error).__name__]
    for frame in reversed(traceback.extract_tb(error.__traceback__)):  # the last call comes first
        file = Path(frame.filename)
        if file.parent.name in ("window", "coach"):
            words.append(f"{file.name}:{frame.lineno}")
    # If the disk is full, the student must still get a reply.
    with suppress(OSError), (folder / "errors.log").open("a", encoding="utf-8") as log:
        log.write(" ".join(words) + "\n")


# What a field of a request can be. `type(value) is int` also refuses true, which is a number for
# isinstance().


def is_text(value: object) -> bool:
    return type(value) is str


def is_text_or_null(value: object) -> bool:
    return value is None or is_text(value)


def is_number(value: object) -> bool:
    return type(value) is int


def is_yes_or_no(value: object) -> bool:
    return type(value) is bool


def is_id(value: object) -> bool:
    return is_number(value) and 1 <= value <= MAX_ID


def read_fields(body: bytes, **checks: Callable[[object], bool]) -> dict:
    """Return the JSON object of a request: read_fields(body, topic_id=is_id) is {"topic_id": 1}.

    It must have exactly the named fields, and each value must pass the check of its field.
    """
    try:
        fields = json.loads(body)
    except (ValueError, RecursionError):  # not JSON, or thousands of brackets inside each other
        raise RequestError("invalid") from None
    if type(fields) is not dict or fields.keys() != checks.keys():
        raise RequestError("invalid")
    if not all(is_right(fields[name]) for name, is_right in checks.items()):
        raise RequestError("invalid")
    return fields


# The requests. Each function has the name of its path, gets the body, and returns the reply as a
# dictionary or raises RequestError.


def home(server: CoachServer, body: bytes) -> dict:
    return get_home(server.data, MODEL, date.today())


def settings(server: CoachServer, body: bytes) -> dict:
    fields = read_fields(
        body,
        kind=is_text,
        size=is_number,
        practice=is_yes_or_no,
        reviews=is_yes_or_no,
        theme=is_text,
    )
    return save_settings(server.data, MODEL, date.today(), **fields)


def notes_read(server: CoachServer, body: bytes) -> dict:
    return read_file(body)  # the only body that is not JSON


def notes_check(server: CoachServer, body: bytes) -> dict:
    fields = read_fields(body, text=is_text, source=is_text_or_null)
    return check_notes(server.data, **fields)


def notes_save(server: CoachServer, body: bytes) -> dict:
    fields = read_fields(body, text=is_text, source=is_text_or_null, replace=is_yes_or_no)
    return save_notes(server.data, MODEL, date.today(), **fields)


def topics_delete(server: CoachServer, body: bytes) -> dict:
    fields = read_fields(body, topic_id=is_id)
    return delete_topic(server.data, MODEL, date.today(), **fields)


# Every request that is not for a file.
REQUESTS: dict[tuple[str, str], Callable[[CoachServer, bytes], dict]] = {
    ("GET", "api/home"): home,
    ("POST", "api/settings"): settings,
    ("POST", "api/notes/read"): notes_read,
    ("POST", "api/notes/check"): notes_check,
    ("POST", "api/notes/save"): notes_save,
    ("POST", "api/topics/delete"): topics_delete,
}
