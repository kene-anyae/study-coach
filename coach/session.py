"""Keeps the session on disk, and runs the graph from pause to pause until the topic is mastered."""

import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command, StateSnapshot

from coach.errors import SessionError
from coach.nodes import find_category
from coach.screen import Screen

# What SqliteSaver creates. A file with any other table belongs to another program.
OUR_TABLES = {"checkpoints", "writes"}


@contextmanager
def open_sessions(path: Path) -> Iterator[SqliteSaver]:
    """Open the session file, and keep every other coach out of it inside the `with` block."""
    try:
        # check_same_thread=False, because LangGraph saves from other threads. Its saver has a
        # lock, so that they take turns.
        with closing(sqlite3.connect(path, check_same_thread=False, timeout=1)) as connection:
            saver = SqliteSaver(connection)
            try:
                lock_sessions(saver, path)
            except BaseException:
                # Ctrl+C during the checks must not let closing the file checkpoint a -wal file
                # belonging to another program or a damaged database.
                keep_unchanged(connection, path)
                raise
            try:
                yield saver
            except (sqlite3.Error, SessionError):
                keep_unchanged(connection, path)
                raise
            finally:
                # After Ctrl+C, a thread may still be saving. Python crashes if the connection is
                # closed under it, so wait until it is our turn.
                with saver.lock:
                    connection.close()
    except sqlite3.Error as error:
        # This also catches an error during the session, for example if the disk is full.
        raise session_error(path, error) from error


def lock_sessions(saver: SqliteSaver, path: Path) -> None:
    """Check and lock the file. Raise an error if it is damaged, already locked or not ours."""
    connection = saver.conn
    # Windows releases this lock when the program ends, even if it is killed.
    connection.execute("PRAGMA locking_mode=EXCLUSIVE")

    # Before anything is written, because a file that we cannot use must stay as it is.
    try:
        [first_problem] = connection.execute("PRAGMA quick_check(1)").fetchone()
    except UnicodeDecodeError as error:
        # The damage is in a text that SQLite quotes in its own error message.
        raise sqlite3.DatabaseError("the list of its tables cannot be read") from error
    if first_problem != "ok":
        raise sqlite3.DatabaseError(first_problem)
    refuse_other_programs(connection, path)

    saver.setup()
    # SQLite takes the lock with the first write, so start one now.
    connection.execute("BEGIN EXCLUSIVE")
    connection.execute("COMMIT")


def refuse_other_programs(connection: sqlite3.Connection, path: Path) -> None:
    """Raise SessionError if this is the database of another program, such as Mastery API."""
    tables = connection.execute("SELECT name FROM sqlite_schema WHERE type = 'table'")
    other_tables = {name for [name] in tables} - OUR_TABLES
    if other_tables:
        raise SessionError(
            f"The file {path} belongs to another program, because it has the table "
            f'"{min(other_tables)}". The coach has not changed it.\n'
            "Set the environment variable COACH_SESSIONS to another path, or remove the variable."
        )


def keep_unchanged(connection: sqlite3.Connection, path: Path) -> None:
    """Make sure that closing the file does not change it, because we cannot use it.

    A program that was killed can leave its newest changes in a second file. SQLite would move
    them into the first one when we close it.
    """
    newest_changes = Path(f"{path}-wal")
    if newest_changes.exists() and newest_changes.stat().st_size > 0:
        connection.setconfig(sqlite3.SQLITE_DBCONFIG_NO_CKPT_ON_CLOSE)


def session_error(path: Path, error: sqlite3.Error) -> SessionError:
    # Not every error has this name. SQLITE_BUSY means that another program has the lock.
    if getattr(error, "sqlite_errorname", "").startswith("SQLITE_BUSY"):
        return SessionError(
            f"The coach is already running. Close the other window first.\n(It uses {path})\n"
            "If no other coach is running, another program uses this file, and you can set the "
            "environment variable COACH_SESSIONS to another path."
        )
    return SessionError(
        f"The session file {path} cannot be used: {error}.\n"
        "If it is damaged, delete it. You only lose a waiting question, because Mastery API "
        "keeps your results. If another program uses it, set the environment variable "
        "COACH_SESSIONS to another path."
    )


