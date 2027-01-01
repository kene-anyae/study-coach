"""Runs, and what the worker needs from the database, as in docs/window/api.md and design.md."""

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest

from window.data import Data, RequestError
from window.study import (
    allow_failed_facts,
    answer_question,
    change_grade,
    find_answer_to_grade,
    find_question_to_write,
    get_study,
    mark_failed,
    next_question,
    open_part,
    save_grade,
    save_question,
    start_run,
    undo_answer,
)
from window.topics import delete_topic, get_home, save_notes, save_settings
from window_fakes import (
    DAY,
    MODEL,
    add_notes,
    finish_run,
    grade_answer,
    make_notes,
    read,
    reply_to,
    take_step,
    write_all,
    write_question,
)

OPTIONS = [
    {"text": "three", "why": "Three is wrong."},
    {"text": "six", "why": "Six is wrong."},
    {"text": "five", "why": None},
    {"text": "seven", "why": "Seven is wrong."},
]
NOTHING_ON_THE_SCREEN = {
    "stage": "none", "part": None, "model": MODEL, "notes": None, "run": None, "result": None
}


@pytest.fixture
def data(tmp_path):
    data = Data(tmp_path / "study.sqlite")
    yield data
    data.close()


def change_settings(data, today=DAY, **changes):
    settings = get_home(data, MODEL, today)["settings"] | changes
    save_settings(data, MODEL, today, **settings)


def start(data, part_id, type="round", today=DAY):
    """Start a run and write all of its questions."""
    start_run(data, MODEL, today, part_id, type)
    write_all(data)
    return get_study(data, MODEL)


def question_of(study):
    return study["run"]["question"]


def error_from(function, *arguments, **fields):
    """Call the function, check that it is refused, and return the code."""
    with pytest.raises(RequestError) as caught:
        function(*arguments, **fields)
    return caught.value.code


def dump(data):
    """Return everything that is saved, to see that a request has changed nothing."""
    tables = ("topics", "parts", "facts", "rounds", "questions", "settings")
    return {table: read(data, f"SELECT * FROM {table}") for table in tables}


def facts_in_run(data):
    """Return the facts that the last run asks about, in its order."""
    return [
        text
        for [text] in read(
            data,
            """
            SELECT text FROM questions JOIN facts ON facts.id = fact_id
            WHERE round_id = (SELECT max(id) FROM rounds) ORDER BY questions.position
            """,
        )
    ]


# What is on the screen


def test_nothing_is_open_at_the_first_start(data):
    assert get_study(data, MODEL) == NOTHING_ON_THE_SCREEN


def test_an_open_part_shows_its_notes(data):
    text = "# Biology\n## Cells\n- Cells are small.\n- They have a nucleus.\n\n### More"
    save_notes(data, MODEL, DAY, text, None, False)
    assert open_part(data, MODEL, 1) == {
        "stage": "notes",
        "part": {"id": 1, "name": "Cells", "topic_id": 1, "topic": "Biology"},
        "model": MODEL,
        "notes": {
            "blocks": [
                {"kind": "item", "text": "Cells are small."},
                {"kind": "item", "text": "They have a nucleus."},
                {"kind": "heading", "text": "More"},
            ],
            "missed": [],
            "practice": True,
            "size": 2,
            "needed": 2,
        },
        "run": None,
        "result": None,
    }
    assert get_study(data, MODEL)["stage"] == "notes"


def test_a_part_that_is_gone_cannot_be_opened_or_started(data):
    add_notes(data, Cells=5)
    assert error_from(open_part, data, MODEL, 99) == "not_found"
    assert error_from(start_run, data, MODEL, DAY, 99, "round") == "not_found"


def write_about_rubp(data, kind):
    """Start a round and put in the question of the example in api.md."""
    text = make_notes(Cells=5) + "\n- RuBP has five carbon atoms."
    save_notes(data, MODEL, DAY, text, None, replace=True)
    [[fact_id]] = read(data, "SELECT id FROM facts WHERE text LIKE 'RuBP%'")
    change_settings(data, kind=kind, size=5)
    start_run(data, MODEL, DAY, 1, "round")
    options = OPTIONS if kind == "choice" else None
    save_question(data, fact_id, kind, "How many carbon atoms does RuBP have?", "five", options)
    return question_of(get_study(data, MODEL))


OPEN_QUESTION = {
    "id": 1,
    "kind": "choice",
    "text": "How many carbon atoms does RuBP have?",
    "options": ["three", "six", "five", "seven"],
    "state": "open",
    "dont_know": False,
    "picked": None,
    "written": None,
    "correct": None,
    "right_option": None,
    "answer": None,
    "sentence": None,
    "same_text": None,
    "reason": None,
    "feedback": None,
}
GRADED = {
    "state": "graded",
    "answer": "five",
    "sentence": "RuBP has five carbon atoms.",
    "same_text": False,
    "right_option": 2,
}


def test_a_choice_shows_what_is_right_only_after_the_answer(data):
    assert write_about_rubp(data, "choice") == OPEN_QUESTION
    study = answer_question(data, MODEL, 1, option=1)
    assert study == {
        "stage": "question",
        "part": {"id": 1, "name": "Cells", "topic_id": 1, "topic": "Biology"},
        "model": MODEL,
        "notes": None,
        "run": {
            "type": "round",
            "size": 5,
            "position": 0,
            "marks": ["wrong", None, None, None, None],
            "waiting": None,
            "stuck": False,
            "question": OPEN_QUESTION
            | GRADED
            | {"picked": 1, "correct": False, "reason": "Six is wrong."},
        },
        "result": None,
    }


