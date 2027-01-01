"""What the worker does next, and what it does when something goes wrong, as in the design.

Most tests call step() themselves. Only the last ones start the thread.
"""

import inspect
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from coach.errors import ModelError
from window.data import Data
from window.study import answer_question, get_study, next_question, open_part, start_run
from window.topics import delete_topic, get_home, save_settings
from window.worker import COULD_NOT_GRADE, REASONS, STATES, Worker, make_local_model
from window_fakes import DAY, MODEL, TYPED_RIGHT, FakeModel, add_notes, read, reply_to

PROJECT = Path(__file__).parent.parent
DESIGN = (PROJECT / "docs" / "window" / "design.md").read_text(encoding="utf-8")

MISSING = ModelError("", "missing")
LOST = ModelError("", "lost")
SIZE = 3_324_162_340


@pytest.fixture
def data(tmp_path):
    data = Data(tmp_path / "study.sqlite")
    yield data
    data.close()


@pytest.fixture
def model():
    return FakeModel()


@pytest.fixture
def log(tmp_path):
    return tmp_path / "errors.log"


@pytest.fixture
def worker(data, model, log):
    yield Worker(data, lambda: model, log.parent)
    # step() writes every error of our own code into it, so a test would not see it.
    assert not log.exists(), log.read_text()


def run(worker):
    """Do steps until the worker rests. Return for how many seconds it rests."""
    for _ in range(100):
        pause = worker.step()
        if pause > 0:
            return pause
    raise AssertionError("The worker never rests.")


def change_settings(data, **changes):
    save_settings(data, MODEL, DAY, **(get_home(data, MODEL, DAY)["settings"] | changes))


def start(data, part_id):
    return start_run(data, MODEL, DAY, part_id, "round")


def answer(data, right=True):
    """Answer the question on the screen."""
    question = get_study(data, MODEL)["run"]["question"]
    return answer_question(data, MODEL, question["id"], **reply_to(question, right))


def go_on(data):
    return next_question(data, MODEL, DAY, get_study(data, MODEL)["run"]["question"]["id"])


def answer_while_writing(data, worker, model):
    """Let the worker write the next question, and answer a typed one at that moment."""
    def student():
        model.while_writing = lambda: None  # only once
        answer(data)

    model.while_writing = student
    worker.step()


def count_questions(data):
    """Return how many questions are ahead, and how many are in a run."""
    [counts] = read(data, "SELECT count(*) - count(round_id), count(round_id) FROM questions")
    return counts


def facts_of_questions(data):
    return read(data, """
        SELECT text, kind, round_id IS NULL FROM questions JOIN facts ON facts.id = fact_id
        ORDER BY questions.id
    """)


# What the worker does next


def test_it_looks_for_ollama_first(data, worker, model):
    open_part(data, MODEL, add_notes(data, Cells=5)[0])
    assert worker.model_state() == MODEL | {"state": "checking"}
    worker.step()
    assert model.calls == ["check"]
    assert worker.model_state() == MODEL  # ready


def test_nothing_to_do_without_an_open_part(data, worker, model):
    add_notes(data, Cells=5)
    assert run(worker) == 5
    assert run(worker) == 5
    assert model.calls == ["check", "check"]  # it looks for Ollama after each pause


@pytest.mark.parametrize("kind, written", [("mix", "choice"), ("choice", "choice"), ("typed",) * 2])
def test_4_questions_are_written_ahead(data, worker, model, kind, written):
    open_part(data, MODEL, add_notes(data, Cells=5)[0])
    change_settings(data, kind=kind)
    assert run(worker) == 5
    assert facts_of_questions(data) == [
        (f"Cells fact number {n}", written, 1) for n in (1, 2, 3, 4)
    ]
    assert model.calls == ["check"] + ["write"] * 4


def test_a_small_part_gets_as_many_questions_as_it_has_facts(data, worker):
    open_part(data, MODEL, add_notes(data, Cells=2)[0])
    run(worker)
    assert count_questions(data) == (2, 0)


def test_what_is_saved(data, worker):
    open_part(data, MODEL, add_notes(data, Cells=1)[0])
    run(worker)
    start(data, 1)
    study = answer(data, right=False)
    question = study["run"]["question"]
    assert question["text"] == "Question 1 about Cells fact number 1?"
    assert question["options"] == ["right", "wrong 1", "wrong 2", "wrong 3"]
    assert (question["answer"], question["right_option"]) == ("right", 0)
    assert question["reason"] == "Reason 2."


