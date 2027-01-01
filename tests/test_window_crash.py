"""Kills the program at each moment of "The program is killed" in docs/window/design.md."""

import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from window.data import Data
from window.study import change_grade, find_answer_to_grade, find_question_to_write, get_study
from window.study import start_run
from window.topics import get_home
from window_fakes import DAY, MODEL, add_notes, read, take_step

PROJECT = Path(__file__).parent.parent

# The notes have 2 facts, so the practice has 4 questions, and the round one choice and one typed
# question. For each moment: what is on the screen afterwards, and how many answers are saved.
KILLED = {
    # A question is being written, then it is on the screen
    "before round 1 write": ("round", 0, "question is missing", 4),
    "after round 1 write": ("round", 0, "open", 4),
    # Just before and just after an answer is saved
    "before round 1 answer": ("round", 0, "open", 4),
    "after round 1 answer": ("round", 0, "graded", 5),
    "before round 2 answer": ("round", 1, "open", 5),
    "after round 2 answer": ("round", 1, "grading", 6),
    # A typed answer is being graded, then the grade is on the screen
    "before round 2 grade": ("round", 1, "grading", 6),
    "after round 2 grade": ("round", 1, "graded", 6),
    # During "Next question"
    "before round 1 next": ("round", 0, "graded", 5),
    "after round 1 next": ("round", 1, "question is missing", 5),
    # During "Next question" at the end of the practice
    "before practice 4 next": ("practice", 3, "graded", 4),
    "after practice 4 next": ("round", 0, "question is missing", 4),
    # During the last "Next question"
    "before round 2 next": ("round", 1, "graded", 6),
    "after round 2 next": ("mastered", 6),
    # The other saves
    "before notes": ("no topic", 0),
    "after notes": ("not opened", 0),
    "before start": ("not opened", 0),
    "after start": ("practice", 0, "question is missing", 0),
}


def run_child(path, moment):
    """Run window_crash_child.py and return its exit code and its output."""
    result = subprocess.run(
        [sys.executable, PROJECT / "tests" / "window_crash_child.py", path, moment],
        env=os.environ | {"PYTHONPATH": str(PROJECT)},  # where it finds coach and window
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=60,
    )
    return result.returncode, result.stdout


@pytest.fixture(scope="module")
def killed_files(tmp_path_factory):
    """Kill the program once at every moment. Return the files it has left behind."""
    folder = tmp_path_factory.mktemp("killed")
    files = {moment: folder / f"{moment}.sqlite" for moment in KILLED}
    with ThreadPoolExecutor(max_workers=6) as pool:
        ends = dict(zip(KILLED, pool.map(run_child, files.values(), files)))
    assert ends == {moment: (9, "") for moment in KILLED}  # each one really ended there
    return files


def describe(data):
    """Say what the student sees, and how many answers are saved."""
    [[answers]] = read(data, "SELECT count(*) FROM questions WHERE given IS NOT NULL")
    topics = get_home(data, MODEL, DAY)["topics"]
    if not topics:
        return "no topic", answers
    if topics[0]["parts"][0]["mastered"]:
        return "mastered", answers
    study = get_study(data, MODEL)
    if study["stage"] == "none":
        return "not opened", answers

    run = study["run"]
    state = "question is missing" if run["waiting"] == "question" else run["question"]["state"]
    return run["type"], run["position"], state, answers


@pytest.mark.parametrize("moment", KILLED)
def test_a_killed_program_goes_on_at_the_same_place(killed_files, moment):
    data = Data(killed_files[moment])
    assert describe(data) == KILLED[moment]

    # The worker finds the same work again.
    state = KILLED[moment][-2]
    assert (find_answer_to_grade(data) is not None) == (state == "grading")
    if state == "question is missing":
        assert find_question_to_write(data) is not None
    if moment == "after round 2 grade":
        question_id = get_study(data, MODEL)["run"]["question"]["id"]
        for grade in (False, True):  # the student can still change it
            study = change_grade(data, MODEL, question_id, grade)
            assert study["run"]["question"]["correct"] is grade

    # Then the student goes on to the end. Every question must have been answered once.
    if state == "no topic":
        add_notes(data, Cells=2)
    if state in ("no topic", "not opened"):
        [[part_id]] = read(data, "SELECT id FROM parts")
        start_run(data, MODEL, DAY, part_id, "practice")
    study = get_study(data, MODEL)
    while study["stage"] == "question":
        study = take_step(data, study)
    assert describe(data) == ("mastered", 6)
    [part] = get_home(data, MODEL, DAY)["topics"][0]["parts"]
    assert (part["last_right"], part["last_total"], part["comes_back_in"]) == (2, 2, 3)
    data.close()