def test_a_right_choice_has_no_reason(data):
    write_about_rubp(data, "choice")
    study = answer_question(data, MODEL, 1, option=2)
    assert question_of(study) == OPEN_QUESTION | GRADED | {"picked": 2, "correct": True}
    assert study["run"]["marks"][0] == "right"


def test_dont_know_for_a_choice(data):
    write_about_rubp(data, "choice")
    study = answer_question(data, MODEL, 1, dont_know=True)
    assert question_of(study) == OPEN_QUESTION | GRADED | {"dont_know": True, "correct": False}
    assert study["run"]["waiting"] is None


def test_a_typed_answer_waits_for_its_grade(data):
    typed = OPEN_QUESTION | {"kind": "typed", "options": None}
    assert write_about_rubp(data, "typed") == typed

    study = answer_question(data, MODEL, 1, text="\x00  about five \n")
    assert question_of(study) == typed | {"state": "grading", "written": "about five"}
    assert (study["run"]["waiting"], study["run"]["marks"][0]) == ("grade", None)

    save_grade(data, 1, True, "That is close enough.")
    study = get_study(data, MODEL)
    assert question_of(study) == typed | GRADED | {
        "written": "about five",
        "correct": True,
        "right_option": None,
        "feedback": "That is close enough.",
    }
    assert (study["run"]["waiting"], study["run"]["marks"][0]) == (None, "right")


def test_an_answer_that_was_learned_by_heart_needs_no_model(data):
    typed = OPEN_QUESTION | {"kind": "typed", "options": None}
    write_about_rubp(data, "typed")
    text = "rubp has  five carbon atoms"
    study = answer_question(data, MODEL, 1, text=text)
    assert question_of(study) == typed | GRADED | {
        "written": text, "correct": True, "right_option": None
    }
    assert study["run"]["waiting"] is None
    assert find_answer_to_grade(data) is None


def test_an_answer_with_other_signs_goes_to_the_model(data):
    [part_id] = add_notes(data, Cells=5)
    change_settings(data, kind="typed", size=5)
    start_run(data, MODEL, DAY, part_id, "round")
    save_question(data, 1, "typed", "How do you get C from F?", "C = (F - 32) * 5/9")
    study = answer_question(data, MODEL, 1, text="C = F - 32 * 5/9")
    assert study["run"]["waiting"] == "grade"


def test_dont_know_for_a_typed_question_needs_no_model(data):
    typed = OPEN_QUESTION | {"kind": "typed", "options": None}
    write_about_rubp(data, "typed")
    study = answer_question(data, MODEL, 1, dont_know=True)
    assert question_of(study) == typed | GRADED | {
        "dont_know": True, "correct": False, "right_option": None
    }
    assert find_answer_to_grade(data) is None


def test_a_question_that_is_not_written_yet(data):
    [part_id] = add_notes(data, Cells=5)
    run = start_run(data, MODEL, DAY, part_id, "round")["run"]
    assert (run["waiting"], run["question"], run["stuck"]) == ("question", None, False)
    assert get_study(data, MODEL, stuck=True)["run"]["stuck"] is True

    write_question(data)
    # The worker has stopped, but the student has something to do.
    run = get_study(data, MODEL, stuck=True)["run"]
    assert (run["waiting"], run["stuck"]) == (None, False)


# Starting


def test_what_a_part_can_start(data):
    """Learning: a practice or a round. Mastered: a review, from its day on."""
    [part_id] = add_notes(data, Cells=5)
    due = DAY + timedelta(days=3)
    assert error_from(start_run, data, MODEL, DAY, part_id, "review") == "not_now"
    assert error_from(start_run, data, MODEL, DAY, part_id, "exam") == "invalid"

    finish_run(data, part_id, "practice", right=4)
    finish_run(data, part_id, "round", right=5)
    for type in ("practice", "round"):
        assert error_from(start_run, data, MODEL, due, part_id, type) == "not_now"
    too_early = due - timedelta(days=1)
    assert error_from(start_run, data, MODEL, too_early, part_id, "review") == "not_now"
    study = start_run(data, MODEL, due, part_id, "review")
    assert (study["run"]["type"], study["run"]["size"]) == ("review", 4)


def test_a_refused_start_does_not_open_the_part(data):
    first, second = add_notes(data, First=5, Second=5)
    open_part(data, MODEL, first)
    assert error_from(start_run, data, MODEL, DAY, second, "review") == "not_now"
    assert get_study(data, MODEL)["part"]["id"] == first


def test_start_twice_goes_on_with_the_open_run(data):
    [part_id] = add_notes(data, Cells=5)
    study = take_step(data, start(data, part_id, "practice"))
    before = dump(data)
    assert start_run(data, MODEL, DAY, part_id, "practice") == study
    assert start_run(data, MODEL, DAY, part_id, "round") == study  # also with another type
    assert dump(data) == before


def test_each_place_takes_the_oldest_question_of_its_kind(data):
    [part_id] = add_notes(data, Cells=9)
    open_part(data, MODEL, part_id)
    assert write_all(data) == [f"Cells fact number {n}" for n in (1, 2, 3, 4)]
    for fact_id in (5, 6, 7, 8):
        save_question(data, fact_id, "typed", f"What is number {fact_id}?", "five")

    change_settings(data, kind="mix", size=5)
    study = start_run(data, MODEL, DAY, part_id, "round")
    assert study["run"]["waiting"] is None
    assert read(data, "SELECT id, position, kind FROM questions ORDER BY id") == [
        (1, 0, "choice"), (2, 1, "choice"), (3, 2, "choice"), (4, None, "choice"),
        (5, 3, "typed"), (6, 4, "typed"), (7, None, "typed"), (8, None, "typed"),
    ]