def test_the_open_run_comes_before_the_questions_for_the_next_one(data, worker):
    [part_id] = add_notes(data, Cells=11)
    start(data, part_id)
    worker.step()  # only looks for Ollama
    for number in range(1, 11):
        worker.step()
        assert count_questions(data) == (0, number)
    run(worker)
    assert count_questions(data) == (4, 10)
    kinds = [kind for _, kind, _ in facts_of_questions(data)]
    assert kinds == ["choice"] * 5 + ["typed"] * 5 + ["choice"] * 4


def test_a_grade_comes_before_the_questions(data, worker, model):
    [part_id] = add_notes(data, Cells=5)
    change_settings(data, kind="typed")
    start(data, part_id)
    worker.step()
    worker.step()
    answer(data)
    model.calls.clear()

    worker.step()
    assert model.calls == ["grade"]
    question = get_study(data, MODEL)["run"]["question"]
    assert (question["state"], question["correct"]) == ("graded", True)
    assert question["feedback"] == "Your notes say it like this."
    assert count_questions(data) == (0, 1)


def test_a_grade_comes_before_the_second_request_of_a_choice(data, worker, model):
    [part_id] = add_notes(data, Cells=5)
    change_settings(data, kind="typed")
    start(data, part_id)
    while count_questions(data) != (0, 5):
        worker.step()
    change_settings(data, kind="choice")  # so the questions for the next run are choices
    model.calls.clear()
    saved_before_grade = []
    grade = model.grade

    def watched_grade(*arguments):
        saved_before_grade.append(count_questions(data))
        return grade(*arguments)

    model.grade = watched_grade
    answer_while_writing(data, worker, model)
    assert model.calls == ["write", "grade"]
    assert saved_before_grade == [(0, 5)]  # the choice was not finished yet
    assert count_questions(data) == (1, 5)
    assert get_study(data, MODEL)["run"]["question"]["state"] == "graded"


def test_the_model_gets_what_it_needs(data, worker, model):
    [part_id] = add_notes(data, Cells=2)
    change_settings(data, kind="typed")
    open_part(data, MODEL, part_id)
    got = []
    write, grade = model.write, model.grade
    model.write = lambda *args, **more: got.append(args) or write(*args, **more)
    model.grade = lambda *args: got.append(args) or grade(*args)
    facts = ["Cells fact number 1", "Cells fact number 2"]

    run(worker)
    start(data, part_id)
    answer(data)
    worker.step()
    worker.step()
    assert got == [
        ("typed", "Cells", facts, facts[0], []),
        ("typed", "Cells", facts, facts[1], []),
        (facts, facts[0], "Question 1 about Cells fact number 1?", TYPED_RIGHT),
    ]


def test_a_whole_round_with_both_kinds(data, worker):
    [part_id] = add_notes(data, Cells=5)
    open_part(data, MODEL, part_id)
    run(worker)
    study = start(data, part_id)
    while study["stage"] == "question":
        run(worker)
        answer(data)
        run(worker)
        study = go_on(data)
    assert (study["result"]["right"], study["result"]["size"]) == (5, 5)


# When it goes wrong


def test_a_fact_that_gives_no_question_is_left_out(data, worker, model):
    [part_id] = add_notes(data, Cells=5)
    start(data, part_id)
    model.bad_questions = 1
    run(worker)
    assert read(data, "SELECT position FROM facts WHERE failed = 1") == [(0,)]
    # The round still has 5 questions. One of the other facts has two different ones.
    questions = read(data, "SELECT question FROM questions WHERE round_id = 1 ORDER BY position")
    assert questions == [
        (f"Question {number} about Cells fact number {fact}?",)
        for number, fact in [(1, 2), (1, 3), (1, 4), (1, 5), (2, 2)]
    ]
    assert not worker.is_stuck()


def make_stuck(data, worker, model, **parts):
    """Start a round in the first part, where 3 facts in a row give no question."""
    part_ids = add_notes(data, **parts)
    start(data, part_ids[0])
    model.bad_questions = 3
    assert run(worker) == 5
    assert worker.is_stuck()
    return part_ids


