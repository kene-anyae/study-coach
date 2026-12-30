"""Tests of exercise 1. `python -m exercises 1` runs them."""

import copy

import pytest

from fakes import needs_exercises

pytestmark = needs_exercises(1)

# The three rules of the lesson. A test that fails names the one that was broken.
RULE_1 = "rule 1: take the category with the most answers needed."
RULE_2 = "rule 2: if several need the same number, take the one with the fewest answers so far."
RULE_3 = (
    "rule 3: if several need the same number and have the same number of\n"
    "answers so far, take the one that comes first in the list.\n"
    "Correct and wrong answers both count as answers."
)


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


def check(categories, expected_name, rule):
    """Run the student's function and explain the difference if it returned something else."""
    # Imported here and not at the top, so a mistake in the file breaks only these tests.
    from exercises.ex1_pick_category import pick_category

    returned = pick_category(state_with(categories))

    expected = {"category": expected_name}
    if returned != expected:
        table = "\n".join(
            f"  {number}. {item['name']}: {item['correct']} of {item['answered']} correct"
            for number, item in enumerate(categories, start=1)
        )
        message = f"The categories were:\n{table}\nExpected: {expected}\nReturned: {returned}"
        # Other mistakes, such as returning only the name, do not break a rule.
        if returned in [{"category": item["name"]} for item in categories]:
            message += f"\nThis breaks {rule}"
        pytest.fail(message, pytrace=False)


def test_takes_the_category_with_the_most_answers_needed():
    check(
        [
            category("Light reactions", 19, 20),  # needs 0
            category("Calvin cycle", 3, 3),  # needs 7
            category("Why it matters", 4, 6),  # needs 14
            category("Leaf structure", 0, 0),  # needs 10
        ],
        "Why it matters",
        RULE_1,
    )


def test_does_not_simply_take_the_lowest_score():
    # Cells has the lower score, but it has passed. Plants still needs 7 answers.
    check([category("Cells", 19, 20), category("Plants", 3, 3)], "Plants", RULE_1)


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
    check(categories, "Plants", RULE_2)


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
        RULE_3,
    )


# Each pair needs the same number and has the same number of answers, but not equally many
# correct ones. Both orders are here, because one order alone can be right by accident.
@pytest.mark.parametrize(
    "categories, expected_name",
    [
        ([category("Cells", 1, 1), category("Plants", 0, 1)], "Cells"),  # both need 9
        ([category("Plants", 0, 1), category("Cells", 1, 1)], "Plants"),
        ([category("Roots", 5, 5), category("Cells", 4, 5)], "Roots"),  # both need 5
    ],
    ids=["1 of 1 before 0 of 1", "0 of 1 before 1 of 1", "5 of 5 before 4 of 5"],
)
def test_correct_and_wrong_answers_both_count_as_answers(categories, expected_name):
    check(categories, expected_name, RULE_3)


def test_still_chooses_when_every_category_needs_0():
    check([category("Cells", 19, 20), category("Plants", 10, 10)], "Plants", RULE_2)


def test_a_new_topic_starts_with_the_first_category():
    # Every score is None here, so comparing scores would stop with an error.
    check([category("Leaves", 0, 0), category("Flowers", 0, 0)], "Leaves", RULE_3)


def test_one_category_only():
    check([category("Cells", 5, 5)], "Cells", RULE_1)


def test_does_not_change_the_state():
    from exercises.ex1_pick_category import pick_category

    state = state_with([category("Cells", 10, 10), category("Plants", 0, 0)])
    before = copy.deepcopy(state)
    pick_category(state)

    for field in before | state:  # the fields of both, because one could be new or deleted
        if state.get(field, "missing") != before.get(field, "missing"):
            pytest.fail(
                "pick_category must only read the state, not change it.\n"
                f'After your function ran, state["{field}"] was different.\n'
                "Look for a line that changes a list or a dictionary from the state.",
                pytrace=False,
            )
