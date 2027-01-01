"""Opens study.sqlite, has its tables, and lets one thread in at a time."""

import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

VERSION = 1  # of the tables below. The file says with which version it was made
MAX_WAIT = 1  # seconds, while another program uses the file

TABLES = """
CREATE TABLE topics (
  id        INTEGER PRIMARY KEY AUTOINCREMENT,
  name      TEXT NOT NULL,
  name_key  TEXT NOT NULL UNIQUE,       -- name.casefold(), so "BIOLOGY" and "Biology" are the same
  source    TEXT NOT NULL,              -- the file's name, or "Pasted notes"
  notes     TEXT NOT NULL               -- the whole text, as the student gave it to us
);

CREATE TABLE parts (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  topic_id    INTEGER NOT NULL REFERENCES topics ON DELETE CASCADE,
  position    INTEGER NOT NULL,         -- the order in the notes, from 0
  name        TEXT NOT NULL,
  notes       TEXT NOT NULL,            -- the text of this part
  last_right  INTEGER,                  -- the last result that counted, NULL before the first one
  last_total  INTEGER,
  step        INTEGER CHECK (step BETWEEN 0 AND 2),   -- NULL: not mastered
  due         TEXT,                     -- the day it comes back, like 2026-12-31
  CHECK ((step IS NULL) = (due IS NULL)),
  CHECK ((last_right IS NULL) = (last_total IS NULL))
);

CREATE TABLE facts (
  id        INTEGER PRIMARY KEY AUTOINCREMENT,
  part_id   INTEGER NOT NULL REFERENCES parts ON DELETE CASCADE,
  position  INTEGER NOT NULL,
  text      TEXT NOT NULL,
  failed    INTEGER NOT NULL DEFAULT 0 CHECK (failed IN (0, 1)),   -- 1: no usable question in 3 tries
  UNIQUE (part_id, position)
);

CREATE TABLE rounds (
  id        INTEGER PRIMARY KEY AUTOINCREMENT,
  part_id   INTEGER NOT NULL REFERENCES parts ON DELETE CASCADE,
  type      TEXT NOT NULL CHECK (type IN ('practice', 'round', 'review')),
  kind      TEXT NOT NULL CHECK (kind IN ('mix', 'choice', 'typed')),   -- the setting at its start
  size      INTEGER NOT NULL CHECK (size BETWEEN 1 AND 15),
  position  INTEGER NOT NULL DEFAULT 0 CHECK (position BETWEEN 0 AND size)
                                        -- the question on the screen, from 0. position = size: finished
);
CREATE UNIQUE INDEX one_open_round ON rounds (part_id) WHERE position < size;

CREATE TABLE questions (
  id        INTEGER PRIMARY KEY AUTOINCREMENT,
  fact_id   INTEGER NOT NULL REFERENCES facts ON DELETE CASCADE,
  round_id  INTEGER REFERENCES rounds ON DELETE CASCADE,   -- NULL: written ahead, not used yet
  position  INTEGER,                    -- the place in the round, from 0
  kind      TEXT NOT NULL CHECK (kind IN ('choice', 'typed')),
  question  TEXT NOT NULL,
  answer    TEXT NOT NULL,              -- the right answer
  options   TEXT,                       -- only for a choice: JSON, [{"text": "...", "why": null}, ...]
  given     TEXT,                       -- NULL: no answer yet. '': "I don't know"
                                        -- choice: '0' to '3'. typed: the student's text
  correct   INTEGER CHECK (correct IN (0, 1)),   -- NULL: not graded yet
  feedback  TEXT,                       -- what the model wrote about a typed answer
  UNIQUE (round_id, position),
  CHECK ((round_id IS NULL) = (position IS NULL)),
  CHECK ((options IS NULL) = (kind = 'typed'))
);
CREATE INDEX questions_of_a_fact ON questions (fact_id);

CREATE TABLE settings (
  id            INTEGER PRIMARY KEY CHECK (id = 1),      -- there is exactly one row
  kind          TEXT NOT NULL DEFAULT 'mix' CHECK (kind IN ('mix', 'choice', 'typed')),
  size          INTEGER NOT NULL DEFAULT 10 CHECK (size IN (5, 10, 15)),
  practice      INTEGER NOT NULL DEFAULT 1 CHECK (practice IN (0, 1)),
  reviews       INTEGER NOT NULL DEFAULT 1 CHECK (reviews IN (0, 1)),
  theme         TEXT NOT NULL DEFAULT 'late-night',
  current_part  INTEGER REFERENCES parts ON DELETE SET NULL   -- the part the student opened last
);
INSERT INTO settings (id) VALUES (1);
"""

# What the page shows, by the code of the error. "notes_invalid" always brings its own message.
MESSAGES = {
    "invalid": "This did not work, and it is not your fault. Close Study Coach and open it again.",
    "empty_answer": 'Write something first, or choose "I don\'t know".',
    "answer_too_long": "That is too long. Use at most 2,000 characters.",
    "forbidden": "This is not for you.",
    "not_found": "This is not there any more.",
    "topic_exists": "You already have notes for this topic.",
    "not_now": "This question has moved on.",
    "too_large": "The notes are too large. Use at most 1,000,000 bytes.",
    "not_saved": "This could not be saved. Your disk may be full. Make some room and try again.",
    "internal": "Something went wrong. What you have answered is saved. Try again.",
}