def test_it_stops_after_3_facts_in_a_row(data, worker, model):
    make_stuck(data, worker, model, Cells=9)
    assert model.calls == ["check"] + ["write"] * 3
    assert get_study(data, MODEL, worker.is_stuck())["run"]["stuck"]
    assert worker.model_state()["state"] == "ready"  # Ollama works

    run(worker)
    assert model.calls[-1] == "check"  # it still looks for Ollama, but writes nothing


def test_try_again_starts_it_again(data, worker, model):
    make_stuck(data, worker, model, Cells=3)
    worker.check_again()
    assert not worker.is_stuck()
    run(worker)
    assert count_questions(data) == (3, 3)
    assert not worker.is_stuck()


def test_it_can_get_stuck_a_second_time(data, worker, model):
    make_stuck(data, worker, model, Cells=5)
    worker.check_again()
    model.bad_questions = 3
    run(worker)
    assert worker.is_stuck()


def test_a_good_question_in_between_counts_from_the_beginning(data, worker, model):
    start(data, add_notes(data, Cells=9)[0])
    worker.step()
    for bad_questions in (1, 1, 0, 1, 1):
        model.bad_questions = bad_questions
        worker.step()
        assert not worker.is_stuck()
    model.bad_questions = 1
    worker.step()
    assert worker.is_stuck()


def test_no_fact_is_left(data, worker, model):
    start(data, add_notes(data, Cells=2)[0])
    model.bad_questions = 2
    assert run(worker) == 5
    assert get_study(data, MODEL, worker.is_stuck())["run"]["stuck"]
    worker.check_again()
    run(worker)
    assert count_questions(data) == (2, 2)


def test_another_part_starts_it_again(data, worker, model):
    first, second = make_stuck(data, worker, model, Cells=5, Plants=5)
    open_part(data, MODEL, second)
    assert not worker.is_stuck()
    run(worker)
    assert count_questions(data) == (4, 0)

    # Something worked meanwhile, so the first part gets another chance with its other facts.
    open_part(data, MODEL, first)
    assert not worker.is_stuck()
    run(worker)
    assert get_study(data, MODEL)["run"]["waiting"] is None


def test_new_notes_start_it_again(data, worker, model):
    [part_id] = make_stuck(data, worker, model, Cells=3)
    assert add_notes(data, Cells=4) == [part_id]
    assert not worker.is_stuck()
    run(worker)
    assert count_questions(data) == (4, 0)


def test_an_answer_is_also_graded_while_it_is_stuck(data, worker, model):
    change_settings(data, kind="typed")
    start(data, add_notes(data, Cells=5)[0])
    worker.step()
    worker.step()
    model.bad_questions = 3
    run(worker)
    assert worker.is_stuck()
    answer(data)
    run(worker)
    assert get_study(data, MODEL)["run"]["question"]["correct"] is True


def test_a_grade_that_fails_3_times(data, worker, model):
    change_settings(data, kind="typed")
    start(data, add_notes(data, Cells=1)[0])
    run(worker)
    answer(data)
    model.bad_grades = 1
    run(worker)
    question = get_study(data, MODEL)["run"]["question"]
    assert (question["correct"], question["feedback"]) == (False, COULD_NOT_GRADE)
    assert COULD_NOT_GRADE in DESIGN


@pytest.mark.parametrize("reason", ["lost", "timeout", "unreadable", "ollama_error"])
def test_a_question_that_was_interrupted(data, worker, model, reason):
    [part_id] = add_notes(data, Cells=5)
    start(data, part_id)
    worker.step()
    worker.step()
    saved = read(data, "SELECT * FROM questions")
    model.problems["write"] = ModelError("", reason, "out of memory")
    assert worker.step() == 10
    assert worker.model_state()["state"] == "trouble"
    assert read(data, "SELECT * FROM questions") == saved
    assert read(data, "SELECT count(*) FROM facts WHERE failed = 1") == [(0,)]

    # Ollama is there again, but the message goes away only when a request has worked.
    model.problems.clear()
    assert worker.step() == 0
    assert model.calls[-1] == "check"
    assert worker.model_state()["state"] == "trouble"
    worker.step()
    assert worker.model_state() == MODEL
    assert count_questions(data) == (0, 2)


