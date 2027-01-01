"""Helpers for several test files of the window."""

import threading
from contextlib import contextmanager

from window.server import CoachServer

# The colors of each theme, from docs/window/design.md, "Colors":
# background, accent, --ink, --soft, --link and --onblue
THEMES = {
    "late-night": ["#12141f", "#6f86ff", "#ffffff", "#d0d0d2", "#a1b0ff", "#000000"],
    "ember": ["#1b1113", "#ff5a4f", "#ffffff", "#c8c6c6", "#ff8c84", "#000000"],
    "pure-black": ["#000000", "#f4f4f4", "#ffffff", "#cccccc", "#f4f4f4", "#111111"],
    "daylight": ["#ffffff", "#1f5eff", "#111111", "#4a4a4a", "#1c4fcf", "#ffffff"],
    "sakura": ["#ffeef2", "#c92a5f", "#111111", "#4a4647", "#9b244c", "#ffffff"],
    "deep-sea": ["#06222b", "#35d0ba", "#ffffff", "#c3cacc", "#35d0ba", "#111111"],
}


@contextmanager
def running_server(folder, theme="late-night"):
    """A real server on a free port. It is stopped at the end of the `with` block."""
    with CoachServer(folder, theme) as server:
        # The usual interval makes each test wait for half a second at its end.
        threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        yield server
        server.shutdown()