def test_a_round_never_asks_twice_about_a_fact_that_was_written_ahead_in_both_kinds(data):
    [part_id] = add_notes(data, Cells=4)
    open_part(data, MODEL, part_id)
    write_all(data)
    change_settings(data, kind="typed")
    write_all(data)
    change_settings(data, kind="mix")
    start(data, part_id)
    assert sorted(facts_in_run(data)) == [f"Cells fact number {n}" for n in (1, 2, 3, 4)]


# Answering


def test_the_first_answer_stays(data):
    write_about_rubp(data, "choice")
    study = answer_question(data, MODEL, 1, option=1)
    before = dump(data)
    assert answer_question(data, MODEL, 1, option=1) == study
    assert answer_question(data, MODEL, 1, option=2) == study
    assert answer_question(data, MODEL, 1, dont_know=True) == study
    assert dump(data) == before


def test_the_first_typed_answer_stays(data):
    write_about_rubp(data, "typed")
    answer_question(data, MODEL, 1, text="five")
    before = dump(data)
    answer_question(data, MODEL, 1, text="six")
    assert dump(data) == before


def test_a_late_second_answer_shows_what_is_on_the_screen_now(data):
    [part_id] = add_notes(data, Cells=5)
    study = start(data, part_id)
    first = question_of(study)["id"]
    study = take_step(data, take_step(data, study))
    before = dump(data)
    assert answer_question(data, MODEL, first, option=0) == study
    assert dump(data) == before


@pytest.mark.parametrize(
    "kind, reply",
    [
        ("choice", {}),
        ("choice", {"option": 4}),
        ("choice", {"option": -1}),
        ("choice", {"option": True}),
        ("choice", {"option": 1.0}),
        ("choice", {"option": "1"}),
        ("choice", {"text": "five"}),
        ("choice", {"option": 1, "dont_know": True}),
        ("typed", {"option": 1}),
        ("typed", {"text": 5}),
        ("typed", {"text": "five", "option": 1}),
        ("typed", {"dont_know": False}),
        ("typed", {"dont_know": 1}),
    ],
)
def test_an_answer_that_does_not_fit_the_question(data, kind, reply):
    write_about_rubp(data, kind)
    before = dump(data)
    assert error_from(answer_question, data, MODEL, 1, **reply) == "invalid"
    assert dump(data) == before


def test_the_length_of_a_typed_answer(data):
    write_about_rubp(data, "typed")
    for empty in ("", "  \n\t ", "\x07\x00"):
        with pytest.raises(RequestError) as caught:
            answer_question(data, MODEL, 1, text=empty)
        assert caught.value.code == "empty_answer"
        assert str(caught.value) == 'Write something first, or choose "I don\'t know".'
    with pytest.raises(RequestError) as caught:
        answer_question(data, MODEL, 1, text="a" * 2001)
    assert caught.value.code == "answer_too_long"
    assert str(caught.value) == "That is too long. Use at most 2,000 characters."

    study = answer_question(data, MODEL, 1, text=" " + "a" * 2000 + "\ud83c ")
    assert question_of(study)["written"] == "a" * 2000


def test_questions_that_are_not_on_the_screen(data):
    first, second = add_notes(data, First=9, Second=5)
    now = question_of(start(data, first))["id"]
    change_settings(data, kind="typed")
    write_all(data)
    change_settings(data, kind="mix")
    [[later]] = read(data, "SELECT id FROM questions WHERE position = 1")
    [[ahead]] = read(data, "SELECT min(id) FROM questions WHERE round_id IS NULL")
    before = dump(data)

    for question_id in (later, ahead):
        assert error_from(answer_question, data, MODEL, question_id, option=0) == "not_now"
        assert error_from(undo_answer, data, MODEL, question_id) == "not_now"
        assert error_from(change_grade, data, MODEL, question_id, True) == "not_now"
        assert error_from(next_question, data, MODEL, DAY, question_id) == "not_now"
    assert dump(data) == before

    # The run of the first part is still open, but the student has opened the second one.
    study = open_part(data, MODEL, second)
    assert error_from(answer_question, data, MODEL, now, option=0) == "not_now"
    assert next_question(data, MODEL, DAY, now) == study


def test_a_question_that_is_gone(data):
    [part_id] = add_notes(data, Cells=5)
    question_id = question_of(start(data, part_id))["id"]
    delete_topic(data, MODEL, DAY, 1)
    for function, fields in [
        (answer_question, {"option": 0}), (undo_answer, {}), (change_grade, {"correct": True})
    ]:
        assert error_from(function, data, MODEL, question_id, **fields) == "not_found"
    assert error_from(next_question, data, MODEL, DAY, question_id) == "not_found"


# Taking back


@pytest.mark.parametrize("reply", [{"option": 1}, {"option": 2}, {"dont_know": True}])
def test_undo_opens_a_choice_again_with_the_same_options(data, reply):
    opened = write_about_rubp(data, "choice")
    before = dump(data)
    answer_question(data, MODEL, 1, **reply)
    study = undo_answer(data, MODEL, 1)
    assert question_of(study) == opened
    assert study["run"]["marks"] == [None] * 5
    assert undo_answer(data, MODEL, 1) == study  # the same request again
    assert dump(data) == before
    assert question_of(answer_question(data, MODEL, 1, option=2))["correct"] is True