def test_a_problem_is_over_with_the_first_request_and_not_with_the_whole_question(
    data, worker, model
):
    open_part(data, MODEL, add_notes(data, Cells=5)[0])
    model.problems["write"] = LOST
    run(worker)
    model.problems.clear()
    worker.step()  # finds Ollama again
    seen = []
    write = model.write

    def watched_write(*arguments, between):
        def watched_between():
            seen.append(worker.model_state()["state"])
            between()
            seen.append(worker.model_state()["state"])

        return write(*arguments, between=watched_between)

    model.write = watched_write
    worker.step()
    assert seen == ["trouble", "ready"]


def test_a_problem_that_stays_is_tried_again_without_a_busy_loop(data, worker, model):
    start(data, add_notes(data, Cells=5)[0])
    model.problems["write"] = LOST
    assert [run(worker), run(worker)] == [10, 10]
    assert model.calls == ["check", "write"] * 2


def test_a_grade_that_was_interrupted(data, worker, model):
    change_settings(data, kind="typed")
    start(data, add_notes(data, Cells=5)[0])
    run(worker)
    answer(data)
    model.problems["grade"] = LOST
    assert run(worker) == 10
    question = get_study(data, MODEL)["run"]["question"]
    assert (question["state"], question["written"]) == ("grading", TYPED_RIGHT)

    model.problems.clear()
    run(worker)
    assert get_study(data, MODEL)["run"]["question"]["correct"] is True


def test_a_grade_that_is_interrupted_between_the_two_requests_of_a_choice(data, worker, model):
    change_settings(data, kind="typed")
    start(data, add_notes(data, Cells=5)[0])
    while count_questions(data) != (0, 5):
        worker.step()
    change_settings(data, kind="choice")
    model.problems["grade"] = LOST
    answer_while_writing(data, worker, model)
    assert worker.model_state()["state"] == "trouble"
    assert count_questions(data) == (0, 5)

    model.problems.clear()
    run(worker)
    assert count_questions(data) == (4, 5)
    assert get_study(data, MODEL)["run"]["question"]["correct"] is True


def test_a_problem_is_over_if_there_is_nothing_left_to_do(data, worker, model):
    open_part(data, MODEL, add_notes(data, Cells=5)[0])
    model.problems["write"] = LOST
    run(worker)
    delete_topic(data, MODEL, DAY, 1)
    run(worker)
    assert worker.model_state() == MODEL


def replace_notes(data):
    add_notes(data, Cells=3)


def delete_notes(data):
    delete_topic(data, MODEL, DAY, 1)


@pytest.mark.parametrize("change", [replace_notes, delete_notes])
@pytest.mark.parametrize("bad_questions", [0, 1])
def test_a_question_about_notes_that_are_gone_is_dropped(
    data, worker, model, change, bad_questions
):
    start(data, add_notes(data, Cells=5)[0])
    worker.step()
    model.bad_questions = bad_questions
    model.while_writing = lambda: change(data)  # before the second request
    worker.step()
    assert count_questions(data) == (0, 0)
    assert read(data, "SELECT count(*) FROM facts WHERE failed = 1") == [(0,)]


def test_an_answer_whose_topic_is_deleted_during_the_grade(data, worker, model):
    change_settings(data, kind="typed")
    start(data, add_notes(data, Cells=1)[0])
    run(worker)
    answer(data)
    grade = model.grade

    def slow_grade(*arguments):
        delete_notes(data)
        return grade(*arguments)

    model.grade = slow_grade
    assert run(worker) == 5
    assert count_questions(data) == (0, 0)


def test_the_student_opens_another_part_while_a_question_is_written(data, worker, model):
    first, second = add_notes(data, Cells=5, Plants=5)
    open_part(data, MODEL, first)
    worker.step()
    model.while_writing = lambda: open_part(data, MODEL, second)
    run(worker)
    facts = [fact for fact, _, _ in facts_of_questions(data)]
    assert facts == ["Cells fact number 1"] + [f"Plants fact number {n}" for n in (1, 2, 3, 4)]


def test_the_student_starts_a_round_while_a_question_is_written(data, worker, model):
    [part_id] = add_notes(data, Cells=5)
    open_part(data, MODEL, part_id)
    worker.step()
    model.while_writing = lambda: start(data, part_id)
    worker.step()
    study = get_study(data, MODEL)
    assert study["run"]["question"]["text"] == "Question 1 about Cells fact number 1?"


