"""main(): the command line, the order of the checks, and errors as exit codes.

A small graph stands in for exercise 4, so these tests also run while the exercises are untouched.
"""

import copy
import io
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import httpx
import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from coach import __main__ as program
from coach.errors import MasteryError, ModelError
from coach.model import check_ollama
from coach.session import open_sessions
from coach.state import CoachState
from exercises.status import EXERCISES, is_untouched
from fakes import FakeApi, FakeModel

PROJECT = Path(__file__).parent.parent

NOTES = "# Biology\n\n## Cells\nA cell has a nucleus.\n\n## Plants\nPlants need light.\n"

STOPPED = "Stopped. Your place is saved. Run the same command to continue.\n"
SAVED_10 = [("Cells", True)] * 10 + [("Plants", True)] * 10  # enough to master the topic


QUESTION = {"kind": "question", "category": "Cells", "question": "What is a nucleus?"}


def graph_with_one_question(nodes, checkpointer):
    """Stands in for build_graph: check the progress once, and ask one question."""

    def ask(state):
        if not state["progress"]["mastered"]:
            interrupt(QUESTION)
        return {}

    return (
        StateGraph(CoachState)
        .add_sequence([("look", nodes.check_progress), ("ask", ask)])
        .add_edge(START, "look")
        .add_edge("ask", END)
        .compile(checkpointer=checkpointer)
    )


@pytest.fixture
def steps():
    """The checks that main() has done, in their order."""
    return []


@pytest.fixture
def api():
    return FakeApi()


@pytest.fixture
def coach(tmp_path, monkeypatch, capsys, steps, api):
    """Return a function that runs main() with fakes, and returns the exit code and the output."""
    notes = tmp_path / "notes.md"
    notes.write_text(NOTES, encoding="utf-8")
    monkeypatch.setenv("COACH_SESSIONS", str(tmp_path / "sessions.sqlite"))
    monkeypatch.setattr(program, "MASTERY_FOLDER", tmp_path / "mastery-api")
    monkeypatch.setattr(program, "MASTERY_LOG", tmp_path / "mastery-api.log")

    def note(name, result):
        def call(*arguments, **options):
            steps.append(name)
            return result

        return call

    monkeypatch.setattr(program, "is_untouched", note("exercise", False))
    monkeypatch.setattr(program, "check_ollama", note("Ollama", None))
    monkeypatch.setattr(program, "MasteryApi", note("Mastery API", api))
    monkeypatch.setattr(program, "CoachModel", note("model", FakeModel()))
    monkeypatch.setattr("exercises.ex4_build_graph.build_graph", graph_with_one_question)

    def run(*arguments, typed="/quit\n"):
        monkeypatch.setattr(sys, "stdin", io.StringIO(typed))
        exit_code = program.main([str(argument) for argument in arguments or [notes]])
        output = capsys.readouterr()
        return exit_code, output.out, output.err

    return run


def raises(error):
    """Return a function that raises the error, whatever it is called with."""

    def call(*arguments, **options):
        raise error

    return call


# What the student sees


def test_a_new_topic(coach, api):
    exit_code, out, err = coach()
    assert (exit_code, err) == (0, "")
    assert out == (
        "Topic: Biology (new)\n"
        "The first reply can take a minute while the model loads.\n"
        "\n"
        "  Category   Correct  Answered  Score\n"
        "  Cells            0         0      -\n"
        "  Plants           0         0      -\n"
        "\n"
        "[Cells] What is a nucleus?\n"
        # A redirected input does not show what was typed, so the line does not end here.
        "Your answer (/quit to stop): " + STOPPED
    )
    assert api.topic == "Biology"


def test_a_saved_session_continues(coach):
    coach()
    exit_code, out, err = coach()
    assert exit_code == 0
    assert out.startswith("Topic: Biology\n")
    assert "\nContinuing where you stopped.\n\n[Cells] What is a nucleus?\n" in out


def test_a_topic_that_starts_again_from_zero_drops_the_old_session(coach, api, tmp_path):
    """The student has deleted mastery.db, and has renamed the heading of the waiting question."""
    coach()
    api.topic = None
    renamed = NOTES.replace("Biology", "BIOLOGY").replace("Cells", "The cell")
    (tmp_path / "notes.md").write_text(renamed, encoding="utf-8")

    exit_code, out, err = coach()
    assert (exit_code, err) == (0, "")
    assert out.startswith("Topic: BIOLOGY (new)\n")
    assert "Continuing" not in out


