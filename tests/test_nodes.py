"""The five finished nodes, each called alone with a state, a fake API and a fake model."""

import pytest

from coach.errors import MasteryError
from coach.nodes import Nodes
from coach.notes import Notes
from fakes import FakeApi, FakeModel

NOTES = Notes(
    topic="Biology",
    sections={"Cells": "A cell has a nucleus.", "Plants": "Plants need light."},
    has_intro=False,
)


@pytest.fixture
def api():
    return FakeApi("Biology", ["Cells", "Plants"])


@pytest.fixture
def model():
    return FakeModel()


@pytest.fixture
def nodes(api, model):
    return Nodes(NOTES, model, api)


def state_for_question(api, **more):
    return {
        "topic": "Biology",
        "progress": api.get_progress("Biology"),
        "category": "Plants",
        **more,
    }


# check_progress


def test_check_progress_returns_the_newest_results(nodes, api):
    api.record_answer("Biology", "Cells", True)
    changes = nodes.check_progress({"topic": "biology"})
    assert changes == {"progress": api.get_progress("Biology")}
    assert changes["progress"]["overall"]["answered"] == 1


@pytest.mark.parametrize("name", ["check_progress", "count_answers", "save_answer"])
def test_a_topic_that_has_disappeared_is_an_error(nodes, api, name):
    api.topic = None
    state = {"topic": "Biology", "category": "Cells", "correct": True, "answered_before": 0}
    with pytest.raises(MasteryError, match='"Biology" is no longer in Mastery API'):
        getattr(nodes, name)(state)
    assert api.answers == []


# write_question


def test_the_first_question(nodes, api, model):
    assert nodes.write_question(state_for_question(api)) == {
        "excerpt": "Plants need light.",
        "question": "Question 1 about Plants?",
        "asked": {"Plants": ["Question 1 about Plants?"]},
    }
    assert model.questions == [("Plants", "Plants need light.", [])]


def test_the_model_sees_the_earlier_questions_of_this_category_only(nodes, api, model):
    asked = {"Cells": ["What is in a cell?"], "Plants": ["What do plants need?"]}
    state = state_for_question(api, asked=asked)

    changes = nodes.write_question(state)

    assert model.questions[0][2] == ["What do plants need?"]
    assert changes["asked"] == {
        "Cells": ["What is in a cell?"],
        "Plants": ["What do plants need?", changes["question"]],
    }
    # A node must only read the state. LangGraph would not notice a change inside a list.
    assert asked == {"Cells": ["What is in a cell?"], "Plants": ["What do plants need?"]}


def test_only_the_last_5_questions_are_remembered(nodes, api):
    asked = {"Plants": ["1", "2", "3", "4", "5"]}
    changes = nodes.write_question(state_for_question(api, asked=asked))
    assert changes["asked"]["Plants"] == ["2", "3", "4", "5", changes["question"]]


def test_a_long_section_is_used_part_by_part(api, model):
    lines = ["a" * 3000, "b" * 3000, "c" * 3000]
    nodes = Nodes(Notes("Biology", {"Plants": "\n".join(lines)}, False), model, api)
    excerpts = []
    for _ in range(5):
        excerpts.append(nodes.write_question(state_for_question(api))["excerpt"])
        api.record_answer("Biology", "Plants", False)
        api.record_answer("Biology", "Cells", True)  # another category must not count
    assert excerpts == [*lines, *lines[:2]]


def test_the_notes_may_spell_a_category_in_another_case(api, model):
    # The topic was created from older notes. Its names stay as they were.
    nodes = Nodes(Notes("Biology", {"CELLS": "Text.", "PLANTS": "Light."}, False), model, api)
    assert nodes.write_question(state_for_question(api))["excerpt"] == "Light."


# grade_answer


@pytest.mark.parametrize("answer, correct", [("right", True), ("something else", False)])
def test_an_answer_is_graded_with_the_text_the_question_came_from(nodes, model, answer, correct):
    # Not with the notes: the student may have changed them while the question was waiting.
    changes = nodes.grade_answer(
        {"excerpt": "Old text.", "question": "What do plants need?", "answer": answer}
    )
    assert model.answers == [("Old text.", "What do plants need?", answer)]
    assert changes["correct"] is correct
    assert list(changes) == ["correct", "explanation"]
    assert isinstance(changes["explanation"], str)


# count_answers and save_answer


def test_count_answers_counts_the_answers_of_the_category(nodes, api):
    state = {"topic": "Biology", "category": "Plants"}
    assert nodes.count_answers(state) == {"answered_before": 0}
    api.answers += [("Plants", True), ("Plants", False), ("Cells", True)]
    assert nodes.count_answers(state) == {"answered_before": 2}


def test_a_category_is_found_in_another_case(nodes, api):
    # The topic was deleted and created again from notes with "cells", while a question waited.
    api.answers.append(("Cells", True))
    assert nodes.count_answers({"topic": "biology", "category": "cells"}) == {"answered_before": 1}


@pytest.mark.parametrize("correct", [True, False])
def test_save_answer_sends_the_final_grade(nodes, api, correct):
    state = {"topic": "Biology", "category": "Plants", "correct": correct, "answered_before": 0}
    assert nodes.save_answer(state) == {}
    assert api.answers == [("Plants", correct)]


def test_save_answer_sends_nothing_when_it_runs_again(nodes, api):
    api.answers += [("Plants", False), ("Cells", True)]
    state = {"topic": "Biology", "category": "Plants", "correct": True, "answered_before": 1}
    nodes.save_answer(state)
    nodes.save_answer(state)  # this is what LangGraph does after the program was killed
    assert api.answers == [("Plants", False), ("Cells", True), ("Plants", True)]


def test_an_answer_in_another_category_does_not_count(nodes, api):
    state = {"topic": "Biology", "category": "Plants", "correct": True, "answered_before": 0}
    api.answers.append(("Cells", True))
    nodes.save_answer(state)
    assert api.answers[1:] == [("Plants", True)]