@pytest.mark.parametrize("reply", [{"text": "five"}, {"dont_know": True}])
def test_a_typed_answer_cannot_be_taken_back(data, reply):
    write_about_rubp(data, "typed")
    assert error_from(undo_answer, data, MODEL, 1) == "not_now"
    answer_question(data, MODEL, 1, **reply)
    before = dump(data)
    assert error_from(undo_answer, data, MODEL, 1) == "not_now"
    assert dump(data) == before


def test_after_next_an_answer_cannot_be_taken_back(data):
    [part_id] = add_notes(data, Cells=5)
    study = take_step(data, start(data, part_id))
    question_id = question_of(study)["id"]
    take_step(data, study)
    assert error_from(undo_answer, data, MODEL, question_id) == "not_now"


# Changing a grade


def test_the_student_can_change_a_grade_as_often_as_they_like(data):
    write_about_rubp(data, "typed")
    answer_question(data, MODEL, 1, text="about five")
    save_grade(data, 1, False, "Your notes say five.")
    study = change_grade(data, MODEL, 1, False)  # the same grade
    assert question_of(study)["feedback"] == "Your notes say five."
    for correct, mark in [(True, "right"), (True, "right"), (False, "wrong"), (True, "right")]:
        study = change_grade(data, MODEL, 1, correct)
        assert question_of(study)["correct"] is correct
        assert question_of(study)["feedback"] is None  # it gives the reason for the old grade
        assert study["run"]["marks"][0] == mark


def test_grades_that_cannot_be_changed(data):
    write_about_rubp(data, "typed")
    assert error_from(change_grade, data, MODEL, 1, True) == "not_now"  # no answer yet
    answer_question(data, MODEL, 1, text="about five")
    assert error_from(change_grade, data, MODEL, 1, True) == "not_now"  # no grade yet
    save_grade(data, 1, True, "Yes.")
    write_all(data)
    next_question(data, MODEL, DAY, 1)
    assert error_from(change_grade, data, MODEL, 1, False) == "not_now"  # left already


@pytest.mark.parametrize("kind, reply", [("choice", {"option": 1}), ("typed", {"dont_know": True})])
def test_a_choice_and_dont_know_keep_their_grade(data, kind, reply):
    write_about_rubp(data, kind)
    answer_question(data, MODEL, 1, **reply)
    assert error_from(change_grade, data, MODEL, 1, True) == "not_now"


# Going on


def test_next_needs_a_grade(data):
    write_about_rubp(data, "typed")
    assert error_from(next_question, data, MODEL, DAY, 1) == "not_now"
    answer_question(data, MODEL, 1, text="five")
    assert error_from(next_question, data, MODEL, DAY, 1) == "not_now"
    save_grade(data, 1, True, "Yes.")
    study = next_question(data, MODEL, DAY, 1)
    # The second question is not written yet.
    assert (study["run"]["position"], study["run"]["waiting"]) == (1, "question")
    assert study["run"]["marks"] == ["right", None, None, None, None]


def test_next_twice_moves_only_once(data):
    [part_id] = add_notes(data, Cells=5)
    study = take_step(data, start(data, part_id))
    question_id = question_of(study)["id"]
    study = next_question(data, MODEL, DAY, question_id)
    before = dump(data)
    assert next_question(data, MODEL, DAY, question_id) == study
    assert dump(data) == before


def go_to_the_last_question(data, part_id, type, today=DAY):
    """Answer everything right and stop at the last question. Return its id."""
    study = start(data, part_id, type, today)
    while True:
        study = take_step(data, study, today)
        run = study["run"]
        if run["position"] == run["size"] - 1 and run["marks"][-1] is not None:
            return run["question"]["id"]


def test_a_practice_goes_over_into_a_round(data):
    [part_id] = add_notes(data, Cells=9)
    question_id = go_to_the_last_question(data, part_id, "practice")
    write_all(data)
    change_settings(data, kind="choice", size=5)  # used from the next run on
    study = next_question(data, MODEL, DAY, question_id)
    assert study["stage"] == "question"
    assert (study["run"]["type"], study["run"]["size"]) == ("round", 5)
    assert study["run"]["marks"] == [None] * 5
    assert study["run"]["waiting"] is None  # written ahead during the practice
    assert facts_in_run(data)[:4] == [f"Cells fact number {n}" for n in (5, 6, 7, 8)]
    assert read(data, "SELECT last_right, step FROM parts") == [(None, None)]

    before = dump(data)
    assert next_question(data, MODEL, DAY, question_id) == study  # the same request again
    assert dump(data) == before


def test_a_practice_has_no_result_also_after_its_round(data):
    [part_id] = add_notes(data, Cells=2)
    question_id = go_to_the_last_question(data, part_id, "practice")
    next_question(data, MODEL, DAY, question_id)
    assert finish_run(data, part_id, "round", right=2)["stage"] == "result"
    assert next_question(data, MODEL, DAY, question_id) == NOTHING_ON_THE_SCREEN