def test_the_old_session_is_dropped_even_if_the_reply_about_the_new_topic_is_lost(
    coach, api, monkeypatch
):
    coach()
    api.topic = None
    create_topic = api.create_topic

    def create_topic_and_lose_the_reply(topic, categories):
        create_topic(topic, categories)
        raise MasteryError("Mastery API did not answer within 15 seconds.")

    monkeypatch.setattr(api, "create_topic", create_topic_and_lose_the_reply)
    assert coach()[0] == 6
    exit_code, out, err = coach()
    assert (exit_code, err) == (0, "")
    assert "Continuing" not in out


def test_the_topic_is_shown_as_it_was_first_created(coach, api):
    api.create_topic("BIOLOGY", ["cells", "plants"])
    out = coach()[1]
    assert out.startswith("Topic: BIOLOGY\n")
    assert "  cells " in out


def test_text_before_the_first_category_is_mentioned(coach, tmp_path):
    message = "Note: text before the first ## heading is not used for questions.\n"
    assert message not in coach()[1]

    notes = tmp_path / "with intro.md"
    notes.write_text("# Biology\nMy notes.\n## Cells\nText.\n## Plants\nText.", encoding="utf-8")
    assert coach(notes)[1].count(message) == 1


def test_a_title_in_the_properties_is_mentioned_before_the_topic_is_created(
    coach, api, tmp_path, monkeypatch
):
    note = 'Note: "# Biology" stands between two lines of ---, so it is not the topic.\n'
    notes = tmp_path / "my notes.md"
    notes.write_text(f"---\n# Biology\n---\n{NOTES[NOTES.index('##'):]}", encoding="utf-8")

    with monkeypatch.context() as patch:
        patch.setattr(api, "create_topic", raises(MasteryError("The connection was lost.")))
        exit_code, out, err = coach(notes)
    assert (exit_code, api.topic) == (6, None)
    assert out.startswith(note)

    out = coach(notes)[1]
    assert out.startswith(note)
    assert "The topic is the file name." in out
    assert "\nTopic: my notes (new)\n" in out
    assert "# Biology" not in coach(notes)[1]  # the topic exists now, so there is nothing to change


def test_a_title_in_the_properties_is_not_mentioned_if_it_is_the_topic_anyway(coach, tmp_path):
    notes = tmp_path / "biology.md"
    notes.write_text(f"---\n# Biology\n---\n{NOTES[NOTES.index('##'):]}", encoding="utf-8")
    assert coach(notes)[1].startswith("Topic: biology (new)\n")


def test_a_mastered_topic_goes_straight_to_the_end(coach, api):
    api.create_topic("Biology", ["Cells", "Plants"])
    api.answers += SAVED_10
    assert coach(typed="") == (
        0,
        "Topic: Biology\n"
        "\n"
        "  Category   Correct  Answered  Score\n"
        "  Cells           10        10 100.0%\n"
        "  Plants          10        10 100.0%\n"
        "\n"
        "You have mastered Biology!\n",
        "",
    )


def test_the_end_of_the_input_stops_the_coach(coach):
    exit_code, out, err = coach(typed="")
    assert (exit_code, err) == (0, "")
    assert out.endswith(STOPPED)


def test_characters_that_the_terminal_does_not_have(coach, tmp_path, monkeypatch):
    # An old console knows neither the emoji in the topic nor the arrow in the file name.
    notes = tmp_path / "notes.md"
    notes.write_text(NOTES.replace("Biology", "Biology \U0001f331"), encoding="utf-8")
    out, err = [io.TextIOWrapper(io.BytesIO(), encoding="cp1252") for _ in range(2)]
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.setattr(sys, "stderr", err)

    assert coach(notes)[0] == 0
    assert coach("\u2192.md")[0] == 3

    out.seek(0)
    err.seek(0)
    assert "Topic: Biology ? (new)" in out.read()
    assert "?.md" in err.read()


# The command line


@pytest.mark.parametrize(
    "arguments", [[], ["a.md", "b.md"], ["a.md", "--model"], ["a.md", "--help-me"]], ids=repr
)
def test_a_wrong_command_line_shows_the_usage(coach, steps, capsys, arguments):
    with pytest.raises(SystemExit) as caught:
        program.main(arguments)
    assert caught.value.code == 2
    assert "usage: python -m coach" in capsys.readouterr().err
    assert steps == []


