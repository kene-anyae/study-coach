"""The session file and the run loop, with a small graph instead of the student's one.

So these tests also run while the exercises are untouched. test_whole_coach.py has the real graph.
"""

import os
import sqlite3
import stat
import threading
import time
from contextlib import closing
from pathlib import Path

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from coach.errors import SessionError
from coach.screen import Screen
from coach.session import open_sessions, run_session
from coach.state import CoachState
from fakes import FakeStudent

CONTINUING = "Continuing where you stopped."
MASTERED = "You have mastered Biology!"
STARTED = "The first step runs."


@pytest.fixture
def path(tmp_path):
    return tmp_path / "sessions.sqlite"


# The session file


def session_error(path):
    """Check that the file cannot be opened, and return the message."""
    with pytest.raises(SessionError) as caught:
        with open_sessions(path):
            pytest.fail("The session file was opened.")
    return str(caught.value)


def test_a_second_coach_is_refused_until_the_first_one_ends(path):
    with open_sessions(path):
        message = session_error(path)
        assert "already running" in message
        assert str(path) in message
    with open_sessions(path):
        pass


def test_the_lock_is_released_after_an_error(path):
    with pytest.raises(ValueError):
        with open_sessions(path):
            raise ValueError("a bug")
    with open_sessions(path):
        pass


def good_file(path):
    """Fill the session file with a few saved sessions, and return its content."""
    with open_sessions(path) as saver:
        for number in range(20):
            graph = quiz_graph(saver)
            run_session(graph, f"Topic {number} {'x' * 2000}", student_screen("/quit"))
    return path.read_bytes()


def damaged_list_of_tables(data):
    """Break a column name in the text of a CREATE TABLE. SQLite quotes it in its error message,
    and Python cannot read that message."""
    start = data.index(b"CREATE TABLE") + 200
    return data[:start] + b"\xff" * 20 + data[start + 20 :]


def damaged_in_the_middle(data):
    middle = len(data) // 2
    return data[:middle] + b"\xff" * 20_000 + data[middle + 20_000 :]


