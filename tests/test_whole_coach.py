"""The whole coach: the real graph from the exercises, with a fake model, API and student."""

import json
import os
import re
import shutil
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path

import pytest
from langgraph.checkpoint.sqlite import SqliteSaver

from coach import __main__ as program
from coach.model import Grade
from coach.nodes import Nodes
from coach.notes import Notes, load_notes
from coach.screen import Screen
from coach.session import open_sessions, run_session
from fakes import CarefulStudent, FakeApi, FakeModel, FakeStudent, needs_exercises

pytestmark = needs_exercises(1, 2, 3, 4)

PROJECT = Path(__file__).parent.parent
CONTINUING = "Continuing where you stopped."

ONE_CATEGORY = Notes("Biology", {"Cells": "A cell has a nucleus."}, has_intro=False)


def run(path, student, api, notes=ONE_CATEGORY, model=None):
    """Start the coach, as after a restart: only the file and Mastery API are the same as before."""
    # Imported here and not at the top, so a mistake in an exercise breaks only these tests.
    from exercises.ex4_build_graph import build_graph

    with open_sessions(path) as saver:
        graph = build_graph(Nodes(notes, model or FakeModel(), api), saver)
        return run_session(graph, notes.topic, Screen(student.read, student.write))


def one_category_api(answers=()):
    api = FakeApi("Biology", ["Cells"])
    api.answers += answers
    return api


@pytest.fixture
def path(tmp_path):
    return tmp_path / "sessions.sqlite"


# From the first question to mastery


# With right exercises, the coach asks 70 questions. With a wrong one it may never stop, and then
# this test would run forever.
MOST_QUESTIONS = 100


class ForgetfulStudent(FakeStudent):
    """Does not know every third answer, flips every fourth grade, and notes what was confirmed."""

    def __init__(self):
        super().__init__()
        self.questions = 0
        self.confirmed = []  # (category, final grade), which is what Mastery API must have

    def read(self, prompt):
        is_early = self.questions < 12  # later, only right answers, or mastery takes very long
        if "Your answer" in prompt:
            self.questions += 1
            if self.questions > MOST_QUESTIONS:
                pytest.fail(
                    f"The coach still asks after {MOST_QUESTIONS} answers. That is more than enough "
                    "to master the topic.\nTo find out which exercise is not right yet, run: "
                    ".venv\\Scripts\\python -m exercises"
                )
            line = "I don't know" if is_early and self.questions % 3 == 0 else "right"
        else:
            line = "f" if is_early and self.questions % 4 == 0 else "s"
            category = re.search(r"\[(.+)\]", "\n".join(self.screen[-6:]))[1]
            shown = "The coach says: CORRECT" in self.screen[-3:]
            self.confirmed.append((category, shown if line == "s" else not shown))
        self.lines.append(line)
        return super().read(prompt)


def test_a_session_from_the_first_question_to_mastery(path):
    notes = load_notes(PROJECT / "notes" / "sample.md")
    student, api, model = ForgetfulStudent(), FakeApi(notes.topic, notes.sections), FakeModel()

    assert run(path, student, api, notes, model) is True

    assert api.answers == student.confirmed
    assert {correct for category, correct in api.answers} == {True, False}
    assert api.get_progress(notes.topic)["mastered"] is True
    assert student.screen[-1] == "You have mastered Photosynthesis!"

    # One question at a time: every question has its answer, its grade and its confirmation
    # before the next one comes.
    kinds = ["Writing", "[", "Your answer", "Grading", "The coach says", "s = save", "Saved as"]
    steps = [kind for line in student.screen for kind in kinds if line.startswith(kind)]
    assert steps == kinds * student.questions

    # Every question came from the notes of its own category.
    assert all(text == notes.sections[category] for category, text, asked in model.questions)

    # Nothing is left to continue. The next start sees at once that the topic is mastered.
    again = FakeStudent()
    assert run(path, again, api, notes) is True
    assert again.screen[-1] == "You have mastered Photosynthesis!"
    assert CONTINUING not in again.screen


