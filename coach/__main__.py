"""Starts the coach: python -m coach notes\\sample.md"""

import argparse
import os
import sys
from pathlib import Path

try:
    from langgraph.checkpoint.sqlite import SqliteSaver

    from coach.errors import CoachError, ExerciseError
    from coach.mastery import MasteryApi, open_topic
    from coach.model import CoachModel, check_ollama
    from coach.nodes import Nodes
    from coach.notes import Notes, load_notes
    from coach.screen import Screen
    from coach.server import mastery_server
    from coach.session import open_sessions, run_session, session_id
    from coach.state import Progress
    from exercises.status import EXERCISES, is_untouched
except KeyboardInterrupt:
    # Loading LangGraph and LangChain takes a few seconds. Ctrl+C is no error then either.
    print("Stopped.")
    sys.exit(0)

PROJECT = Path(__file__).parent.parent
MASTERY_FOLDER = PROJECT.parent / "mastery-api"
MASTERY_LOG = PROJECT / "mastery-api.log"

DEFAULT_MODEL = "qwen3.5:4b"


def main(argv: list[str] | None = None) -> int:
    """Run the coach and return its exit code."""
    for stream in (sys.stdout, sys.stderr):
        # Show "?" for a character that the terminal does not have, instead of failing.
        stream.reconfigure(errors="replace")

    arguments = read_command_line(argv)
    try:
        run_coach(arguments.notes, arguments.model)
    except KeyboardInterrupt:
        print("Stopped.")
    except CoachError as error:
        print(f"Error: {error}", file=sys.stderr)
        return error.exit_code
    # Every other error is a bug or a mistake in an exercise. Python shows where it happened.
    return 0


def read_command_line(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="python -m coach", description="Asks you questions about your own notes."
    )
    parser.add_argument("notes", type=Path, help="your notes, for example notes\\sample.md")
    parser.add_argument(
        "--model",
        metavar="NAME",
        default=DEFAULT_MODEL,
        help="the Ollama model to use (without it: %(default)s)",
    )
    return parser.parse_args(argv)


def run_coach(notes_path: Path, model_name: str) -> None:
    """Check that everything is ready, then study.

    Mastery API comes last. A topic can never be deleted there, so nothing may be created before
    all other checks have passed.
    """
    check_exercises()
    notes = load_notes(notes_path)
    with open_sessions(session_path()) as saver:
        check_ollama(model_name)
        api = MasteryApi()
        with mastery_server(api, MASTERY_FOLDER, MASTERY_LOG, on_start=show_starting):
            progress, is_new = open_topic(
                api, notes, on_create=lambda: prepare_new_topic(notes, saver)
            )
            screen = Screen()
            show_start(notes, progress, is_new, screen)
            study(Nodes(notes, CoachModel(model_name), api), saver, progress["topic"], screen)


def check_exercises() -> None:
    """Raise ExerciseError if the student has not started one of the exercises."""
    for number in EXERCISES:
        if is_untouched(number):
            raise ExerciseError(
                f"Exercise {number} is not started, and the coach needs all of them.\n"
                f"Read exercises\\ex{number}_lesson.md. This command checks your exercises:\n"
                "  .venv\\Scripts\\python -m exercises\n"
                "To use the finished coach now, switch to the branch with the solutions:\n"
                "  git switch reference-solution"
            )


def session_path() -> Path:
    return Path(os.environ.get("COACH_SESSIONS") or PROJECT / "sessions.sqlite")


def show_starting() -> None:
    print("Starting Mastery API...")


def prepare_new_topic(notes: Notes, saver: SqliteSaver) -> None:
    """Do what has to come just before a new topic is created."""
    # If the topic is new but has a session, the student has deleted mastery.db to start again
    # from zero. That session could ask about a heading that the notes no longer have. Drop it
    # before the topic is created: if the coach stops in between, the next start finds no topic
    # and gets here again.
    saver.delete_thread(session_id(notes.topic))

    title = notes.title_in_properties
    if title is not None and title.casefold() != notes.topic.casefold():
        print(
            f'Note: "# {title}" stands between two lines of ---, so it is not '
            "the topic.\n"
            "The topic is the file name. To change that, move the title below the second ---."
        )


def show_start(notes: Notes, progress: Progress, is_new: bool, screen: Screen) -> None:
    """Show the topic, and the results so far."""
    print(f"Topic: {progress['topic']}{' (new)' if is_new else ''}")
    if notes.has_intro:
        print("Note: text before the first ## heading is not used for questions.")
    if not progress["mastered"]:  # otherwise the session ends at once, with the same table
        print("The first reply can take a minute while the model loads.")
        screen.show_progress(progress)


def study(nodes: Nodes, saver: SqliteSaver, topic: str, screen: Screen) -> None:
    """Connect the graph and run the session."""
    try:
        # Imported here and not at the top, so a mistake in an exercise breaks only the tests that
        # need it.
        from exercises.ex4_build_graph import build_graph

        graph = build_graph(nodes, saver)
        # Without this check, run_session() could blame the session file for the mistake.
        # LangGraph may keep a copy of the saver, but the copy has the same connection.
        if getattr(graph.checkpointer, "conn", None) is not saver.conn:
            raise RuntimeError("The graph does not use the checkpointer that build_graph got.")
        is_mastered = run_session(graph, topic, screen)
    except KeyboardInterrupt:  # Ctrl+C while the coach was working, not at a question
        is_mastered = False
    except CoachError:
        raise  # main() shows its message, which already says what to do
    except Exception as error:
        error.add_note(exercise_hint())  # Python shows it below the traceback
        raise
    if not is_mastered:
        print("Stopped. Your place is saved. Run the same command to continue.")


def exercise_hint() -> str:
    """Say what the student can do if a mistake in an exercise has caused an error.

    What a wrong exercise returned is saved, and the next start goes on from there. So the error
    can stay after the exercise is corrected, until the session file is deleted.
    """
    return (
        "This can come from a mistake in an exercise. To find it, run:\n"
        "  .venv\\Scripts\\python -m exercises\n"
        "If all of them pass and this error stays, delete the session file:\n"
        f"  {session_path()}\n"
        "You only lose the waiting question, not the answers that are already counted."
    )


if __name__ == "__main__":
    exit_code = main()
    # Not sys.exit(), because Python then waits for every thread. If Ctrl+C comes while LangGraph
    # starts one, nobody tells that thread to end, and the program would never end either.
    # os._exit() does not wait, but it does not write out what is still in memory, so flush first.
    # A bug does not get here: Python shows its traceback and ends with exit code 1.
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(exit_code)
