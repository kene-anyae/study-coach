"""Tests of exercise 1. `python -m exercises 1` runs them."""

import copy
from itertools import permutations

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


def state_with(categories, asked_last=None):
    """Return the state as it is when the coach calls pick_category."""
    state = {
        "topic": "Biology",
        "progress": {
            "topic": "Biology",
            "mastered": False,
            "overall": {"correct": 0, "answered": 0, "score": None},
            "categories": categories,
        },
    }
    if asked_last is not None:  # before the first question, the state has no such field
        state["category"] = asked_last
    return state


def check(categories, expected_name, rule=None):
    """Run the student's function and explain the difference if it returned something else.

    `rule` is the one that a wrong category breaks. Without it, SORTED_BY_HAND tells us.
    """
    # Imported here and not at the top, so a mistake in the file breaks only these tests.
    from exercises.ex1_pick_category import pick_category

    expected = {"category": expected_name}
    # The result must be the same before the first question, and whatever was asked last.
    for asked_last in [None, categories[0]["name"], categories[-1]["name"]]:
        # A copy, so the message below is right even if the function changes the list.
        returned = pick_category(state_with(copy.deepcopy(categories), asked_last))
        if returned == expected:
            continue

        table = "\n".join(
            f"  {number}. {item['name']}: {item['correct']} of {item['answered']} correct"
            for number, item in enumerate(categories, start=1)
        )
        message = f"The categories were:\n{table}\nExpected: {expected}\nReturned: {returned}"
        # Other mistakes, such as returning only the name, do not break a rule.
        if returned in [{"category": item["name"]} for item in categories]:
            rule = rule or broken_rule(returned["category"], expected_name)
            message += f"\nThis breaks {rule}"
        if asked_last is not None:  # without it, the result was right
            message += (
                f'\nstate["category"] was "{asked_last}", the category asked last. '
                "It must not change the result."
            )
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
    # All three need 8.
    check(
        [category("Leaves", 2, 2), category("Flowers", 2, 2), category("Roots", 2, 2)],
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


# Two lists, because Plants is the last one and has the highest score in the first list only.
@pytest.mark.parametrize(
    "categories",
    [
        [category("Cells", 19, 20), category("Plants", 10, 10)],
        [category("Plants", 9, 10), category("Cells", 20, 20)],
    ],
    ids=["fewest answers last", "fewest answers first"],
)
def test_still_chooses_when_every_category_needs_0(categories):
    check(categories, "Plants", RULE_2)


def test_a_new_topic_starts_with_the_first_category():
    # Every score is None here, so comparing scores would stop with an error.
    check([category("Leaves", 0, 0), category("Flowers", 0, 0)], "Leaves", RULE_3)


def test_one_category_only():
    check([category("Cells", 5, 5)], "Cells", RULE_1)


# Sorted by hand. A group holds the categories that need the same number of answers. A line in it
# holds those that also have the same number of answers so far. A category wins against all that
# stand further down. On the same line, the one that comes first in the tested list wins.
SORTED_BY_HAND = [
    [  # needs 14
        [category("Stems", 4, 6)],
    ],
    [  # needs 10
        [category("Leaves", 0, 0)],
        [category("Roots", 8, 10), category("Fruits", 8, 10)],
        [category("Seeds", 17, 20)],
    ],
    [  # needs 9
        [category("Moss", 0, 1), category("Algae", 1, 1)],
    ],
    [  # needs 1, after very many answers
        [category("Cells", 917, 1019)],
    ],
    [  # needs 0
        [category("Ferns", 9, 10)],
    ],
]


def winner_by_hand(categories):
    for group in SORTED_BY_HAND:
        for line in group:
            for item in categories:
                if item in line:
                    return item["name"]


def place_by_hand(name):
    """Return the group and the line in which this category stands."""
    for group in SORTED_BY_HAND:
        for line in group:
            if name in [item["name"] for item in line]:
                return group, line


def broken_rule(returned_name, expected_name):
    """Compare the places of the two names in the table. That is enough to name the rule."""
    returned_group, returned_line = place_by_hand(returned_name)
    expected_group, expected_line = place_by_hand(expected_name)
    if returned_group != expected_group:
        return RULE_1
    if returned_line != expected_line:
        return RULE_2
    return RULE_3


def test_every_order_of_every_small_group():
    """A wrong function can pass the examples above by accident. This tries 3609 lists."""
    all_categories = [item for group in SORTED_BY_HAND for line in group for item in line]
    for length in [1, 2, 3, 4]:  # short lists first, because their message is easier to understand
        for categories in permutations(all_categories, length):
            check(list(categories), winner_by_hand(categories))


def test_does_not_change_the_state():
    from exercises.ex1_pick_category import pick_category

    # Sorting this list by need, answers, score or name changes the order, in both directions.
    # So does moving the best category to the front. The first score is None.
    categories = [
        category("Leaves", 0, 0),  # needs 10
        category("Cells", 20, 20),  # needs 0
        category("Roots", 4, 6),  # needs 14
    ]
    state = state_with(categories, asked_last="Cells")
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
