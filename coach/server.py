"""Starts Mastery API if it is not running yet, and stops it again at the end."""

import subprocess
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from coach.errors import MasteryError
from coach.mastery import MasteryApi

REPOSITORY = "https://github.com/kene-anyae/mastery-api"

START_SECONDS = 15
STOP_SECONDS = 5
PAUSE_SECONDS = 0.1


@contextmanager
def mastery_server(
    api: MasteryApi, folder: Path, log_path: Path, on_start: Callable[[], None] = lambda: None
) -> Iterator[None]:
    """Make sure that Mastery API runs inside the `with` block.

    `folder` is the mastery-api project. What the server prints goes to `log_path`.
    `on_start` is called just before a server is started, but not if one runs already.
    """
    if api.is_running():
        # Someone else started it, so we must not stop it.
        yield
        return

    process = start_server(folder, log_path, on_start)
    # "finally" also runs after an error or Ctrl+C, so the server never stays behind.
    try:
        wait_until_running(api, process, log_path)
        yield
    finally:
        stop_server(process)


def start_server(folder: Path, log_path: Path, on_start: Callable[[], None]) -> subprocess.Popen:
    """Start Mastery API with the Python from its own .venv."""
    python = folder / ".venv" / "Scripts" / "python.exe"
    if not python.is_file():
        raise MasteryError(install_help(folder, python))

    try:
        # The server gets its own handle to the log, so we can close ours at once.
        with log_path.open("wb") as log:
            # Only now, because a missing .venv or a log that cannot be written stops us earlier.
            on_start()
            return subprocess.Popen(
                [python, "-m", "mastery"],
                cwd=folder,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                # Otherwise Ctrl+C would stop the server before the coach has finished with it.
                creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
            )
    except OSError as error:
        raise did_not_start(f"{error}.", log_path) from error


def wait_until_running(api: MasteryApi, process: subprocess.Popen, log_path: Path) -> None:
    """Return when the server answers. Raise MasteryError if it ends first or takes too long."""
    deadline = time.monotonic() + START_SECONDS
    while process.poll() is None:
        reason = f"It did not answer within {START_SECONDS} seconds."
        try:
            if api.is_running():
                return
        except MasteryError as error:
            # A server that is still starting can send a wrong reply, so this is not the end yet.
            reason = str(error)

        if time.monotonic() > deadline:
            raise did_not_start(reason, log_path)
        time.sleep(PAUSE_SECONDS)

    raise did_not_start("It ended before it could answer.", log_path)


def stop_server(process: subprocess.Popen) -> None:
    process.terminate()
    try:
        process.wait(STOP_SECONDS)
    except subprocess.TimeoutExpired:
        process.kill()

    # The python.exe of a .venv only starts the real Python, as a second process. Windows ends
    # that one too, but a few milliseconds later, and until then it still holds the port.
    time.sleep(PAUSE_SECONDS)


def did_not_start(reason: str, log_path: Path) -> MasteryError:
    return MasteryError(f"Mastery API did not start. {reason}\nIts own messages are in {log_path}")


def install_help(folder: Path, python: Path) -> str:
    """Say what is missing, and which commands install it."""
    commands = [
        f'cd "{folder}"',
        "python -m venv .venv",
        r".venv\Scripts\python -m pip install -r requirements.txt",
    ]
    if not folder.is_dir():
        commands.insert(0, f'git clone {REPOSITORY} "{folder}"')

    lines = [f"Mastery API is not installed. This file is missing: {python}"]
    lines.append("To install it, run these commands in PowerShell:")
    lines += [f"  {command}" for command in commands]
    return "\n".join(lines)
