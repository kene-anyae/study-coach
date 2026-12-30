"""Tests of the project itself: error codes, settings, and the files Git must ignore."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

from coach.errors import (
    CoachError,
    ExerciseError,
    MasteryError,
    ModelError,
    NotesError,
    SessionError,
)

PROJECT = Path(__file__).parent.parent

# Every name that can switch LangSmith tracing on. The last one is from old LangChain versions.
TRACING_NAMES = [
    "LANGSMITH_TRACING_V2",
    "LANGCHAIN_TRACING_V2",
    "LANGSMITH_TRACING",
    "LANGCHAIN_TRACING",
    "LANGCHAIN_HANDLER",
]

# CallbackManager.configure() is what LangChain calls at the start of every run.
CHECK_TRACING = """
import coach
from langchain_core.callbacks import CallbackManager
from langsmith.utils import tracing_is_enabled
print(tracing_is_enabled(), CallbackManager.configure().handlers)
"""

# Each of these stops "import ollama" with an error, except the last, which does no harm there.
WRONG_SETTINGS = {
    "OLLAMA_HOST": "http://localhost:abc",
    "OLLAMA_API_KEY": "schlüssel",
    "HTTP_PROXY": "socks5://127.0.0.1:1080",
    "HTTPS_PROXY": "socks5://127.0.0.1:1080",
    "ALL_PROXY": "socks5://127.0.0.1:1080",
    "NO_PROXY": "fd00::/8",
    "SSLKEYLOGFILE": "C:/missing/keys.log",
    "SSL_CERT_FILE": "C:/missing.pem",
    "SSL_CERT_DIR": "C:/missing",
}

# Python asks Windows for a proxy if the environment has no proxy settings. This program acts as
# if the student had a SOCKS proxy there, which also stops "import ollama" with an error.
CHECK_SETTINGS = """
import os, urllib.request
proxy = "socks4://127.0.0.1:1080"
urllib.request.getproxies_registry = lambda: {"http": proxy, "https": proxy}
import coach.model
print(os.environ["NO_PROXY"])
for name in ["OLLAMA_HOST", "OLLAMA_API_KEY", "SSLKEYLOGFILE", "SSL_CERT_FILE", "SSL_CERT_DIR"]:
    print(os.environ.get(name))
"""


@pytest.mark.parametrize(
    "error_class, exit_code",
    [
        (NotesError, 3),
        (ExerciseError, 4),
        (ModelError, 5),
        (MasteryError, 6),
        (SessionError, 7),
    ],
)
def test_each_error_has_its_exit_code(error_class, exit_code):
    error = error_class("What went wrong")
    assert isinstance(error, CoachError)
    assert error.exit_code == exit_code
    assert str(error) == "What went wrong"


def test_importing_coach_switches_tracing_off():
    # A new process, because the setting only counts if it is made before LangChain is imported.
    result = subprocess.run(
        [sys.executable, "-c", CHECK_TRACING],
        cwd=PROJECT,
        env=os.environ | dict.fromkeys(TRACING_NAMES, "true"),
        capture_output=True,
        text=True,
    )
    assert result.stdout.strip() == "False []", result.stderr


@pytest.mark.parametrize(
    "settings",
    [
        WRONG_SETTINGS,
        {"NO_PROXY": "fd00::/8"},
        # Python ignores empty proxy settings, so only the one from Windows is left.
        {"HTTP_PROXY": "", "HTTPS_PROXY": "", "ALL_PROXY": "", "NO_PROXY": ""},
    ],
    ids=["all wrong", "wrong NO_PROXY", "proxy from Windows"],
)
def test_wrong_network_settings_do_not_stop_the_import(settings):
    # A new process, because this one has already imported coach.model.
    result = subprocess.run(
        [sys.executable, "-c", CHECK_SETTINGS],
        cwd=PROJECT,
        env=os.environ | settings,
        capture_output=True,
        text=True,
    )
    assert result.stdout.split() == ["*"] + ["None"] * 5, result.stderr


@pytest.mark.parametrize(
    "path, is_ignored",
    [
        ("notes/my-notes.md", True),
        ("sessions.sqlite", True),
        ("sessions.sqlite-journal", True),
        ("mastery-api.log", True),
        ("notes/sample.md", False),
    ],
)
def test_private_files_are_ignored_by_git(path, is_ignored):
    # --no-index asks about the rules only. Without it, a committed file is never "ignored".
    command = ["git", "check-ignore", "--quiet", "--no-index", path]
    exit_code = subprocess.run(command, cwd=PROJECT).returncode
    assert exit_code == (0 if is_ignored else 1)
