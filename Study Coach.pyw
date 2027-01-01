"""Double click: starts the window of Study Coach, without a terminal."""

import subprocess
from pathlib import Path

from window.native import show_message

PROJECT = Path(__file__).parent
PYTHON = PROJECT / ".venv" / "Scripts" / "pythonw.exe"

try:
    subprocess.Popen([PYTHON, "-m", "window"], cwd=PROJECT)
except OSError:  # this Python is missing or damaged
    show_message('Study Coach is not set up yet. Follow "Set it up" in the README.')