def test_the_student_changes_the_kind_while_a_question_is_written(data, worker, model):
    open_part(data, MODEL, add_notes(data, Cells=5)[0])
    worker.step()
    model.while_writing = lambda: change_settings(data, kind="typed")
    run(worker)
    # The choice stays for later, and 4 typed questions come after it.
    assert [kind for _, kind, _ in facts_of_questions(data)] == ["choice"] + ["typed"] * 4


# The state of the model


@pytest.mark.parametrize("state", ["not_installed", "not_running", "not_ollama", "missing"])
def test_states_that_the_student_can_end(data, worker, model, state):
    open_part(data, MODEL, add_notes(data, Cells=5)[0])
    model.problems["check"] = ModelError("for the terminal", state)
    assert [worker.step(), worker.step()] == [5, 5]
    assert model.calls == ["check", "check"]  # no notes are sent to a program that is not ours
    shown = worker.model_state()
    assert (shown["state"], shown["done"], shown["total"]) == (state, None, None)
    assert f"| `{state}` | **{shown['title']}.** {shown['text']} |" in DESIGN

    model.problems.clear()  # it is found without a click
    run(worker)
    assert worker.model_state() == MODEL
    assert count_questions(data) == (4, 0)


@pytest.mark.parametrize("reason", REASONS)
def test_texts_of_trouble(data, worker, model, reason):
    model.problems["check"] = ModelError("for the terminal", reason)
    assert worker.step() == 10
    shown = worker.model_state()
    assert f"| `trouble` | **{shown['title']}.** " in DESIGN
    assert shown["text"] == f"{REASONS[reason]} Your answers are saved."
    assert f"| `{reason}` | {REASONS[reason]} |" in DESIGN


@pytest.mark.parametrize(
    "words, shown",
    [
        ("out of memory", "Ollama says: out of memory."),
        ("The disk is full.\n", "Ollama says: The disk is full."),
        ("<html>" * 1000, f"Ollama says: {'<html>' * 50}."),
    ],
)
def test_the_words_of_ollama(worker, model, words, shown):
    model.problems["check"] = ModelError("for the terminal", "ollama_error", words)
    worker.step()
    assert worker.model_state()["text"] == f"{shown} Your answers are saved."


def test_every_reason_of_a_model_error_has_a_text():
    source = (PROJECT / "coach" / "model.py").read_text(encoding="utf-8")
    reasons = {part.split('"')[0] for part in source.split('reason="')[1:]}
    assert reasons == {*REASONS, *STATES, "ollama_error", "bad_replies"} - {
        "checking", "ready", "downloading", "trouble"
    }


# The download


@pytest.fixture
def without_model(data, worker, model):
    """The worker has found out that the model is missing, and a part is open."""
    open_part(data, MODEL, add_notes(data, Cells=5)[0])
    model.problems["check"] = MISSING
    worker.step()
    model.calls.clear()


def downloading(done, total):
    text = (
        "You can add notes in the meantime. If you stop or close the window, it goes on from "
        "here next time."
    )
    return {
        "state": "downloading", "title": "Downloading the model", "text": text,
        "done": done, "total": total,
    }


def test_a_download(data, worker, model, without_model):
    seen = []

    def progress():
        for done, total in [(0, 0), (1_200_000_000, SIZE), (SIZE, SIZE)]:
            yield done, total
            seen.append(worker.model_state())

    model.progress = progress()
    worker.start_download()
    assert worker.model_state() == downloading(0, None)  # at once
    worker.start_download()  # a second click
    worker.step()
    assert seen == [
        downloading(0, None), downloading(1_200_000_000, SIZE), downloading(SIZE, SIZE)
    ]

    run(worker)
    assert model.calls == ["download", "check"] + ["write"] * 4
    assert worker.model_state() == MODEL


@pytest.mark.parametrize("problem", [None, "not_running", "lost"])
def test_a_download_starts_only_if_the_model_is_missing(data, worker, model, problem):
    if problem is not None:
        model.problems["check"] = ModelError("", problem)
    worker.start_download()
    worker.step()
    state = worker.model_state()
    worker.start_download()
    worker.stop_download()
    assert worker.model_state() == state
    worker.step()
    assert "download" not in model.calls


