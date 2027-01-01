"""Start and end of Study Coach: python -m window

docs/window/design.md, "Start and end", has the reason for each step.
"""

import os
import signal
import threading
from contextlib import closing, suppress
from datetime import datetime
from importlib.util import find_spec
from pathlib import Path

from window import native
from window.data import Data, DataFileError, put_aside
from window.server import CoachServer, log_error
from window.topics import THEMES, get_theme
from window.worker import Worker, make_local_model

ICON = Path(__file__).parent / "page" / "coach.ico"

MAX_LOG_BYTES = 100_000

# What the window imports from requirements.txt. pip installs what a package needs before the package
# itself, so if these are there, everything is.
PACKAGES = ["webview", "httpx", "ollama", "pydantic", "langchain_core", "langchain_ollama"]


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
        check_packages()
        data = open_data(folder / "study.sqlite")
        if data is None:
            return
        # At the end, the worker is closed first. Otherwise it would save a question into a closed
        # database. Closing the data waits for a save that is under way.
        with closing(data), closing(Worker(data, make_local_model, folder)) as worker:
            worker.start()
            show_window(folder, event, data, worker)
    except DataFileError as error:
        log_error(folder, error)
        native.show_message(str(error))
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


def check_packages() -> None:
    """Raise ModuleNotFoundError if one is missing, for example because pip was interrupted.

    The worker imports most of them, when the window is open already. There, nobody would see the
    error. They are not imported here, because that takes 1 to 2 seconds.
    """
    for name in PACKAGES:
        if find_spec(name) is None:
            raise ModuleNotFoundError(f"No module named '{name}'")


def open_data(path: Path) -> Data | None:
    """Return the saved data, or None if they are damaged and the student wants to keep them."""
    try:
        return Data(path)
    except DataFileError as error:
        if error.problem != "damaged":
            raise
        if not native.ask(str(error)):
            return None
    put_aside(path, datetime.now())
    return Data(path)


def show_window(folder: Path, event: int, data: Data, worker: Worker) -> None:
    # Imported here and not at the top, so a second start ends quickly, and main() can show a
    # message if it fails.
    import webview

    server = CoachServer(folder, data, worker)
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
        background_color=THEMES[get_theme(data)],  # so nothing flashes before the page is there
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