@pytest.mark.parametrize(
    "arguments, name", [([], "qwen3.5:4b"), (["--model", "gemma3:1b"], "gemma3:1b")]
)
def test_the_model_is_checked_and_used(coach, tmp_path, monkeypatch, arguments, name):
    names = []
    monkeypatch.setattr(program, "check_ollama", names.append)
    monkeypatch.setattr(program, "CoachModel", names.append)
    coach(tmp_path / "notes.md", *arguments)
    assert names == [name, name]


def test_where_the_files_are(monkeypatch):
    assert program.MASTERY_FOLDER == PROJECT.parent / "mastery-api"
    assert program.MASTERY_LOG == PROJECT / "mastery-api.log"

    monkeypatch.delenv("COACH_SESSIONS", raising=False)
    assert program.session_path() == PROJECT / "sessions.sqlite"
    monkeypatch.setenv("COACH_SESSIONS", "")
    assert program.session_path() == PROJECT / "sessions.sqlite"
    monkeypatch.setenv("COACH_SESSIONS", "C:\\other\\file.sqlite")
    assert program.session_path() == Path("C:\\other\\file.sqlite")


# The order of the checks. Mastery API comes last, because a topic can never be deleted there.


def test_the_order_when_everything_is_fine(coach, steps, tmp_path, monkeypatch):
    real = {name: getattr(program, name) for name in ["load_notes", "open_sessions", "open_topic"]}
    for name in real:

        def call(*arguments, name=name, **options):
            steps.append(name)
            return real[name](*arguments, **options)

        monkeypatch.setattr(program, name, call)
    monkeypatch.setattr(program, "mastery_server", noting_server(steps))

    coach()

    assert steps == [
        *["exercise"] * 4,
        "load_notes",
        "open_sessions",
        "Ollama",
        "Mastery API",
        "server starts",
        "open_topic",
        "model",
        "server stops",
    ]


def noting_server(steps):
    """Stands in for mastery_server when it has to start the server."""

    class Server:
        def __init__(self, api, folder, log_path, on_start):
            self.on_start = on_start

        def __enter__(self):
            steps.append("server starts")
            self.on_start()

        def __exit__(self, *error):
            steps.append("server stops")

    return Server


def test_starting_the_server_is_announced(coach, monkeypatch):
    assert "Starting Mastery API...\n" not in coach()[1]
    monkeypatch.setattr(program, "mastery_server", noting_server([]))
    assert coach()[1].startswith("Starting Mastery API...\nTopic: Biology\n")


# Errors


@pytest.mark.parametrize("number", [1, 2, 3, 4])
def test_an_exercise_that_is_not_started(coach, steps, monkeypatch, number):
    monkeypatch.setattr(program, "is_untouched", lambda asked: asked == number)
    exit_code, out, err = coach("missing.md")  # the exercises are checked before the notes
    assert (exit_code, out, steps) == (4, "", [])
    assert err.startswith(f"Error: Exercise {number} is not started")
    assert f"exercises\\ex{number}_lesson.md" in err
    assert "python -m exercises" in err
    assert "git switch reference-solution" in err


def test_notes_that_cannot_be_used(coach, steps, tmp_path):
    exit_code, out, err = coach("missing.md")
    assert (exit_code, out) == (3, "")
    assert err.startswith("Error: missing.md: ")
    assert steps == ["exercise"] * 4
    assert not (tmp_path / "sessions.sqlite").exists()  # the next check has not begun


MANY_CATEGORIES = "".join(f"## Category {number}\nText.\n" for number in range(51))