def test_a_stop_and_going_on(data, worker, model, without_model):
    def progress():
        yield 1_200_000_000, SIZE
        worker.stop_download()
        assert worker.model_state()["state"] == "missing"  # at once
        yield 1_300_000_000, SIZE
        pytest.fail("The download goes on.")

    model.progress = progress()
    worker.start_download()
    assert run(worker) == 5
    shown = worker.model_state()
    assert shown["state"] == "missing"
    assert shown["text"] == STATES["missing"][1]  # nothing is wrong
    assert (shown["done"], shown["total"]) == (1_200_000_000, SIZE)

    model.progress = [(1_300_000_000, SIZE)]
    worker.start_download()
    run(worker)
    assert worker.model_state() == MODEL


def test_a_stop_before_the_download_has_begun(data, worker, model, without_model):
    worker.start_download()
    worker.stop_download()
    worker.stop_download()
    worker.step()
    assert model.calls == ["check"]
    assert worker.model_state()["text"] == STATES["missing"][1]


def test_a_line_that_comes_after_a_stop_changes_nothing(data, worker, model, without_model):
    def progress():
        yield 1_200_000_000, SIZE
        worker.stop_download()
        yield 1_300_000_000, SIZE

    model.progress = progress()
    worker.start_download()
    worker.step()  # only the download. The next step would look for the model
    shown = worker.model_state()
    assert (shown["state"], shown["done"]) == ("missing", 1_200_000_000)


def test_a_stop_before_the_first_line(data, worker, model, without_model):
    def progress():
        worker.stop_download()
        yield 0, 0
        pytest.fail("The download goes on.")

    model.progress = progress()
    worker.start_download()
    run(worker)
    assert worker.model_state()["state"] == "missing"


def test_going_on_before_the_stop_was_noticed(data, worker, model, without_model):
    def progress():
        yield 1_200_000_000, SIZE
        worker.stop_download()
        worker.start_download()
        yield 1_300_000_000, SIZE
        assert worker.model_state() == downloading(1_300_000_000, SIZE)

    model.progress = progress()
    worker.start_download()
    run(worker)
    assert model.calls[:2] == ["download", "check"]
    assert worker.model_state() == MODEL


STOPPED = "The download has stopped."


@pytest.mark.parametrize(
    "error, text",
    [
        (ModelError("", "ollama_error", "no space left on device"),
         f"{STOPPED} Ollama says: no space left on device."),
        (LOST, f"{STOPPED} The connection to Ollama was lost."),
        (ModelError("", "timeout"), f"{STOPPED} The connection to Ollama was lost."),
    ],
)
def test_a_download_that_fails(data, worker, model, without_model, error, text):
    model.problems["download"] = error
    worker.start_download()
    assert run(worker) == 5
    assert run(worker) == 5  # the text stays until the next try
    shown = worker.model_state()
    assert (shown["state"], shown["title"]) == ("missing", "One download is left")
    assert (shown["text"], shown["done"], shown["total"]) == (text, 0, None)

    del model.problems["download"]
    worker.start_download()
    run(worker)
    assert worker.model_state() == MODEL


def test_a_stop_after_a_problem_shows_the_usual_text(data, worker, model, without_model):
    model.problems["download"] = LOST
    worker.start_download()
    run(worker)
    del model.problems["download"]

    def progress():
        worker.stop_download()
        yield 0, 0

    model.progress = progress()
    worker.start_download()
    run(worker)
    assert worker.model_state()["text"] == STATES["missing"][1]


def test_a_new_start_forgets_the_old_problem(data, worker, model, without_model):
    model.problems["download"] = LOST
    worker.start_download()
    run(worker)
    assert worker.model_state()["text"].startswith(STOPPED)

    worker.start_download()
    worker.stop_download()  # before the thread has begun
    run(worker)
    assert worker.model_state()["text"] == STATES["missing"][1]