class SampleModel(FakeModel):
    """Gives the question and the grade of the example in docs/design.md."""

    def write_question(self, category, notes, already_asked):
        return "Where do the light reactions happen?"

    def grade_answer(self, notes, question, answer):
        explanation = "Your notes say they happen in the thylakoid membranes, not in the stroma."
        return Grade(explanation=explanation, correct=False)


def test_the_first_session_looks_as_in_the_design(tmp_path, monkeypatch, capsys):
    design = (PROJECT / "docs" / "design.md").read_text(encoding="utf-8")
    example = design.partition("### A first session")[2].split("```")[1].strip()

    student = FakeStudent("in the stroma", "s", "/quit")

    def read(prompt):
        line = student.read(prompt)
        print(prompt + line)  # a real terminal shows what is typed
        return line

    @contextmanager
    def starting_server(api, folder, log_path, on_start):
        on_start()
        yield

    monkeypatch.setenv("COACH_SESSIONS", str(tmp_path / "sessions.sqlite"))
    monkeypatch.setattr(program, "check_ollama", lambda name: None)
    monkeypatch.setattr(program, "mastery_server", starting_server)
    monkeypatch.setattr(program, "MasteryApi", FakeApi)
    monkeypatch.setattr(program, "CoachModel", lambda name: SampleModel())
    monkeypatch.setattr(program, "Screen", lambda: Screen(read))

    assert program.main([str(PROJECT / "notes" / "sample.md")]) == 0
    assert capsys.readouterr().out.startswith(example + "\n")


# Stopping and continuing


@pytest.mark.parametrize("stop", ["/quit", KeyboardInterrupt(), EOFError()], ids=repr)
def test_stopping_at_both_prompts(path, stop):
    api = one_category_api()

    student = FakeStudent(stop)
    assert run(path, student, api) is False
    question = student.screen[3]
    assert question == "[Cells] Question 1 about Cells?"

    student = FakeStudent("wrong", stop)
    assert run(path, student, api) is False
    assert student.screen[:4] == ["", CONTINUING, "", question]
    grade = ["", "The coach says: NOT CORRECT", "Your notes say something else."]
    assert student.screen[6:9] == grade
    assert api.answers == []  # a grade is saved only after s or f

    student = FakeStudent("f", "/quit")
    assert run(path, student, api) is False
    assert student.screen[:4] == ["", CONTINUING, "", question]
    assert student.screen[4:8] == ["Your answer: wrong", *grade]
    assert "Saved as correct. Cells: 1 of 1 correct." in student.screen
    assert api.answers == [("Cells", True)]


class CtrlC:
    """Presses Ctrl+C once: before or after one call of the methods it watches."""

    def __init__(self, press_at):
        self.press_at = press_at
        self.moments = 0

    def watch(self, thing, *names):
        for name in names:
            setattr(thing, name, self.interrupted(getattr(thing, name)))

    def interrupted(self, function):
        def call(*arguments):
            self.moment()
            result = function(*arguments)
            self.moment()
            return result

        return call

    def moment(self):
        self.moments += 1
        if self.moments == self.press_at:
            raise KeyboardInterrupt


def check_nothing_was_lost(api, *students):
    """One answer was saved, once, and the student had to type at most one line again."""
    assert api.answers == [("Cells", False)]
    typed = [line for student in students for line in student.typed if line != "/quit"]
    assert typed in (["right", "f"], ["right", "right", "f"], ["right", "f", "f"])


def test_ctrl_c_at_any_moment(tmp_path):
    press_at = 0
    was_pressed = True
    while was_pressed:  # until the run is over before the moment comes
        press_at += 1
        api, model, student = one_category_api(), FakeModel(), CarefulStudent()
        ctrl_c = CtrlC(press_at)
        ctrl_c.watch(student, "read", "write")
        ctrl_c.watch(api, "get_progress", "record_answer")
        ctrl_c.watch(model, "write_question", "grade_answer")
        path = tmp_path / f"{press_at}.sqlite"
        try:
            run(path, student, api, model=model)
        except KeyboardInterrupt:
            pass  # main() prints "Stopped." here
        was_pressed = ctrl_c.moments >= press_at

        student_later = CarefulStudent()
        run(path, student_later, api)
        check_nothing_was_lost(api, student, student_later)
    assert press_at > 30  # otherwise the loop has missed most of the moments