@pytest.mark.parametrize(
    "content, words",
    [
        (b"x" * 1_000_001, ["too large"]),
        ("## Caf\u00e9\nText.".encode("cp1252"), ["UTF-8"]),
        (b"Only text.", ["##"]),
        (MANY_CATEGORIES.encode(), ["50"]),
        (b"# Biology\n## " + b"x" * 101 + b"\nText.", ["100", "Line 2"]),
        (b"## Cells\nText.\n## cells\nText.", ["Cells", "1", "3"]),
        (b"## Cells\n\n## Plants\nText.", ["Cells", "Line 1"]),
        (b"## Cells\n```\ncode\n## Plants\nText.", ["Line 2", "never ends"]),
    ],
    ids=[
        "too large",
        "another encoding",
        "no category",
        "51 categories",
        "long name",
        "equal headings",
        "empty section",
        "code block never ends",
    ],
)
def test_every_problem_in_the_notes(coach, steps, tmp_path, content, words):
    notes = tmp_path / "bad.md"
    notes.write_bytes(content)
    exit_code, out, err = coach(notes)
    assert (exit_code, out) == (3, "")
    assert err.startswith(f"Error: {notes}: ")
    for word in words:
        assert word in err
    assert steps == ["exercise"] * 4  # neither Ollama nor Mastery API was asked


def test_a_second_coach(coach, steps, tmp_path):
    with open_sessions(tmp_path / "sessions.sqlite"):
        exit_code, out, err = coach()
    assert (exit_code, out) == (7, "")
    assert "already running" in err
    assert steps == ["exercise"] * 4


def test_the_database_of_another_program_that_is_in_use(coach, steps, tmp_path):
    path = tmp_path / "sessions.sqlite"
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("CREATE TABLE topics (name TEXT)")
        connection.execute("BEGIN EXCLUSIVE")
        exit_code, out, err = coach()
    assert (exit_code, out) == (7, "")
    assert "already running" in err
    assert str(path) in err
    assert "another program uses this file" in err
    assert "COACH_SESSIONS" in err
    assert steps == ["exercise"] * 4


def test_a_broken_session_file(coach, steps, tmp_path):
    path = tmp_path / "sessions.sqlite"
    path.write_text("These are my notes, not a database.")
    exit_code, out, err = coach()
    assert (exit_code, out) == (7, "")
    assert str(path) in err
    assert "COACH_SESSIONS" in err
    assert steps == ["exercise"] * 4
    assert path.read_text() == "These are my notes, not a database."


def test_the_database_of_another_program(coach, steps, tmp_path):
    path = tmp_path / "sessions.sqlite"
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("CREATE TABLE topics (name TEXT)")
    before = path.read_bytes()
    exit_code, out, err = coach()
    assert (exit_code, out) == (7, "")
    assert str(path) in err
    assert steps == ["exercise"] * 4
    assert path.read_bytes() == before


@pytest.mark.parametrize(
    "is_installed, reply, model, words",
    [
        (False, httpx.ConnectError("refused"), "a:1b", "https://ollama.com/download"),
        (True, httpx.ConnectError("refused"), "a:1b", "Start menu"),
        (True, httpx.Response(200, text="<html>"), "a:1b", "11434"),
        (True, httpx.Response(200, json={"models": []}), "a:1b", "ollama pull a:1b"),
        (True, httpx.Response(200, json={"models": []}), "a:1b-cloud", "cloud"),
    ],
    ids=["not installed", "not running", "another program", "no such model", "cloud model"],
)
def test_ollama_does_not_work(
    coach, steps, tmp_path, monkeypatch, is_installed, reply, model, words
):
    def answer(request):
        if isinstance(reply, Exception):
            raise reply
        return reply

    transport = httpx.MockTransport(answer)
    monkeypatch.setattr("coach.model.is_ollama_installed", lambda: is_installed)
    monkeypatch.setattr(program, "check_ollama", lambda name: check_ollama(name, transport))

    exit_code, out, err = coach(tmp_path / "notes.md", "--model", model)
    assert (exit_code, out) == (5, "")
    assert err.startswith("Error: ")
    assert words in err
    assert "Mastery API" not in steps


def test_mastery_api_does_not_work(coach, api, monkeypatch):
    # The folder of Mastery API does not exist in these tests.
    monkeypatch.setattr(api, "is_running", lambda: False)
    exit_code, out, err = coach()
    assert (exit_code, out) == (6, "")
    assert "mastery-api" in err


def test_the_headings_have_changed(coach, api):
    api.create_topic("Biology", ["Cells", "Genetics"])
    exit_code, out, err = coach()
    assert (exit_code, out) == (3, "")
    assert "Only in your notes: Plants" in err
    assert api.answers == []


