"""Answers the requests of the page: the security checks, the files, the requests, the errors.

The contract is docs/window/api.md, and the reasons for the checks are in docs/window/design.md.
"""

import json
import secrets
import socket
import traceback
from collections.abc import Callable
from contextlib import suppress
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PROJECT = Path(__file__).parent.parent
PAGE = PROJECT / "window" / "page"

MAX_BODY_BYTES = 4_000_000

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
    "theme.js": (PAGE / "theme.js", SCRIPT),
    "coach.ico": (PAGE / "coach.ico", "image/x-icon"),
    "sample.md": (PROJECT / "notes" / "sample.md", "text/markdown; charset=utf-8"),
    "fonts/atkinson-400.woff2": (PAGE / "fonts" / "atkinson-400.woff2", FONT),
    "fonts/atkinson-700.woff2": (PAGE / "fonts" / "atkinson-700.woff2", FONT),
    "fonts/gabarito.woff2": (PAGE / "fonts" / "gabarito.woff2", FONT),
}

# Every request that is not for a file: the method, the path and the function that answers it, such
# as ("GET", "api/home"): home. The function gets the body and returns the reply as a dictionary,
# or raises a RequestError.
REQUESTS: dict[tuple[str, str], Callable[[bytes], dict]] = {}

# The status and the message for each code.
ERRORS = {
    "invalid": (
        400,
        "This did not work, and it is not your fault. Close Study Coach and open it again.",
    ),
    "forbidden": (403, "This is not for you."),
    "not_found": (404, "This is not there any more."),
    "too_large": (413, "The notes are too large. Use at most 1,000,000 bytes."),
    "internal": (500, "Something went wrong. What you have answered is saved. Try again."),
}


class RequestError(Exception):
    """A request that gets an error as its reply. `code` is one of ERRORS."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class CoachServer(ThreadingHTTPServer):
    """Listens only on this computer, on a free port that Windows chooses."""

    # With Python's usual value, a second program could listen on our port and get our requests.
    allow_reuse_address = False

    def __init__(self, folder: Path, theme: str) -> None:
        """`folder` gets errors.log. `theme` is the name of the theme that the page starts with."""
        super().__init__(("127.0.0.1", 0), Handler)
        self.folder = folder
        self.theme = theme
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
            reply = error_reply(error.code)
        except ConnectionError:
            raise  # the page is gone, see handle_error()
        except Exception as error:
            log_error(self.server.folder, error)
            reply = error_reply("internal")
        self.send_reply(*reply)
        if reply == error_reply("too_large"):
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
                content = content.replace(b"{theme}", self.server.theme.encode())
            return 200, content_type, content

        function = REQUESTS.get((self.command, path))
        if function is None:
            raise RequestError("not_found")
        return json_reply(200, function(body))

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
        self.send_reply(*error_reply("not_found"))

    def log_message(self, format: str, *args: object) -> None:
        """Write nothing. The paths contain the secret."""


def json_reply(status: int, content: dict) -> tuple[int, str, bytes]:
    return status, "application/json; charset=utf-8", json.dumps(content).encode()


def error_reply(code: str) -> tuple[int, str, bytes]:
    status, message = ERRORS[code]
    return json_reply(status, {"error": {"code": code, "message": message}})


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