@pytest.mark.parametrize(
    "damage",
    [
        lambda data: b"These are my notes, not a database.\n",
        lambda data: bytes(8192),
        lambda data: data[:4096],
        lambda data: data[: len(data) // 2],
        damaged_in_the_middle,
        damaged_list_of_tables,
    ],
    ids=["text", "zeros", "first page", "first half", "middle overwritten", "list of tables"],
)
def test_a_broken_file_is_reported_and_not_changed(path, damage):
    broken = damage(good_file(path))
    path.write_bytes(broken)

    message = session_error(path)

    assert str(path) in message
    assert "already running" not in message
    assert path.read_bytes() == broken
    assert os.listdir(path.parent) == [path.name]  # no second file is left beside it


TABLE_OF_MASTERY_API = "CREATE TABLE topics (id INTEGER PRIMARY KEY, name TEXT)"


@pytest.mark.parametrize("journal_mode", ["DELETE", "WAL"])  # two ways in which programs save
@pytest.mark.parametrize("has_our_tables", [False, True], ids=["only theirs", "ours too"])
def test_the_database_of_another_program_is_not_changed(path, journal_mode, has_our_tables):
    if has_our_tables:
        good_file(path)
    with closing(sqlite3.connect(path)) as connection:
        connection.execute(f"PRAGMA journal_mode={journal_mode}")
        connection.execute(TABLE_OF_MASTERY_API)
    before = path.read_bytes()

    message = session_error(path)

    assert str(path) in message
    assert "topics" in message
    assert "COACH_SESSIONS" in message
    assert "delete" not in message  # it could be the only place where the results are
    assert path.read_bytes() == before
    assert os.listdir(path.parent) == [path.name]


def test_changes_that_another_program_has_not_moved_into_its_file_yet(tmp_path, path):
    """In WAL mode, new data waits in a second file. If a program is killed, it is still there.

    SQLite usually moves it into the first file when that is closed. We must not even do that.
    """
    running = tmp_path / "running.sqlite"
    with closing(sqlite3.connect(running)) as connection:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute(TABLE_OF_MASTERY_API)
        # What a killed program leaves behind
        wal = path.with_name(path.name + "-wal")
        path.write_bytes(running.read_bytes())
        wal.write_bytes(Path(f"{running}-wal").read_bytes())
    before = path.read_bytes(), wal.read_bytes()

    assert "topics" in session_error(path)

    assert (path.read_bytes(), wal.read_bytes()) == before


def test_ctrl_c_while_checking_another_programs_wal_file_does_not_change_it(
    tmp_path, path, monkeypatch
):
    from coach import session

    running = tmp_path / "running.sqlite"
    with closing(sqlite3.connect(running)) as connection:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute(TABLE_OF_MASTERY_API)
        wal = path.with_name(path.name + "-wal")
        path.write_bytes(running.read_bytes())
        wal.write_bytes(Path(f"{running}-wal").read_bytes())
    before = path.read_bytes(), wal.read_bytes()

    def stop(*arguments):
        raise KeyboardInterrupt()

    monkeypatch.setattr(session, "refuse_other_programs", stop)
    with pytest.raises(KeyboardInterrupt):
        with open_sessions(path):
            pass

    assert wal.exists()
    assert (path.read_bytes(), wal.read_bytes()) == before


@pytest.mark.parametrize(
    "damage",
    [
        "UPDATE checkpoints SET checkpoint = zeroblob(100)",
        "UPDATE checkpoints SET metadata = zeroblob(100)",
        "UPDATE writes SET value = zeroblob(100)",
    ],
    ids=["state", "metadata", "waiting question"],
)
def test_damage_inside_a_saved_session_is_reported_and_not_changed(path, damage):
    """SQLite does not look into what LangGraph has saved, so it does not notice this damage."""
    with open_sessions(path) as saver:
        run(quiz_graph(saver), "/quit")

    with closing(sqlite3.connect(path)) as connection:
        connection.execute(damage)
        connection.commit()
        # What a killed coach leaves behind: its newest changes wait in a second file.
        wal = path.with_name(path.name + "-wal")
        before = path.read_bytes(), wal.read_bytes()
    path.write_bytes(before[0])
    wal.write_bytes(before[1])

    with pytest.raises(SessionError) as caught:
        with open_sessions(path) as saver:
            run(quiz_graph(saver))
    assert str(path) in str(caught.value)
    assert (path.read_bytes(), wal.read_bytes()) == before


def test_paths_that_cannot_be_used(tmp_path, path):
    assert str(tmp_path) in session_error(tmp_path)  # a folder
    missing = tmp_path / "missing" / "sessions.sqlite"
    assert str(missing) in session_error(missing)

    path.write_bytes(good_file(path))
    path.chmod(stat.S_IREAD)
    try:
        assert str(path) in session_error(path)
    finally:
        path.chmod(stat.S_IWRITE)  # otherwise pytest cannot delete it


def test_an_error_during_the_session_names_the_file(path):
    with pytest.raises(SessionError) as caught:
        with open_sessions(path):
            raise sqlite3.OperationalError("database or disk is full")
    assert str(path) in str(caught.value)
    assert "database or disk is full" in str(caught.value)


def test_the_file_is_not_closed_while_a_thread_still_saves(path):
    """After Ctrl+C, a thread of LangGraph can still be at work. Python itself crashes if the
    connection is closed under it."""
    has_begun, is_saved = threading.Event(), threading.Event()

    def save():
        with saver.cursor() as cursor:  # this is how LangGraph's saver takes its turn
            has_begun.set()
            time.sleep(0.2)
            cursor.execute("DELETE FROM writes")
        is_saved.set()

    with open_sessions(path) as saver:
        thread = threading.Thread(target=save)
        thread.start()
        has_begun.wait()
    thread.join()
    assert is_saved.is_set()


# The run loop

QUESTION = {"kind": "question", "category": "Cells", "question": "What is a nucleus?"}
GRADE = {"kind": "grade", "correct": False, "explanation": "Your notes say more."}
SAVED_ANSWER = "the control center"


def results(mastered):
    empty = {"correct": 0, "answered": 0, "score": None}
    return {
        "topic": "Biology",
        "mastered": mastered,
        "overall": empty,
        "categories": [{"name": "Cells", **empty}],
    }


def quiz_graph(saver, replies=None, first_step=lambda: None, last_step=lambda: None, mastered=True):
    """A graph with three steps. The second one waits twice and adds what came back to `replies`."""

    def first(state):
        first_step()
        # In the real graph, other steps save these before the grade is shown.
        saved = {"category": "Cells", "question": "What is a nucleus?", "answer": SAVED_ANSWER}
        return {"excerpt": STARTED, **saved}

    def quiz(state):
        both = [interrupt(QUESTION), interrupt(GRADE)]
        if replies is not None:
            replies.extend(both)
        return {"explanation": f"The replies are {both}."}

    def last(state):
        last_step()
        return {"progress": results(mastered)}

    return (
        StateGraph(CoachState)
        .add_sequence([first, quiz, last])
        .add_edge(START, "first")
        .add_edge("last", END)
        .compile(checkpointer=saver)
    )


def student_screen(*lines):
    student = FakeStudent(*lines)
    return Screen(student.read, student.write)


def run(graph, *lines, topic="Biology"):
    """Run the session with a student who types these lines. Return the result and the screen."""
    student = FakeStudent(*lines)
    result = run_session(graph, topic, Screen(student.read, student.write))
    assert student.lines == []
    return result, student.screen


def test_a_session_from_start_to_mastery():
    saver, replies = InMemorySaver(), []
    is_mastered, screen = run(quiz_graph(saver, replies), "the control center", "f")

    assert is_mastered is True
    assert replies == ["the control center", "flip"]
    assert screen[0:2] == ["", "[Cells] What is a nucleus?"]
    assert screen[-1] == MASTERED
    assert "  Category   Correct  Answered  Score" in screen
    assert CONTINUING not in screen
    # Nothing is left on the disk of a topic that is finished.
    assert list(saver.list(None)) == []


@pytest.mark.parametrize("stop", ["/quit", KeyboardInterrupt(), EOFError()], ids=repr)
def test_the_same_question_and_grade_are_shown_after_stopping(path, stop):
    replies = []

    def run_again(*lines):
        with open_sessions(path) as saver:  # opened again each time, as after a real stop
            return run(quiz_graph(saver, replies), *lines)

    is_mastered, screen = run_again(stop)
    assert is_mastered is False
    assert screen[:2] == ["", "[Cells] What is a nucleus?"]

    is_mastered, screen = run_again("the control center", stop)
    assert is_mastered is False
    assert screen[:4] == ["", CONTINUING, "", "[Cells] What is a nucleus?"]

    is_mastered, screen = run_again("s")
    assert is_mastered is True
    # Without the question and the answer, the student could not decide between s and f.
    assert screen[:4] == ["", CONTINUING, "", "[Cells] What is a nucleus?"]
    assert screen[4:6] == [f"Your answer: {SAVED_ANSWER}", ""]
    assert screen[6:8] == ["The coach says: NOT CORRECT", "Your notes say more."]
    assert replies == ["the control center", "keep"]


def test_a_session_belongs_to_a_topic_in_any_case():
    saver = InMemorySaver()
    run(quiz_graph(saver), "/quit", topic="Straße")
    assert CONTINUING not in run(quiz_graph(saver), "/quit", topic="Chemistry")[1]
    assert CONTINUING in run(quiz_graph(saver), "x", "s", topic="STRASSE")[1]
    # Only the finished topic is deleted.
    assert CONTINUING in run(quiz_graph(saver), "/quit", topic="chemistry")[1]


def fail_once(error):
    """Return a function that raises the error when it is called for the first time."""
    errors = [error]

    def step():
        if errors:
            raise errors.pop()

    return step


@pytest.mark.parametrize("error", [ValueError("a bug"), KeyboardInterrupt()], ids=repr)
def test_a_step_that_was_stopped_runs_again(error):
    saver, replies = InMemorySaver(), []
    graph = quiz_graph(saver, replies, last_step=fail_once(error))
    with pytest.raises(type(error)):
        run(graph, "the control center", "s")

    is_mastered, screen = run(graph)  # the student does not have to type anything again
    assert is_mastered is True
    assert screen[:2] == ["", CONTINUING]
    assert replies == ["the control center", "keep"]


@pytest.mark.parametrize(
    "step, lines",
    [
        ("write_question", ["", "Writing a question about Cells..."]),
        ("grade_answer", ["Grading..."]),
        ("save_answer", []),  # this one is quick
    ],
)
def test_a_long_step_that_runs_again_says_what_it_does(step, lines):
    stop_once = fail_once(KeyboardInterrupt())

    def stopped_step(state):
        stop_once()
        return {"progress": results(mastered=True)}

    graph = (
        StateGraph(CoachState)
        .add_sequence([("first", lambda state: {"category": "Cells"}), (step, stopped_step)])
        .add_edge(START, "first")
        .add_edge(step, END)
        .compile(checkpointer=InMemorySaver())
    )
    with pytest.raises(KeyboardInterrupt):
        run(graph)

    screen = run(graph)[1]
    assert screen[: 2 + len(lines)] == ["", CONTINUING, *lines]
    assert screen[2 + len(lines) :][:2] == ["", "  Category   Correct  Answered  Score"]


def test_a_stop_in_the_very_first_step_starts_from_the_beginning():
    graph = quiz_graph(InMemorySaver(), first_step=fail_once(KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):
        run(graph)
    assert run(graph, "x", "s")[0] is True


@pytest.mark.parametrize("last_saved", ["first", "quiz", "last"])
def test_a_step_that_finished_just_before_the_stop_is_not_lost(monkeypatch, last_saved):
    """LangGraph saves what a step returned, and a moment later the checkpoint after it.

    If the program stops in between, "next" is empty, exactly as at the end of the graph.
    """
    saver, replies, steps = InMemorySaver(), [], []
    graph = quiz_graph(saver, replies, first_step=lambda: steps.append("first"))
    field = {"first": "excerpt", "quiz": "explanation", "last": "progress"}[last_saved]
    real_put = saver.put

    def put(config, checkpoint, *more):
        if field in checkpoint["channel_values"]:
            raise RuntimeError("The program stops here.")
        return real_put(config, checkpoint, *more)

    monkeypatch.setattr(saver, "put", put)
    with pytest.raises(RuntimeError, match="The program stops here."):
        run(graph, "x", "s")
    monkeypatch.undo()
    assert graph.get_state({"configurable": {"thread_id": "biology"}}).next == ()

    lines = ["x", "s"] if last_saved == "first" else []
    is_mastered, screen = run(graph, *lines)
    assert is_mastered is True
    assert screen[:2] == ["", CONTINUING]
    assert replies == ["x", "keep"]
    assert steps == ["first"]


def test_a_finished_session_that_was_not_deleted_starts_again(monkeypatch):
    saver = InMemorySaver()
    monkeypatch.setattr(saver, "delete_thread", lambda thread_id: None)
    run(quiz_graph(saver), "x", "s")
    monkeypatch.undo()

    is_mastered, screen = run(quiz_graph(saver), "/quit")
    assert is_mastered is False
    assert CONTINUING not in screen


def test_a_graph_that_ends_too_early_is_not_mastery():
    # An exercise can be wrong in this way. The coach must not say that the topic is mastered.
    graph = quiz_graph(InMemorySaver(), mastered=False)
    with pytest.raises(RuntimeError, match="python -m exercises"):
        run(graph, "x", "s")


def test_each_step_is_on_the_disk_before_the_next_one_starts(path):
    """This is what durability="sync" does, and what counts an answer once after a kill."""
    with open_sessions(path) as saver:
        real_put = saver.put

        def slow_put(*arguments):
            time.sleep(0.1)  # a slow disk
            return real_put(*arguments)

        saver.put = slow_put
        saved_by_then = []

        def last_step():
            saved = saver.get_tuple({"configurable": {"thread_id": "biology"}})
            saved_by_then.append(saved.checkpoint["channel_values"].get("explanation"))

        run(quiz_graph(saver, last_step=last_step), "x", "s")
    assert saved_by_then == ["The replies are ['x', 'keep']."]
