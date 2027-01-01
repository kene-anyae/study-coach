"""Topics, notes and settings: check, save, replace, delete, and the home screen.

Every function returns an object of api.md as a dictionary, or raises RequestError.
"""

import re
from dataclasses import dataclass
from datetime import date
from pathlib import PurePath
from sqlite3 import Connection, Row

from coach.errors import NotesError
from coach.notes import (
    MAX_FILE_BYTES,
    MAX_NAME_LENGTH,
    clean_text,
    count_property_lines,
    decode,
    find_headings,
    parse_notes,
)
from window.data import MESSAGES, Data, RequestError
from window.facts import find_facts
from window.rules import corrected_due

KINDS = ("mix", "choice", "typed")
SIZES = (5, 10, 15)

# The names of the themes, and the background of each one. The window has this color before the page
# is there, so nothing flashes. The same colors are in window/page/theme.js, and a test compares them.
THEMES = {
    "late-night": "#12141f",
    "ember": "#1b1113",
    "pure-black": "#000000",
    "daylight": "#ffffff",
    "sakura": "#ffeef2",
    "deep-sea": "#06222b",
}

PASTED_SOURCE = "Pasted notes"
PASTED_TOPIC = "My notes"

# The start of a line for a part without the space that has to follow, such as "##Cells" or
# "##**Cells**". Something like "##-----" is only a line.
PART_WITHOUT_SPACE = re.compile(r"""^( {0,3}##)(?=[^\S \t]*[*_"'(\[]*[^\W_])""")


@dataclass(frozen=True)
class NewPart:
    """A part as it stands in the notes that came from the page."""

    name: str
    text: str
    facts: list[str]


@dataclass(frozen=True)
class NewNotes:
    """Notes from the page that can be saved."""

    topic: str
    source: str
    text: str
    has_title: bool  # there is a # line
    has_intro: bool
    parts: list[NewPart]


# The home screen


def get_home(data: Data, model: dict, today: date) -> dict:
    """Return Home. `model` goes into it as it is."""
    with data.transaction() as connection:
        return build_home(connection, model, today)


def build_home(connection: Connection, model: dict, today: date) -> dict:
    repair_days(connection, today)
    settings = read_settings(connection)
    topics = []
    for topic in connection.execute("SELECT id, name, source FROM topics ORDER BY id").fetchall():
        parts = list_parts(connection, topic["id"], today)
        next_part = choose_next_part(parts)
        topics.append({
            "id": topic["id"],
            "name": topic["name"],
            "source": topic["source"],
            "next_part": None if next_part is None else next_part["id"],
            "parts": parts,
        })
    return {
        "settings": {
            "kind": settings["kind"],
            "size": settings["size"],
            "practice": bool(settings["practice"]),
            "reviews": bool(settings["reviews"]),
            "theme": settings["theme"],
        },
        "model": model,
        "current_part": settings["current_part"],
        "topics": topics,
    }


def read_settings(connection: Connection) -> Row:
    return connection.execute("SELECT * FROM settings").fetchone()


def get_theme(data: Data) -> str:
    """Return the name of the theme that the student has chosen."""
    with data.transaction() as connection:
        return read_settings(connection)["theme"]


def repair_days(connection: Connection, today: date) -> None:
    """Bring back days that are too far away, because the clock was wrong when they were saved."""
    mastered = connection.execute("SELECT id, step, due FROM parts WHERE step IS NOT NULL")
    for part in mastered.fetchall():
        due = corrected_due(part["step"], date.fromisoformat(part["due"]), today).isoformat()
        if due != part["due"]:
            connection.execute("UPDATE parts SET due = ? WHERE id = ?", (due, part["id"]))


def list_parts(connection: Connection, topic_id: int, today: date) -> list[dict]:
    """Return the parts of a topic as they are in Home."""
    reviews = read_settings(connection)["reviews"]
    rows = connection.execute(
        """
        SELECT parts.id, name, last_right, last_total, due, type, rounds.position, size,
               (SELECT count(*) FROM facts WHERE part_id = parts.id) AS facts,
               (SELECT count(*) FROM questions WHERE round_id = rounds.id AND correct = 1)
                   AS right_so_far
        FROM parts LEFT JOIN rounds ON part_id = parts.id AND rounds.position < size
        WHERE topic_id = ? ORDER BY parts.position
        """,
        (topic_id,),
    )
    parts = []
    for row in rows:
        open_run = {
            "type": row["type"],
            "position": row["position"],
            "size": row["size"],
            "right": row["right_so_far"],
        }
        parts.append({
            "id": row["id"],
            "name": row["name"],
            "facts": row["facts"],
            "last_right": row["last_right"],
            "last_total": row["last_total"],
            "mastered": row["due"] is not None,
            "comes_back_in": days_until(row["due"], today) if reviews else None,
            "open_run": open_run if row["type"] else None,
        })
    return parts


