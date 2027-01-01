"""Start and end of Study Coach: python -m window

docs/window/design.md, "Start and end", has the reason for each step.
"""

import os
import signal
import threading
from contextlib import suppress
from pathlib import Path

from window import native
from window.server import CoachServer, log_error

ICON = Path(__file__).parent / "page" / "coach.ico"

MAX_LOG_BYTES = 100_000

# The theme at the start, and its background from window/page/theme.js. The window has this color
# before the page is there, so nothing flashes.
THEME = "late-night"
BACKGROUND = "#12141f"


def main() -> None:
    """Show the window and return when it is closed."""
    folder = data_folder()
    try:
        folder.mkdir(parents=True, exist_ok=True)
        # Windows refuses "\" in the name of an event.
        event = native.claim(r"Local\StudyCoach " + str(folder).replace("\\", "/"))
        if event is None:
            return  # a window is open already, and comes to the front now
        delete_long_log(folder / "errors.log")
        show_window(folder, event)
    except ModuleNotFoundError as error:
        log_error(folder, error)
        native.show_message('A package is missing. Follow "Set it up" in the README again.')
    except Exception as error:
        log_error(folder, error)
        native.show_message(
            "Study Coach could not start. Restart the computer and try again.\n\n"
            f"{type(error).__name__}"
        )


def data_folder() -> Path:
    """Return the folder for everything that is saved. The tests choose their own."""
    chosen = os.environ.get("STUDY_COACH_DATA")
    if chosen:
        return Path(chosen).absolute()
    return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "StudyCoach"


def delete_long_log(path: Path) -> None:
    # It does not matter if it stays, for example because an editor has it open.
    with suppress(OSError):
        if path.stat().st_size > MAX_LOG_BYTES:
            path.unlink()


def show_window(folder: Path, event: int) -> None:
    # Imported here and not at the top, so a second start ends quickly, and main() can show a
    # message if it fails.
    import webview

    server = CoachServer(folder, THEME)
    threading.Thread(target=server.serve_forever, daemon=True).start()

    native.use_own_taskbar_button()
    # The main screen is the one that begins at 0, 0.
    screen = next(screen for screen in webview.screens if (screen.x, screen.y) == (0, 0))
    x, y, width, height = window_place(screen.width, screen.height)
    window = webview.create_window(
        "Study Coach",
        server.url,
        x=x,
        y=y,
        width=width,
        height=height,
        min_size=(380, 480),
        background_color=BACKGROUND,
        text_select=True,
        zoomable=True,
    )
    threading.Thread(target=come_to_front, args=(event, window), daemon=True).start()
    # The private mode would build its folder anew at each start, and that takes time.
    webview.start(icon=str(ICON), private_mode=False, storage_path=str(folder / "webview"))


def window_place(screen_width: int, screen_height: int) -> tuple[int, int, int, int]:
    """Return x, y, width and height: in the middle, and never larger than the screen."""
    width = min(1100, screen_width - 40)
    height = min(800, screen_height - 80)
    # 40 pixels less, because the taskbar is at the bottom.
    return (screen_width - width) // 2, (screen_height - 40 - height) // 2, width, height


def come_to_front(event: int, window) -> None:
    """Bring the window to the front each time Study Coach is started again."""
    window.events.shown.wait()
    handle = window.native.Handle.ToInt64()
    while True:
        native.wait_for(event)
        native.bring_to_front(handle)


if __name__ == "__main__":
    main()
    # Python's usual end can take seconds, because .NET cleans up first. A double click in that
    # time would do nothing. Nothing can be lost here, because everything is saved already.
    os.kill(os.getpid(), signal.SIGTERM)
