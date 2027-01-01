"""Helpers for several test files of the window."""

import threading
from contextlib import contextmanager

from window.server import CoachServer


@contextmanager
def running_server(folder, theme="late-night"):
    """A real server on a free port. It is stopped at the end of the `with` block."""
    with CoachServer(folder, theme) as server:
        # The usual interval makes each test wait for half a second at its end.
        threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        yield server
        server.shutdown()