@pytest.mark.parametrize(
    "error, exit_code",
    [
        (ModelError("The connection to Ollama was lost. Run the same command."), 5),
        (MasteryError("The connection to Mastery API was lost. Run the same command."), 6),
    ],
    ids=["model", "Mastery API"],
)
def test_an_error_during_the_session(coach, monkeypatch, error, exit_code):
    monkeypatch.setattr(program, "run_session", raises(error))
    stopped = []
    monkeypatch.setattr(program, "mastery_server", noting_server(stopped))
    result = coach()
    assert (result[0], result[2]) == (exit_code, f"Error: {error}\n")
    assert "Stopped" not in result[1]
    assert stopped == ["server starts", "server stops"]


def test_a_bug_shows_where_it_happened(coach, monkeypatch):
    # Python prints a traceback for it, and ends with exit code 1.
    monkeypatch.setattr(program, "run_session", raises(ZeroDivisionError()))
    with pytest.raises(ZeroDivisionError):
        coach()


def test_a_copy_of_the_checkpointer_is_accepted(coach, monkeypatch):
    """LangGraph makes one if the environment variable LANGGRAPH_STRICT_MSGPACK is true."""

    def build_with_a_copy(nodes, checkpointer):
        return graph_with_one_question(nodes, copy.copy(checkpointer))

    monkeypatch.setattr("exercises.ex4_build_graph.build_graph", build_with_a_copy)
    exit_code, out, err = coach()
    assert (exit_code, err) == (0, "")
    assert out.endswith(STOPPED)
    assert "Continuing where you stopped." in coach()[1]


# A mistake in an exercise


def graph_with_exercise_1(pick_category):
    """Stands in for build_graph, but runs a function for exercise 1 and then asks a question."""

    def build(nodes, checkpointer):
        steps = [
            ("look", nodes.check_progress),
            ("pick_category", pick_category),
            ("write_question", nodes.write_question),
            ("ask", lambda state: interrupt(QUESTION)),
        ]
        return (
            StateGraph(CoachState)
            .add_sequence(steps)
            .add_edge(START, "look")
            .add_edge("ask", END)
            .compile(checkpointer=checkpointer)
        )

    return build


def check_hint(error, tmp_path):
    """Check that the traceback ends with what the student can do, and says it only once."""
    [hint] = [note for note in error.__notes__ if "exercise" in note]
    assert error.__notes__[-1] == hint
    assert ".venv\\Scripts\\python -m exercises\n" in hint
    assert f"delete the session file:\n  {tmp_path / 'sessions.sqlite'}\n" in hint


def test_a_corrected_exercise_fails_until_the_session_file_is_deleted(
    coach, tmp_path, monkeypatch
):
    def start_with(pick_category):
        build = graph_with_exercise_1(pick_category)
        monkeypatch.setattr("exercises.ex4_build_graph.build_graph", build)
        return coach()

    with pytest.raises(KeyError, match="category"):
        start_with(lambda state: None)  # the student forgot "return"

    # Exercise 1 is corrected, but its wrong result is saved, and the coach goes on after it.
    with pytest.raises(KeyError, match="category") as caught:
        start_with(lambda state: {"category": "Cells"})
    check_hint(caught.value, tmp_path)

    (tmp_path / "sessions.sqlite").unlink()  # this is what the hint says
    exit_code, out, err = start_with(lambda state: {"category": "Cells"})
    assert (exit_code, err) == (0, "")
    assert out.endswith("[Cells] What is a nucleus?\nYour answer (/quit to stop): " + STOPPED)


def graph_that_ends_at_once(nodes, checkpointer):
    return (
        StateGraph(CoachState)
        .add_node("look", nodes.check_progress)
        .add_edge(START, "look")
        .add_edge("look", END)
        .compile(checkpointer=checkpointer)
    )


@pytest.mark.parametrize(
    "build_graph, error",
    [
        (raises(ValueError("Found edge ending at unknown node")), ValueError),
        (lambda nodes, checkpointer: None, AttributeError),
        (lambda nodes, checkpointer: graph_with_one_question(nodes, None), RuntimeError),
        (lambda nodes, checkpointer: graph_with_one_question(nodes, InMemorySaver()), RuntimeError),
        (graph_that_ends_at_once, RuntimeError),
    ],
    ids=[
        "an error",
        "nothing returned",
        "no checkpointer",
        "another checkpointer",
        "a graph that ends too early",
    ],
)
def test_a_wrong_exercise_4_brings_the_hint(coach, tmp_path, monkeypatch, build_graph, error):
    monkeypatch.setattr("exercises.ex4_build_graph.build_graph", build_graph)
    with pytest.raises(error) as caught:
        coach()
    check_hint(caught.value, tmp_path)