def test_the_result_of_a_round_that_was_enough(data):
    first, second = add_notes(data, First=11, Second=3)
    question_id = go_to_the_last_question(data, first, "round")
    change_grade(data, MODEL, question_id, False)
    study = next_question(data, MODEL, DAY, question_id)
    assert study == {
        "stage": "result",
        "part": {"id": first, "name": "First", "topic_id": 1, "topic": "Biology"},
        "model": MODEL,
        "notes": None,
        "run": None,
        "result": {
            "type": "round",
            "right": 9,
            "size": 10,
            "needed": 9,
            "passed": True,
            "comes_back_in": 3,
            "missed": [
                {
                    "question": "Question 1 about First fact number 10?",
                    "given": "right",
                    "why": None,  # the student has changed the grade
                    "answer": "right",
                    "sentence": "First fact number 10",
                    "same_text": False,
                }
            ],
            "next_part": {"id": second, "name": "Second"},
        },
    }
    before = dump(data)
    assert next_question(data, MODEL, DAY, question_id) == study  # the same request again
    assert dump(data) == before
    saved = read(data, "SELECT last_right, last_total, step, due FROM parts WHERE id = ?", first)
    assert saved == [(9, 10, 0, "2026-03-04")]
    assert get_study(data, MODEL) == NOTHING_ON_THE_SCREEN
    assert open_part(data, MODEL, first) == NOTHING_ON_THE_SCREEN


def test_the_same_result_twice_also_if_another_part_has_an_open_run(data):
    first, second = add_notes(data, First=5, Second=5)
    start(data, second)
    question_id = go_to_the_last_question(data, first, "round")
    study = next_question(data, MODEL, DAY, question_id)
    assert study["stage"] == "result"
    assert next_question(data, MODEL, DAY, question_id) == study
    # But if the student has gone on to the other part, that one is on the screen.
    other = open_part(data, MODEL, second)
    assert next_question(data, MODEL, DAY, question_id) == other


def test_a_round_that_was_not_enough(data):
    [part_id] = add_notes(data, Cells=11)
    study = finish_run(data, part_id, "round", right=8)
    result = study["result"]
    assert (result["right"], result["needed"], result["passed"]) == (8, 9, False)
    assert result["comes_back_in"] is None
    assert [missed["sentence"] for missed in result["missed"]] == facts_in_run(data)[8:]
    assert result["next_part"] == {"id": part_id, "name": "Cells"}

    # Afterwards the page shows the notes, what went wrong, and no practice.
    study = get_study(data, MODEL)
    assert study["stage"] == "notes"
    assert study["notes"]["missed"] == result["missed"]
    assert study["notes"]["practice"] is False

    # The next round starts from zero, with the facts that were not asked yet.
    study = start(data, part_id)
    assert study["run"]["marks"] == [None] * 10
    facts = facts_in_run(data)
    assert facts[0] == "Cells fact number 11"
    assert len(set(facts)) == 10  # then 9 of the others, each once
    assert read(data, "SELECT last_right, last_total FROM parts") == [(8, 10)]


def test_what_went_wrong_says_what_was_answered_and_why_it_was_not_right(data):
    [part_id] = add_notes(data, Cells=5)
    change_settings(data, kind="mix", size=5)  # 3 choices, then 2 typed answers
    study = start(data, part_id)
    for answer in ({"option": "wrong 3"}, {"dont_know": True}, {"option": "right"},
                   {"text": "No idea"}, {"dont_know": True}):
        question = question_of(study)
        if "option" in answer:
            answer = {"option": question["options"].index(answer["option"])}
        answer_question(data, MODEL, question["id"], **answer)
        if "text" in answer:
            grade_answer(data)
        study = next_question(data, MODEL, DAY, question["id"])

    def missed(number, given, why):
        return {
            "question": f"Question 1 about Cells fact number {number}?", "given": given, "why": why,
            "answer": "right", "sentence": f"Cells fact number {number}", "same_text": False,
        }

    assert get_study(data, MODEL)["notes"]["missed"] == [
        missed(1, "wrong 3", "Reason 3."),
        missed(2, None, None),
        missed(4, "No idea", "Your notes say it like this."),
        missed(5, None, None),
    ]
    assert study["result"]["missed"] == get_study(data, MODEL)["notes"]["missed"]


@pytest.mark.parametrize("kind", ["choice", "typed"])
@pytest.mark.parametrize(
    "answer, is_same", [("rubp has five carbon atoms", True), ("five carbon atoms", False)]
)
def test_an_answer_that_is_the_sentence_from_the_notes(data, kind, answer, is_same):
    question = write_about_rubp(data, kind)
    with data.transaction() as connection:
        connection.execute("UPDATE questions SET answer = ?", (answer,))
    assert question_of(get_study(data, MODEL))["same_text"] is None  # not before the answer
    answer_question(data, MODEL, question["id"], dont_know=True)
    graded = question_of(get_study(data, MODEL))
    assert (graded["same_text"], graded["answer"]) == (is_same, answer)
    with data.transaction() as connection:
        connection.execute("UPDATE rounds SET position = size")
    [missed] = get_study(data, MODEL)["notes"]["missed"]
    assert (missed["same_text"], missed["answer"]) == (is_same, answer)


def test_reviews_from_the_first_to_the_last(data):
    """The table "Reviews, worked out", with real runs."""
    [part_id] = add_notes(data, Cells=11)
    finish_run(data, part_id, "round", right=9)
    for day, right, passed, comes_back_in in [(3, 4, True, 7), (12, 3, True, 7), (19, 4, True, 21),
                                              (40, 4, True, 21), (61, 2, False, None)]:
        study = finish_run(data, part_id, "review", right, today=DAY + timedelta(days=day))
        result = study["result"]
        assert (result["type"], result["right"], result["size"]) == ("review", right, 4)
        assert (result["needed"], result["passed"]) == (3, passed)
        assert result["comes_back_in"] == comes_back_in
        assert len(result["missed"]) == 4 - right
        # The result of the round stays until the part goes back to learning.
        expected = (9, 10) if passed else (2, 4)
        assert read(data, "SELECT last_right, last_total FROM parts") == [expected]
    study = get_study(data, MODEL)
    assert study["stage"] == "notes"
    assert len(study["notes"]["missed"]) == 2