def test_the_numbers_stay_until_the_download_is_complete(data, worker, model, without_model):
    def numbers_if(problem):
        """Let the worker look for the model. Return the numbers that the page gets then."""
        model.problems["check"] = problem
        run(worker)
        return worker.model_state()["done"], worker.model_state()["total"]

    def progress():
        yield 1_200_000_000, SIZE
        raise LOST

    model.progress = progress()
    worker.start_download()
    assert numbers_if(MISSING) == (1_200_000_000, SIZE)
    assert numbers_if(ModelError("", "not_running")) == (None, None)
    assert numbers_if(MISSING) == (1_200_000_000, SIZE)

    model.progress = [(SIZE, SIZE)]
    worker.start_download()
    run(worker)
    assert worker.model_state() == MODEL
    assert numbers_if(MISSING) == (None, None)  # the student has deleted the model in Ollama


def test_a_download_that_ends_without_the_model(data, worker, model, without_model):
    model.download = lambda go_on: None
    worker.start_download()
    run(worker)
    shown = worker.model_state()
    assert (shown["state"], shown["text"]) == (
        "missing", f"{STOPPED} The connection to Ollama was lost."
    )


def test_ollama_is_closed_during_the_download(data, worker, model, without_model):
    model.problems = {"download": LOST, "check": ModelError("", "not_running")}
    worker.start_download()
    run(worker)
    assert worker.model_state()["state"] == "not_running"  # says more than "stopped"

    model.problems["check"] = MISSING
    run(worker)
    assert worker.model_state()["text"].startswith(STOPPED)


@pytest.mark.parametrize("problem", [MISSING, None])
def test_a_download_that_starts_while_the_worker_looks(data, worker, model, without_model, problem):
    def slow_check():
        worker.start_download()
        if problem is not None:
            raise problem

    check, model.check = model.check, slow_check
    worker.step()
    assert worker.model_state()["state"] == "downloading"  # the click is not forgotten
    model.check = check
    run(worker)
    assert "download" in model.calls
    assert worker.model_state() == MODEL


# Errors in our own code, and the end


def test_an_error_in_our_code_is_written_down_and_the_worker_goes_on(data, worker, model, log):
    open_part(data, MODEL, add_notes(data, Cells=5)[0])
    worker.step()
    model.problems["write"] = KeyError("private words from the notes")
    assert worker.step() == 10  # no busy loop
    [line] = log.read_text().splitlines()
    assert "KeyError worker.py:" in line
    assert "private" not in line

    model.problems.clear()
    run(worker)
    assert count_questions(data) == (4, 0)
    log.unlink()


def test_an_error_while_the_model_is_made(data, log):
    models = [None, FakeModel()]

    def make_model():
        model = models.pop(0)
        if model is None:
            raise ModuleNotFoundError("ollama")
        return model

    worker = Worker(data, make_model, log.parent)
    assert worker.step() == 10
    assert "ModuleNotFoundError worker.py:" in log.read_text()
    assert run(worker) == 5


def test_the_file_is_closed_during_the_last_step(data, worker, model):
    open_part(data, MODEL, add_notes(data, Cells=5)[0])
    worker.step()

    def end_program():
        worker.close()
        data.close()

    model.while_writing = end_program
    assert worker.step() > 0
    # The fixture checks that there is nothing in errors.log.


def test_the_memory_is_freed_only_if_the_model_was_used(data, worker, model):
    worker.close()  # the model is not even made
    worker.step()
    worker.close()
    assert model.calls == ["check"]
    open_part(data, MODEL, add_notes(data, Cells=5)[0])
    worker.step()
    worker.close()
    assert model.calls[-1] == "free_memory"


def test_the_memory_is_freed_if_the_model_has_only_graded(data, worker, model, log):
    change_settings(data, kind="typed")
    start(data, add_notes(data, Cells=1)[0])
    run(worker)
    answer(data)
    model.calls.clear()

    after_restart = Worker(data, lambda: model, log.parent)
    after_restart.step()
    after_restart.step()
    after_restart.close()
    assert model.calls == ["check", "grade", "free_memory"]


# The thread


class WatchedWorker(Worker):
    """Puts each pause into a queue, so a test can wait until the worker has finished."""

    def __init__(self, *arguments):
        super().__init__(*arguments)
        self.pauses = queue.Queue()

    def step(self):
        pause = super().step()
        self.pauses.put(pause)
        return pause

    def wait_for_rest(self):
        """Wait until the worker rests. Return for how many seconds it wants to rest."""
        while (pause := self.pauses.get(timeout=5)) == 0:
            pass
        return pause


