"""Tests of exercise 2. `python -m exercises 2` runs them."""

import pytest

from fakes import needs_exercises

pytestmark = needs_exercises(2)


def check(mastered, correct, answered, expected):
    """Run the student's function and explain the difference if it returned something else."""
    # Imported here and not at the top, so a mistake in the file breaks only these tests.
    from exercises.ex2_choose_next_step import choose_next_step

    score = {
        "correct": correct,
        "answered": answered,
        "score": round(100 * correct / answered, 1) if answered else None,
    }
    progress = {
        "topic": "Biology",
        "mastered": mastered,
        "overall": score,
        "categories": [{"name": "Cells", **score}],
    }
    returned = choose_next_step({"topic": "Biology", "progress": progress})

    if returned != expected:
        pytest.fail(
            f'"mastered" was {mastered}, with {correct} of {answered} answers correct.\n'
            f"Expected: {expected!r}\nReturned: {returned!r}\n"
            "(END is a name for the text '__end__'.)",
            pytrace=False,
        )


def test_a_mastered_topic_ends():
    check(mastered=True, correct=10, answered=10, expected="__end__")


def test_a_topic_that_is_not_mastered_goes_on():
    check(mastered=False, correct=4, answered=6, expected="pick_category")


def test_a_new_topic_goes_on():
    check(mastered=False, correct=0, answered=0, expected="pick_category")


# Only Mastery API decides what "mastered" means. These two fail if the scores decide.


def test_perfect_scores_go_on_while_mastered_is_false():
    check(mastered=False, correct=20, answered=20, expected="pick_category")


def test_low_scores_end_when_mastered_is_true():
    check(mastered=True, correct=1, answered=5, expected="__end__")