def test_back_to_learning_shows_what_went_wrong_in_the_review(data):
    [part_id] = add_notes(data, Cells=11)
    finish_run(data, part_id, "round", right=9)
    due = DAY + timedelta(days=3)
    finish_run(data, part_id, "review", right=0, today=due)
    assert len(get_study(data, MODEL)["notes"]["missed"]) == 4
    finish_run(data, part_id, "round", right=10, today=due)
    assert get_study(data, MODEL)["stage"] == "none"
    assert read(data, "SELECT last_right, last_total, step FROM parts") == [(10, 10, 0)]


# Ugly cases


def test_two_parts_with_open_runs_do_not_disturb_each_other(data):
    first, second = add_notes(data, First=5, Second=5)
    first_study = take_step(data, take_step(data, start(data, first)))
    second_study = take_step(data, start(data, second))
    assert open_part(data, MODEL, first) == first_study
    assert start_run(data, MODEL, DAY, second, "round") == second_study
    assert first_study["run"]["position"] == 1
    assert second_study["run"]["marks"][0] == "right"


def test_a_part_with_one_fact(data):
    [part_id] = add_notes(data, Cells=1)
    study = open_part(data, MODEL, part_id)
    assert (study["notes"]["size"], study["notes"]["needed"]) == (1, 1)
    assert write_all(data) == ["Cells fact number 1"]  # not 4 questions about one fact
    study = finish_run(data, part_id, "practice", right=4)
    assert (study["run"]["type"], study["run"]["size"]) == ("round", 1)
    assert finish_run(data, part_id, "round", right=1)["result"]["passed"] is True


def test_a_review_in_a_part_with_2_facts_asks_about_each_one_twice(data):
    [part_id] = add_notes(data, Cells=2)
    finish_run(data, part_id, "round", right=2)
    write_all(data)
    study = start(data, part_id, "review", DAY + timedelta(days=3))
    assert study["run"]["size"] == 4
    facts = facts_in_run(data)
    assert sorted(facts[:2]) == ["Cells fact number 1", "Cells fact number 2"]
    assert facts[2:] == facts[:2]  # so no fact comes twice in a row


def test_a_setting_that_changes_in_the_middle_is_for_the_next_run(data):
    [part_id] = add_notes(data, Cells=11)
    study = start_run(data, MODEL, DAY, part_id, "round")
    change_settings(data, kind="typed", size=15)
    write_all(data)
    assert get_study(data, MODEL)["run"]["size"] == study["run"]["size"] == 10
    kinds = read(data, "SELECT kind FROM questions WHERE round_id = 1 ORDER BY position")
    assert kinds == [("choice",)] * 5 + [("typed",)] * 5
    finish_run(data, part_id, "round", right=0)
    assert start_run(data, MODEL, DAY, part_id, "round")["run"]["size"] == 11


def test_reviews_switched_off_in_the_middle_of_a_review(data):
    [part_id] = add_notes(data, Cells=5)
    finish_run(data, part_id, "round", right=5)
    due = DAY + timedelta(days=3)
    question_id = go_to_the_last_question(data, part_id, "review", due)
    change_settings(data, due, reviews=False)
    result = next_question(data, MODEL, due, question_id)["result"]
    assert (result["passed"], result["comes_back_in"]) == (True, None)
    change_settings(data, due, reviews=True)
    [topic] = get_home(data, MODEL, due)["topics"]
    assert topic["parts"][0]["comes_back_in"] == 7


def test_many_equal_requests_at_the_same_time_count_once(data):
    """A double click arrives in two threads. Here are eight."""

    def send(function, *arguments, **fields):
        with ThreadPoolExecutor(max_workers=8) as pool:
            replies = [pool.submit(function, data, MODEL, *arguments, **fields) for _ in range(8)]
        assert all(reply.result() == replies[0].result() for reply in replies)
        return replies[0].result()

    [part_id] = add_notes(data, Cells=2)
    change_settings(data, kind="choice")
    send(start_run, DAY, part_id, "round")
    write_all(data)
    for _ in range(2):
        question = question_of(get_study(data, MODEL))
        send(answer_question, question["id"], **reply_to(question))
        study = send(next_question, DAY, question["id"])
    assert (study["result"]["right"], study["result"]["size"]) == (2, 2)
    assert read(data, "SELECT type, size, position FROM rounds") == [("round", 2, 2)]


def test_without_practice_in_the_settings_none_is_offered(data):
    [part_id] = add_notes(data, Cells=5)
    change_settings(data, practice=False)
    assert open_part(data, MODEL, part_id)["notes"]["practice"] is False


# What the worker needs


def test_nothing_to_do_without_an_open_part(data):
    add_notes(data, Cells=5)
    assert find_answer_to_grade(data) is None
    assert find_question_to_write(data) is None


def test_what_the_model_needs_for_a_question(data):
    [part_id] = add_notes(data, Cells=3)
    open_part(data, MODEL, part_id)
    facts = [f"Cells fact number {n}" for n in (1, 2, 3)]
    assert find_question_to_write(data) == {
        "part_id": part_id, "fact_id": 1, "kind": "choice", "part": "Cells",
        "facts": facts, "fact": facts[0], "asked": [],
    }
    write_question(data)
    assert find_question_to_write(data)["fact"] == facts[1]