def days_until(due: str | None, today: date) -> int | None:
    """Return in how many days a part comes back: 0 is today or earlier, None is never."""
    if due is None:
        return None
    return max(0, (date.fromisoformat(due) - today).days)


def choose_next_part(parts: list[dict]) -> dict | None:
    """Return the part of a topic that is next, or None if there is nothing to do today."""
    comes_back = [part for part in parts if part["comes_back_in"] == 0]
    learning = [part for part in parts if not part["mastered"]]
    # Somebody who has stopped in the first round has no result yet, but has tried the part.
    tried = [part for part in learning if part["last_total"] is not None or part["open_run"]]
    in_this_order = comes_back + tried + learning
    return in_this_order[0] if in_this_order else None


def save_settings(
    data: Data,
    model: dict,
    today: date,
    kind: str,
    size: int,
    practice: bool,
    reviews: bool,
    theme: str,
) -> dict:
    """Save all five settings and return Home."""
    if kind not in KINDS or size not in SIZES or theme not in THEMES:
        raise RequestError("invalid")
    with data.transaction() as connection:
        connection.execute(
            "UPDATE settings SET kind = ?, size = ?, practice = ?, reviews = ?, theme = ?",
            (kind, size, practice, reviews, theme),
        )
        return build_home(connection, model, today)


# Notes


def read_file(content: bytes) -> dict:
    """Return Text: what is in a file that the student has chosen."""
    if len(content) > MAX_FILE_BYTES:
        raise notes_error(MESSAGES["too_large"])
    try:
        text = decode(content)
    except NotesError as error:
        raise notes_error(str(error)) from error
    if not text.strip():
        raise notes_error("This file is empty.")
    return {"text": text}


def check_notes(data: Data, text: str, source: str | None) -> dict:
    """Return Found: what is in the notes, and what saving them would change. Saves nothing."""
    notes = read_notes(text, source)
    with data.transaction() as connection:
        topic = find_topic(connection, notes.topic)
        replaces = None
        if topic is not None:
            replaces = {
                "topic_id": topic["id"],
                "name": topic["name"],
                **find_losses(read_old_parts(connection, topic["id"]), notes.parts),
            }
    return {
        "topic": notes.topic,
        "has_title": notes.has_title,
        "has_intro": notes.has_intro,
        "parts": [{"name": part.name, "facts": len(part.facts)} for part in notes.parts],
        "replaces": replaces,
    }


def read_notes(text: str, source: str | None) -> NewNotes:
    """Find the topic, its parts and their facts, or raise RequestError."""
    # Half of an emoji is possible in JSON, but it cannot be saved as UTF-8.
    content = text.encode("utf-8", "ignore")
    if len(content) > MAX_FILE_BYTES:
        raise notes_error(MESSAGES["too_large"])

    topic_without_heading = PASTED_TOPIC if source is None else PurePath(source).stem
    try:
        has_title = check_lines(text)
        notes = parse_notes(text, topic_without_heading)
    except NotesError as error:
        raise notes_error(str(error)) from error

    parts = [NewPart(name, part, find_facts(part)) for name, part in notes.sections.items()]
    for part in parts:
        if not part.facts:
            # Without a question, the part could never be mastered.
            raise notes_error(
                f'"{part.name}" has nothing that can be asked about. '
                "Write some facts there as sentences, or remove the heading."
            )
    return NewNotes(
        topic=notes.topic,
        source=PASTED_SOURCE if source is None else clean_text(source),
        text=content.decode(),
        has_title=has_title,
        has_intro=notes.has_intro,
        parts=parts,
    )


def check_lines(text: str) -> bool:
    """Return whether there is a # line. Raise NotesError if a part is missing or has no space.

    parse_notes() would say "category" for the first, which is the word of the terminal version, and
    nothing about the second.
    """
    lines = clean_text(text.replace("\r\n", "\n").replace("\r", "\n")).split("\n")
    start = count_property_lines(lines)
    with_spaces = lines[:start] + [PART_WITHOUT_SPACE.sub(r"\1 ", line) for line in lines[start:]]
    try:
        headings = find_headings(with_spaces)  # without those in a code block
    except NotesError:  # A code block never ends. Only a real heading in it is a problem.
        headings = find_headings(lines)
    for heading in headings:
        if with_spaces[heading.line_number - 1] != lines[heading.line_number - 1]:
            raise NotesError(
                f"Line {heading.line_number}: a space is missing after ##. "
                f"Write it like this: ## {heading.name[:MAX_NAME_LENGTH]}"
            )
    if not any(heading.level == 2 for heading in headings):
        raise NotesError("There is no part yet. Each part starts with a line like this: ## Cells")
    return any(heading.level == 1 for heading in headings)