# What the message box says if the file cannot be used.
FILE_MESSAGES = {
    "damaged": (
        "Study Coach cannot read its saved data. Start again without topics and progress? "
        "The old file is kept in the same folder."
    ),
    "newer": "These data were saved by a newer Study Coach. Please open that one.",
    "locked": (
        "Study Coach cannot open its saved data. Another program is using them, or the folder "
        "cannot be written. Restart the computer and try again."
    ),
}


class RequestError(Exception):
    """A request of the page that is refused, with a code and a message from api.md."""

    def __init__(self, code: str, message: str | None = None) -> None:
        super().__init__(message or MESSAGES[code])
        self.code = code


class DataFileError(Exception):
    """The file cannot be used. `problem` is "damaged", "newer" or "locked"."""

    def __init__(self, problem: str) -> None:
        super().__init__(FILE_MESSAGES[problem])
        self.problem = problem


class Data:
    """The open file. All threads share its one connection and take turns."""

    def __init__(self, path: Path) -> None:
        self._connection = open_file(path)
        self._lock = threading.Lock()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """Give the connection to one thread. What it does is saved completely or not at all."""
        with self._lock:
            try:
                # "with" on a connection saves at the end, and after an error it takes back
                # everything since BEGIN.
                with self._connection:
                    self._connection.execute("BEGIN")
                    yield self._connection
            except sqlite3.Error as error:
                raise RequestError("not_saved") from error

    def close(self) -> None:
        """Wait for a save that is under way, then close the file."""
        with self._lock:
            self._connection.close()


def open_file(path: Path) -> sqlite3.Connection:
    """Return a connection to a checked file with our tables, or raise DataFileError."""
    try:
        # isolation_level=None: only transaction() starts and ends a transaction.
        # check_same_thread=False: the lock of Data makes the threads take turns.
        connection = sqlite3.connect(
            path, timeout=MAX_WAIT, isolation_level=None, check_same_thread=False
        )
        try:
            prepare_file(connection, check_file(connection))
        except BaseException:
            # A file that we cannot use stays as it is. Without this setting, closing it could
            # move the newest changes from its -wal file into it.
            connection.setconfig(sqlite3.SQLITE_DBCONFIG_NO_CKPT_ON_CLOSE)
            connection.close()
            raise
    except UnicodeDecodeError as error:
        # The damage is in a text that SQLite quotes in its own error message.
        raise DataFileError("damaged") from error
    except sqlite3.Error as error:
        raise DataFileError(find_problem(error)) from error
    connection.row_factory = sqlite3.Row  # so that row["name"] works
    return connection


def check_file(connection: sqlite3.Connection) -> int:
    """Return the version of the file, 0 for a new one. Nothing is written here."""
    [first_problem] = connection.execute("PRAGMA quick_check(1)").fetchone()
    if first_problem != "ok":
        raise DataFileError("damaged")

    [version] = connection.execute("PRAGMA user_version").fetchone()
    if version > VERSION:
        raise DataFileError("newer")
    [tables] = connection.execute("SELECT count(*) FROM sqlite_schema").fetchone()
    if version < VERSION and tables > 0:
        # We save the tables and the version together, so this is not our file.
        raise DataFileError("damaged")
    return version


def prepare_file(connection: sqlite3.Connection, version: int) -> None:
    """Choose the settings, and create the tables in a new file."""
    connection.execute("PRAGMA foreign_keys = ON")
    # With these two, a finished save survives a power cut.
    connection.execute("PRAGMA journal_mode = WAL")
    connection.execute("PRAGMA synchronous = FULL")

    # The version is also written if it is there already. This shows now, and not at the first
    # answer, whether the file can be written.
    new_tables = TABLES if version == 0 else ""
    connection.executescript(
        f"BEGIN IMMEDIATE; {new_tables} PRAGMA user_version = {VERSION}; COMMIT;"
    )


def find_problem(error: sqlite3.Error) -> str:
    """Return "damaged" or "locked" for an error of SQLite."""
    # The last 8 bits are the kind of error. The others only say more about it.
    kind = getattr(error, "sqlite_errorcode", 0) & 0xFF
    is_damaged = kind in (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB)
    return "damaged" if is_damaged else "locked"


def put_aside(path: Path, now: datetime) -> None:
    """Rename a damaged file, so that it is kept and a new one can be created."""
    new_name = f"{path.stem}-damaged-{now:%Y-%m-%d-%H%M%S}{path.suffix}"
    try:
        # SQLite's two extra files belong to it. They can have its newest changes.
        for ending in ("", "-wal", "-shm"):
            old_path = path.with_name(path.name + ending)
            if old_path.exists():
                old_path.rename(path.with_name(new_name + ending))
    except OSError as error:
        raise DataFileError("locked") from error