def test_an_exercise_that_cannot_be_imported_brings_the_hint(coach, tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "exercises.ex4_build_graph", None)
    with pytest.raises(ImportError) as caught:
        coach()
    check_hint(caught.value, tmp_path)


# Ctrl+C. The two prompts are in test_screen.py.


@pytest.mark.parametrize(
    "name", ["load_notes", "open_sessions", "check_ollama", "mastery_server", "open_topic"]
)
def test_ctrl_c_before_the_session(coach, monkeypatch, name):
    monkeypatch.setattr(program, name, raises(KeyboardInterrupt()))
    assert coach() == (0, "Stopped.\n", "")


def test_ctrl_c_while_the_coach_works(coach, monkeypatch):
    monkeypatch.setattr(program, "run_session", raises(KeyboardInterrupt()))
    exit_code, out, err = coach()
    assert (exit_code, err) == (0, "")
    assert out.endswith(STOPPED)


CTRL_C_DURING_IMPORT = """
import runpy, sys

class CtrlC:
    def find_spec(self, name, path=None, target=None):
        if name == "langgraph":
            raise KeyboardInterrupt

sys.meta_path.insert(0, CtrlC())
runpy.run_module("coach", run_name="__main__")
"""


def test_ctrl_c_while_the_packages_are_loading():
    result = subprocess.run(
        [sys.executable, "-c", CTRL_C_DURING_IMPORT], cwd=PROJECT, capture_output=True, text=True
    )
    assert (result.returncode, result.stdout, result.stderr) == (0, "Stopped.\n", "")


# If Ctrl+C comes while LangGraph starts a thread, nobody tells that thread to end. Python would
# wait for it forever. Here it ends by itself after a minute, so a failed test leaves nothing behind.
# The first check of main() stands in for the moment, because the rest needs Ollama.
END_WITH_A_WAITING_THREAD = """
import runpy, threading
from coach.errors import ExerciseError
from exercises import status

def first_check(number):
    threading.Thread(target=threading.Event().wait, args=[60]).start()
    raise {error}

status.is_untouched = first_check
runpy.run_module("coach", run_name="__main__")
"""


@pytest.mark.parametrize(
    "error, exit_code, out, err",
    [
        ("KeyboardInterrupt", 0, "Stopped.\n", ""),
        ("ExerciseError('Not started')", 4, "", "Error: Not started\n"),
    ],
    ids=["Ctrl+C", "an expected error"],
)
def test_the_program_ends_although_a_thread_still_waits(error, exit_code, out, err):
    code = END_WITH_A_WAITING_THREAD.replace("{error}", error)
    result = subprocess.run(
        [sys.executable, "-c", code, "notes.md"],
        cwd=PROJECT,
        capture_output=True,
        text=True,
        timeout=40,
    )
    assert (result.returncode, result.stdout, result.stderr) == (exit_code, out, err)


BUG = """
import runpy
from exercises import status

def first_check(number):
    print("This is still shown.")
    raise ZeroDivisionError

status.is_untouched = first_check
runpy.run_module("coach", run_name="__main__")
"""


def test_a_bug_in_the_real_program_shows_a_traceback():
    result = subprocess.run(
        [sys.executable, "-c", BUG, "notes.md"], cwd=PROJECT, capture_output=True, text=True
    )
    assert (result.returncode, result.stdout) == (1, "This is still shown.\n")
    assert result.stderr.startswith("Traceback (most recent call last):\n")
    assert result.stderr.endswith("\nZeroDivisionError\n")


def test_the_real_program_with_the_real_exercises():
    # On main the exercises are untouched, so this is what a new student sees first.
    result = subprocess.run(
        [sys.executable, "-m", "coach", "missing.md"], cwd=PROJECT, capture_output=True, text=True
    )
    not_started = [number for number in EXERCISES if is_untouched(number)]
    if not_started:
        assert result.returncode == 4
        assert f"Exercise {not_started[0]} is not started" in result.stderr
    else:
        assert result.returncode == 3
        assert "missing.md" in result.stderr
    assert result.stdout == ""
    assert "Traceback" not in result.stderr