def notes_error(message: str) -> RequestError:
    return RequestError("notes_invalid", message)


def find_topic(connection: Connection, name: str) -> Row | None:
    """Return the topic with this name. Upper and lower case do not matter."""
    return connection.execute(
        "SELECT id, name FROM topics WHERE name_key = ?", (name.casefold(),)
    ).fetchone()


def read_old_parts(connection: Connection, topic_id: int) -> dict[str, Row]:
    """Return the saved parts of a topic by their names in lower case."""
    rows = connection.execute(
        """
        SELECT id, name, notes, EXISTS (
            SELECT 1 FROM rounds WHERE part_id = parts.id AND position < size
        ) AS has_open_run
        FROM parts WHERE topic_id = ? ORDER BY position
        """,
        (topic_id,),
    )
    return {row["name"].casefold(): row for row in rows}


def find_losses(old_parts: dict[str, Row], new_parts: list[NewPart]) -> dict:
    """Return the names of the parts that are removed, and of those whose run starts again."""
    new_texts = {part.name.casefold(): part.text for part in new_parts}
    removed = []
    restarts = []
    for key, old in old_parts.items():
        if key not in new_texts:
            removed.append(old["name"])
        elif old["has_open_run"] and old["notes"] != new_texts[key]:
            restarts.append(old["name"])
    return {"removed": removed, "restarts": restarts}


def save_notes(
    data: Data, model: dict, today: date, text: str, source: str | None, replace: bool
) -> dict:
    """Add a topic, or replace the notes of the one with the same name. Return Home."""
    notes = read_notes(text, source)
    with data.transaction() as connection:
        topic = find_topic(connection, notes.topic)
        if topic is not None and not replace:
            raise RequestError("topic_exists")

        values = (notes.topic, notes.topic.casefold(), notes.source, notes.text)
        if topic is None:
            topic_id = connection.execute(
                "INSERT INTO topics (name, name_key, source, notes) VALUES (?, ?, ?, ?)", values
            ).lastrowid
        else:
            topic_id = topic["id"]
            connection.execute(
                "UPDATE topics SET name = ?, name_key = ?, source = ?, notes = ? WHERE id = ?",
                (*values, topic_id),
            )
        save_parts(connection, topic_id, notes.parts)
        return build_home(connection, model, today)


def save_parts(connection: Connection, topic_id: int, new_parts: list[NewPart]) -> None:
    """Make the saved parts of a topic the same as the new ones. Equal names keep their result."""
    old_parts = read_old_parts(connection, topic_id)
    for position, part in enumerate(new_parts):
        old = old_parts.pop(part.name.casefold(), None)
        if old is None:
            part_id = connection.execute(
                "INSERT INTO parts (topic_id, position, name, notes) VALUES (?, ?, ?, ?)",
                (topic_id, position, part.name, part.text),
            ).lastrowid
            add_facts(connection, part_id, part.facts)
            continue

        connection.execute(
            "UPDATE parts SET position = ?, name = ?, notes = ? WHERE id = ?",
            (position, part.name, part.text, old["id"]),
        )
        if old["notes"] != part.text:
            # The questions go with their facts.
            connection.execute("DELETE FROM rounds WHERE part_id = ?", (old["id"],))
            connection.execute("DELETE FROM facts WHERE part_id = ?", (old["id"],))
            add_facts(connection, old["id"], part.facts)

    # What is left here is not in the new notes.
    for old in old_parts.values():
        connection.execute("DELETE FROM parts WHERE id = ?", (old["id"],))


def add_facts(connection: Connection, part_id: int, facts: list[str]) -> None:
    connection.executemany(
        "INSERT INTO facts (part_id, position, text) VALUES (?, ?, ?)",
        [(part_id, position, fact) for position, fact in enumerate(facts)],
    )


def delete_topic(data: Data, model: dict, today: date, topic_id: int) -> dict:
    """Delete a topic with everything that belongs to it. Return Home."""
    with data.transaction() as connection:
        connection.execute("DELETE FROM topics WHERE id = ?", (topic_id,))
        return build_home(connection, model, today)