def worker_threads():
    return [thread for thread in threading.enumerate() if thread.name == "worker"]


@pytest.fixture
def thread_worker(data, model, log):
    """A worker for a test that starts its thread. At the end the thread has to end too."""
    worker = WatchedWorker(data, lambda: model, log.parent)
    yield worker
    model.may_go_on.set()
    worker.close()
    for thread in worker_threads():
        thread.join(timeout=5)
    assert worker_threads() == []


def test_the_thread_works_when_it_is_woken(data, model, thread_worker, log):
    names = []

    def make_model():
        names.append(threading.current_thread().name)
        return model

    thread_worker._make_model = make_model
    thread_worker.start()
    assert thread_worker.wait_for_rest() == 5
    assert names == ["worker"]  # so the window does not wait for the packages

    open_part(data, MODEL, add_notes(data, Cells=5)[0])
    thread_worker.wake()
    assert thread_worker.wait_for_rest() == 5
    assert count_questions(data) == (4, 0)
    assert not log.exists()


def test_the_thread_survives_an_error_in_our_code(data, model, thread_worker, log):
    open_part(data, MODEL, add_notes(data, Cells=5)[0])
    model.problems["write"] = KeyError()
    thread_worker.start()
    assert thread_worker.wait_for_rest() == 10
    assert "KeyError" in log.read_text()

    model.problems.clear()
    thread_worker.wake()
    assert thread_worker.wait_for_rest() == 5
    assert count_questions(data) == (4, 0)


def test_something_that_changes_just_before_the_rest_is_not_missed(
    data, thread_worker, monkeypatch
):
    monkeypatch.setattr("window.worker.LOOK_PAUSE", 60)
    [part_id] = add_notes(data, Cells=5)
    step = thread_worker.step

    def step_and_open_the_part():
        pause = step()
        if pause == 60:  # it has found nothing to do, and does not rest yet
            thread_worker.step = step
            open_part(data, MODEL, part_id)
            thread_worker.wake()
        return pause

    thread_worker.step = step_and_open_the_part
    thread_worker.start()
    thread_worker.wait_for_rest()
    thread_worker.wait_for_rest()
    assert count_questions(data) == (4, 0)


@pytest.mark.parametrize(
    "state, click", [("not_running", "check_again"), ("missing", "start_download")]
)
def test_a_click_ends_the_rest(model, thread_worker, monkeypatch, state, click):
    monkeypatch.setattr("window.worker.LOOK_PAUSE", 60)
    model.problems["check"] = ModelError("", state)
    thread_worker.start()
    assert thread_worker.wait_for_rest() == 60
    if state == "not_running":
        model.problems.clear()  # the student has opened Ollama
    getattr(thread_worker, click)()
    thread_worker.wait_for_rest()
    assert thread_worker.model_state() == MODEL


def test_closing_does_not_wait_for_a_question(data, model, thread_worker, log):
    open_part(data, MODEL, add_notes(data, Cells=5)[0])
    is_writing = threading.Event()
    model.while_writing = is_writing.set
    model.may_go_on.clear()
    thread_worker.start()
    assert is_writing.wait(timeout=5)

    started = time.perf_counter()
    thread_worker.close()
    data.close()
    assert time.perf_counter() - started < 1
    assert model.calls[-1] == "free_memory"
    assert len(worker_threads()) == 1  # it is still writing

    model.may_go_on.set()
    worker_threads()[0].join(timeout=5)
    assert not log.exists()  # that it could not save the question is no error


# The real model instead of the fake one


def test_the_fake_model_has_the_functions_of_the_real_one():
    real = make_local_model()
    for name in ("check", "download", "write", "grade", "free_memory"):
        fake_arguments = inspect.signature(getattr(FakeModel, name)).parameters
        assert list(fake_arguments) == list(inspect.signature(getattr(type(real), name)).parameters)


def test_the_slow_packages_are_not_imported_with_the_worker():
    # A new process, because this one has already imported them.
    code = "import sys, window.worker; print('coach.model' in sys.modules, 'httpx' in sys.modules)"
    result = subprocess.run(
        [sys.executable, "-c", code], cwd=PROJECT, capture_output=True, text=True, timeout=60
    )
    assert (result.stdout.strip(), result.stderr) == ("False False", "")