def test_what_the_model_needs_for_a_grade(data):
    write_about_rubp(data, "typed")
    assert find_answer_to_grade(data) is None
    answer_question(data, MODEL, 1, text="about five")
    job = find_answer_to_grade(data)
    assert job == {
        "question_id": 1,
        "facts": [f"Cells fact number {n}" for n in range(1, 6)] + ["RuBP has five carbon atoms."],
        "fact": "RuBP has five carbon atoms.",
        "question": "How many carbon atoms does RuBP have?",
        "answer": "about five",
    }


def test_a_grade_is_also_found_if_another_part_was_opened_meanwhile(data):
    [second] = add_notes(data, Cells=5)
    change_settings(data, kind="typed")
    study = start(data, second)
    answer_question(data, MODEL, question_of(study)["id"], text="right")
    save_notes(data, MODEL, DAY, "# Art\n## Colors\nPictures have colors.", None, False)
    open_part(data, MODEL, 2)
    grade_answer(data)
    assert open_part(data, MODEL, second)["run"]["marks"][0] == "right"


def test_a_grade_is_only_saved_if_there_is_none(data):
    write_about_rubp(data, "typed")
    before = dump(data)
    save_grade(data, 1, True, "There is no answer yet.")
    assert dump(data) == before

    answer_question(data, MODEL, 1, text="five")
    save_grade(data, 1, False, "The first grade.")
    change_grade(data, MODEL, 1, True)
    before = dump(data)
    save_grade(data, 1, False, "A late second grade.")
    save_grade(data, 99, True, "This question is gone.")
    assert dump(data) == before


def test_questions_of_the_open_run_come_before_those_for_the_next_one(data):
    [part_id] = add_notes(data, Cells=11)
    change_settings(data, size=5)
    start_run(data, MODEL, DAY, part_id, "round")
    write_all(data)
    assert read(data, "SELECT position, kind FROM questions ORDER BY id") == [
        (0, "choice"), (1, "choice"), (2, "choice"), (3, "typed"), (4, "typed"),
        (None, "choice"), (None, "choice"), (None, "choice"), (None, "choice"),
    ]
    facts = read(data, "SELECT fact_id FROM questions ORDER BY id")
    assert facts == [(n,) for n in range(1, 10)]  # all are different


@pytest.mark.parametrize(
    "setting, kind", [("mix", "choice"), ("choice", "choice"), ("typed", "typed")]
)
def test_the_kind_that_is_written_ahead(data, setting, kind):
    [part_id] = add_notes(data, Cells=11)
    change_settings(data, kind=setting)
    open_part(data, MODEL, part_id)
    write_all(data)
    assert read(data, "SELECT kind, count(*) FROM questions GROUP BY kind") == [(kind, 4)]


def test_a_question_for_the_next_run_goes_into_the_run_that_was_started_meanwhile(data):
    """The student reads for some seconds and starts, while the first question is being written."""
    [part_id] = add_notes(data, Cells=5)
    open_part(data, MODEL, part_id)
    job = find_question_to_write(data)
    assert start_run(data, MODEL, DAY, part_id, "round")["run"]["waiting"] == "question"
    save_question(data, job["fact_id"], job["kind"], "Which?", "five", OPTIONS)
    assert question_of(get_study(data, MODEL))["text"] == "Which?"


def test_a_question_of_the_other_kind_stays_ahead(data):
    [part_id] = add_notes(data, Cells=5)
    change_settings(data, kind="choice")
    start_run(data, MODEL, DAY, part_id, "round")
    save_question(data, 1, "typed", "What?", "five")
    assert read(data, "SELECT round_id, position FROM questions") == [(None, None)]


def test_a_question_for_a_part_that_was_left_is_saved_in_its_run(data):
    first, second = add_notes(data, First=5, Second=5)
    start_run(data, MODEL, DAY, first, "round")
    job = find_question_to_write(data)
    open_part(data, MODEL, second)
    save_question(data, job["fact_id"], job["kind"], "Which?", "five", OPTIONS)
    assert question_of(open_part(data, MODEL, first))["text"] == "Which?"


def test_a_question_about_a_fact_that_is_gone_is_dropped(data):
    [part_id] = add_notes(data, Cells=5)
    open_part(data, MODEL, part_id)
    job = find_question_to_write(data)
    save_notes(data, MODEL, DAY, make_notes(Cells=6), None, replace=True)
    save_question(data, job["fact_id"], job["kind"], "Which?", "five", OPTIONS)
    assert read(data, "SELECT * FROM questions") == []


def test_options_are_saved_as_in_the_design(data):
    write_about_rubp(data, "choice")
    [[options]] = read(data, "SELECT options FROM questions")
    assert json.loads(options) == OPTIONS


def test_two_rounds_ask_about_every_fact_once_in_another_order(data):
    """By chance, 8 facts have the same order in 1 of 40,320 rounds."""
    [part_id] = add_notes(data, Cells=8)
    rounds = []
    for _ in range(2):
        finish_run(data, part_id, "round", right=0)
        rounds.append(facts_in_run(data))
    all_facts = [f"Cells fact number {n}" for n in range(1, 9)]
    assert rounds[0] == all_facts  # new facts, in the order of the notes
    assert sorted(rounds[1]) == all_facts
    assert rounds[1] != all_facts


def test_facts_with_a_question_of_another_kind_are_not_forgotten(data):
    """The next 4 questions are written ahead. Here they are choices, which nobody wants then."""
    [part_id] = add_notes(data, Cells=14)
    change_settings(data, kind="choice")
    finish_run(data, part_id, "round", right=0)
    write_all(data)
    first = facts_in_run(data)
    change_settings(data, kind="typed")
    assert write_all(data) == [f"Cells fact number {n}" for n in (11, 12, 13, 14)]
    finish_run(data, part_id, "round", right=0)
    assert len(set(first + facts_in_run(data))) == 14


