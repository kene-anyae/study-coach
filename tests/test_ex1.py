"""Tests of exercise 1. `python -m exercises 1` runs them."""

import copy

import pytest

from fakes import needs_exercises

pytestmark = needs_exercises(1)


def category(name, correct, answered):
    score = round(100 * correct / answered, 1) if answered else None
    return {"name": name, "correct": correct, "answered": answered, "score": score}


def state_with(categories):
    """Return the state as it is when the coach calls pick_category."""
    return {
        "topic": "Biology",
        "progress": {
            "topic": "Biology",
            "mastered": False,
            "overall": {"correct": 0, "answered": 0, "score": None},
            "categories": categories,
        },
    }


def check(categories, expected_name):
    """Run the student's function and explain the difference if it chose something else."""
    # Imported here and not at the top, so a mistake in the file breaks only these tests.
    from exercises.ex1_pick_category import pick_category

    returned = pick_category(state_with(categories))

    expected = {"category": expected_name}
    if returned != expected:
        table = "\n".join(
            f"  {number}. {item['name']}: {item['correct']} of {item['answered']} correct"
            for number, item in enumerate(categories, start=1)
        )
        pytest.fail(
            f"The categories were:\n{table}\nExpected: {expected}\nReturned: {returned}",
            pytrace=False,
        )


def test_takes_the_category_with_the_most_answers_needed():
    check(
        [
            category("Light reactions", 19, 20),  # needs 0
            category("Calvin cycle", 3, 3),  # needs 7
            category("Why it matters", 4, 6),  # needs 14
            category("Leaf structure", 0, 0),  # needs 10
        ],
        "Why it matters",
    )


def test_does_not_simply_take_the_lowest_score():
    # Cells has the lower score, but it has passed. Plants still needs 7 answers.
    check([category("Cells", 19, 20), category("Plants", 3, 3)], "Plants")


# Both need 10 more correct answers.
NEEDS_10_AFTER_10_ANSWERS = category("Cells", 8, 10)
NEEDS_10_AFTER_0_ANSWERS = category("Plants", 0, 0)


@pytest.mark.parametrize(
    "categories",
    [
        [NEEDS_10_AFTER_10_ANSWERS, NEEDS_10_AFTER_0_ANSWERS],
        [NEEDS_10_AFTER_0_ANSWERS, NEEDS_10_AFTER_10_ANSWERS],
    ],
    ids=["fewest answers last", "fewest answers first"],
)
def test_first_tie_rule_takes_the_fewest_answers(categories):
    check(categories, "Plants")


def test_second_tie_rule_takes_the_first_in_the_list():
    # The first name is neither the first nor the last in the alphabet, so sorting by name fails.
    check(
        [
            category("Light reactions", 10, 10),  # needs 0
            category("Leaves", 2, 2),  # needs 8, like the next two
            category("Flowers", 2, 2),
            category("Roots", 2, 2),
        ],
        "Leaves",
    )


def test_still_chooses_when_every_category_needs_0():
    check([category("Cells", 19, 20), category("Plants", 10, 10)], "Plants")


def test_a_new_topic_starts_with_the_first_category():
    # Every score is None here, so comparing scores would stop with an error.
    check([category("Leaves", 0, 0), category("Flowers", 0, 0)], "Leaves")


def test_one_category_only():
    check([category("Cells", 5, 5)], "Cells")


def test_does_not_change_the_state():
    from exercises.ex1_pick_category import pick_category

    state = state_with([category("Cells", 10, 10), category("Plants", 0, 0)])
    before = copy.deepcopy(state)
    pick_category(state)

    if state != before:
        pytest.fail(
            "pick_category must only read the state, not change it.\n"
            f"State before: {before}\nState after:  {state}",
            pytrace=False,
        )