# Killing the program


def test_a_kill_between_any_two_writes(tmp_path, monkeypatch):
    """What is on the disk at each moment is what a killed program leaves behind.

    So we copy it before every write, and start the coach from each of the copies.
    """
    moments = []  # (copy of the session file, answers in Mastery API, student)
    folder = tmp_path / "running"
    folder.mkdir()
    api, student = one_category_api(), CarefulStudent()
    lock = threading.Lock()  # LangGraph writes from several threads

    def copy_first(write):
        def copy_and_write(*arguments):
            with lock:
                copy = tmp_path / str(len(moments))
                shutil.copytree(folder, copy)
                typed = CarefulStudent()
                typed.typed = list(student.typed)
                moments.append((copy, list(api.answers), typed))
                return write(*arguments)

        return copy_and_write

    for name in ["put", "put_writes"]:
        monkeypatch.setattr(SqliteSaver, name, copy_first(getattr(SqliteSaver, name)))
    run(folder / "sessions.sqlite", student, api)
    monkeypatch.undo()
    assert len(moments) > 20

    for copy, answers, student_before in moments:
        api, student = one_category_api(answers), CarefulStudent()
        run(copy / "sessions.sqlite", student, api)
        check_nothing_was_lost(api, student_before, student)
        check_grades_come_with_their_question(student.screen)


def check_grades_come_with_their_question(screen):
    """Without the question on the screen, the student could not decide between s and f."""
    kinds = ["[Cells] Question 1", "Your answer", "The coach says"]
    shown = [kind for line in screen for kind in kinds if line.startswith(kind)]
    if "The coach says" in shown:  # otherwise the grade was confirmed before the stop
        assert shown[:3] == kinds


# The rows of "What happens if the program is killed" in docs/design.md, in a real process. After
# each: what the next start shows first. "During the POST, and it never took effect" is the same
# as "before the POST", because the coach never learns the difference.
SAME_QUESTION = "[Cells] Question 1 about Cells?"
SAME_GRADE = [SAME_QUESTION, "Your answer: right", "The coach says: CORRECT"]
SAVED = "Saved as not correct. Cells: 0 of 1 correct."
KILLED = {
    "question on screen": [SAME_QUESTION],
    "answer typed, but not saved": [SAME_QUESTION],
    "grading": ["Grading...", *SAME_GRADE],
    "grade on screen": SAME_GRADE,
    "before the POST": [SAVED],
    "POST finished, but no reply yet": [SAVED],
    "after the POST": [SAVED],
}


def run_process(folder, *moment):
    """Run crash_child.py, and return its exit code and its output."""
    result = subprocess.run(
        [sys.executable, PROJECT / "tests" / "crash_child.py", folder, *moment],
        env=os.environ | {"PYTHONPATH": str(PROJECT)},  # where it finds coach and exercises
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=120,
    )
    return result.returncode, result.stdout


@pytest.fixture(scope="module")
def killed_and_restarted(tmp_path_factory):
    """Kill the coach at every moment and start it again. Return the results by moment."""

    def kill_and_restart(folder, moment):
        return folder, run_process(folder, moment), run_process(folder)

    # Before the threads start, because pytest cannot make folders in several threads at once.
    folders = [tmp_path_factory.mktemp("killed") for _ in KILLED]
    # Three at once, because each process needs a few seconds to load LangGraph.
    with ThreadPoolExecutor(max_workers=3) as pool:
        return dict(zip(KILLED, pool.map(kill_and_restart, folders, KILLED)))


@pytest.mark.parametrize("moment", KILLED)
def test_a_killed_process_saves_the_answer_exactly_once(killed_and_restarted, moment):
    folder, killed, restarted = killed_and_restarted[moment]
    assert killed == (9, "")  # it really ended at this moment

    exit_code, output = restarted
    assert exit_code == 0, output
    lines = [line for line in output.splitlines() if line]
    expected = [CONTINUING, *KILLED[moment]]
    assert lines[: len(expected)] == expected
    assert json.loads((folder / "answers.json").read_text()) == [["Cells", False]]