def test_a_round_does_not_repeat_the_facts_of_the_practice(data):
    """With the settings of the start, a practice needs 2 of the 4 choices that are ready.

    The other 2 wait for the round. Their facts must not come up in the practice as well.
    """
    [part_id] = add_notes(data, Cells=14)
    open_part(data, MODEL, part_id)
    write_all(data)
    finish_run(data, part_id, "practice", right=0)
    write_all(data)
    asked = read(data, "SELECT DISTINCT fact_id FROM questions WHERE round_id IS NOT NULL")
    assert len(asked) == 14


def test_a_review_does_not_repeat_the_facts_of_the_one_before(data):
    [part_id] = add_notes(data, Cells=20)
    open_part(data, MODEL, part_id)
    write_all(data)
    finish_run(data, part_id, "round", right=10)
    day, reviews = DAY, []
    for _ in range(6):
        write_all(data)
        day += timedelta(days=21)
        finish_run(data, part_id, "review", right=4, today=day)
        reviews.append(set(facts_in_run(data)))
    assert [len(review) for review in reviews] == [4] * 6
    assert all(not one & next_one for one, next_one in zip(reviews, reviews[1:]))


@pytest.mark.parametrize("choices_ahead", [1, 2, 3])
def test_never_the_same_fact_twice_in_a_row(data, choices_ahead):
    """Typed questions are ready, and then the student wants both kinds.

    With 1 choice, the second place is empty and the third is not.
    """
    [part_id] = add_notes(data, Cells=3)
    change_settings(data, kind="typed")
    open_part(data, MODEL, part_id)
    write_all(data)
    change_settings(data, kind="mix")
    for _ in range(choices_ahead):
        write_question(data)
    start(data, part_id, "practice")
    facts = facts_in_run(data)
    assert len(facts) == 4 and len(set(facts)) == 3
    assert all(fact != next_fact for fact, next_fact in zip(facts, facts[1:]))


def test_the_facts_that_were_not_asked_for_the_longest_time_come_first(data):
    [part_id] = add_notes(data, Cells=12)
    change_settings(data, size=5)
    rounds = []
    for _ in range(4):
        finish_run(data, part_id, "round", right=0)
        rounds.append([int(fact.split()[-1]) for fact in facts_in_run(data)])
    assert rounds[:2] == [[1, 2, 3, 4, 5], [6, 7, 8, 9, 10]]
    assert rounds[2][:2] == [11, 12]
    from_the_first = set(rounds[2][2:])
    assert len(from_the_first) == 3 and from_the_first < {1, 2, 3, 4, 5}
    assert set(rounds[3][:2]) == {1, 2, 3, 4, 5} - from_the_first
    assert len(set(rounds[3])) == 5 and set(rounds[3][2:]) < {6, 7, 8, 9, 10}


def test_the_oldest_facts_come_back_with_all_their_questions(data):
    [part_id] = add_notes(data, Cells=2)
    open_part(data, MODEL, part_id)
    for number in range(1, 8):
        for fact_id in (1, 2):
            save_question(data, fact_id, "typed", f"Question {number} about {fact_id}?", "five")
    job = find_question_to_write(data)
    assert (job["fact_id"], job["kind"]) == (1, "choice")
    assert job["asked"] == [f"Question {number} about 1?" for number in range(1, 8)]


def test_the_questions_of_a_practice_and_those_written_ahead_are_earlier_questions(data):
    [part_id] = add_notes(data, Cells=1)
    finish_run(data, part_id, "practice", right=4)
    write_all(data)
    rows = read(data, "SELECT type, count(*) FROM questions LEFT JOIN rounds "
                      "ON rounds.id = round_id GROUP BY type ORDER BY type")
    assert rows == [(None, 1), ("practice", 4), ("round", 1)]
    change_settings(data, kind="typed")
    assert len(find_question_to_write(data)["asked"]) == 6


def test_a_failed_fact_is_not_used_until_try_again(data):
    first, second = add_notes(data, First=3, Second=3)
    change_settings(data, size=5)
    start_run(data, MODEL, DAY, first, "round")
    mark_failed(data, 1)
    assert write_all(data)[:3] == [
        "First fact number 2",
        "First fact number 3",
        "First fact number 2",  # the run has 3 places, so one fact is asked twice
    ]
    mark_failed(data, 4)  # a fact of the other part
    allow_failed_facts(data)
    assert read(data, "SELECT id FROM facts WHERE failed = 1") == [(4,)]
    assert find_question_to_write(data)["fact_id"] == 1


def test_a_run_without_a_usable_fact_is_stuck(data):
    [part_id] = add_notes(data, Cells=2)
    start_run(data, MODEL, DAY, part_id, "round")
    mark_failed(data, 1)
    assert get_study(data, MODEL)["run"]["stuck"] is False
    mark_failed(data, 2)
    assert find_question_to_write(data) is None
    assert get_study(data, MODEL)["run"]["stuck"] is True
    allow_failed_facts(data)
    assert get_study(data, MODEL)["run"]["stuck"] is False
    assert write_question(data) == "Cells fact number 1"


def test_replies_fit_the_questions(data):
    """The helpers of these tests: a right answer is right, and a wrong one is wrong."""
    [part_id] = add_notes(data, Cells=5)
    question = question_of(start(data, part_id))
    study = answer_question(data, MODEL, question["id"], **reply_to(question, right=False))
    assert question_of(study)["correct"] is False