def session_id(topic: str) -> str:
    """Return the name under which the session of this topic is saved.

    Mastery API ignores case in names too, so "BIOLOGY" and "Biology" are the same topic.
    """
    return topic.casefold()


def read_saved_session(
    graph: CompiledStateGraph, config: dict
) -> tuple[StateSnapshot, dict | None]:
    """Return what is saved, and what the graph is waiting for (None if it is not waiting).

    SQLite does not look into what LangGraph has saved, so damage there shows only now. No step
    of the graph runs here, so an error comes from the file and not from an exercise.
    """
    try:
        saved = graph.get_state(config)
        pause = saved.interrupts[0].value if saved.interrupts else None
    except Exception as error:
        # open_sessions() adds the path and what the student can do.
        raise sqlite3.DatabaseError(f"the saved session cannot be read ({error!r})") from error
    return saved, pause


def run_session(graph: CompiledStateGraph, topic: str, screen: Screen) -> bool:
    """Ask questions until the topic is mastered (True) or the student stops (False)."""
    config = {"configurable": {"thread_id": session_id(topic)}}

    saved, pause = read_saved_session(graph, config)
    state = dict(saved.values)  # our own copy, so we can show each step as soon as it finishes
    if saved.interrupts:
        screen.show_continuing()
    elif saved.values and saved.tasks:
        # The program stopped while it was working. "tasks" also has a step that finished just
        # before that. "next" does not, and we would lose what the step returned.
        screen.show_continuing()
        if "write_question" in saved.next:
            screen.show_writing(state["category"])
        elif "grade_answer" in saved.next:
            screen.show_grading()
        pause = run_until_pause(graph, config, None, state, screen)  # None means "carry on"
    else:
        pause = run_until_pause(graph, config, {"topic": topic}, state, screen)

    question_was_shown = False
    while pause is not None:
        if pause["kind"] == "question":
            question_was_shown = True
        elif not question_was_shown:
            # The question was answered before the restart. Without it, the student could not
            # decide whether the grade is right.
            screen.show_answered(state["category"], state["question"], state["answer"])
        reply = get_reply(pause, screen)
        if reply is None:
            return False
        pause = run_until_pause(graph, config, Command(resume=reply), state, screen)

    if not state["progress"]["mastered"]:
        raise RuntimeError(
            "The graph has ended, but the topic is not mastered. One of the exercises is not "
            "right yet. To find it, run: .venv\\Scripts\\python -m exercises"
        )
    screen.show_mastered(state["progress"])
    graph.checkpointer.delete_thread(session_id(topic))
    return True


def run_until_pause(
    graph: CompiledStateGraph, config: dict, graph_input: Any, state: dict, screen: Screen
) -> dict | None:
    """Run the graph and show its steps. Return what it asks the student, or None at its end."""
    pause = None
    answer_was_saved = False
    # "sync" saves each step before the next one starts. Without it, an answer could be counted
    # twice if the program is killed.
    updates = graph.stream(graph_input, config, stream_mode="updates", durability="sync")
    for update in updates:
        for node, changes in update.items():
            if node == "__interrupt__":
                pause = changes[0].value
                continue

            state.update(changes or {})  # None if the step changed nothing
            screen.show_step(node, state)
            if node == "save_answer":
                answer_was_saved = True
            elif node == "check_progress" and answer_was_saved:
                # Only now, because this step brought the new number of answers.
                category = find_category(state["progress"], state["category"])
                screen.show_saved(state["correct"], category)
    return pause


def get_reply(pause: dict, screen: Screen) -> str | None:
    """Show what the graph is waiting for. Return the reply, or None if the student stops."""
    if pause["kind"] == "question":
        return screen.ask_answer(pause["category"], pause["question"])
    return screen.ask_grade(pause["correct"], pause["explanation"])
