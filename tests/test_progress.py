import pytest

from coach.progress import answers_needed


def category(correct, answered):
    return {"name": "Cells", "correct": correct, "answered": answered, "score": None}


def passes(correct, answered):
    """Mastery API's rule for one category: at least 10 answers and at least 90%."""
    return answered >= 10 and correct * 100 >= answered * 90


def count_answers_needed(correct, answered):
    """Add correct answers one at a time until the category passes."""
    added = 0
    while not passes(correct + added, answered + added):
        added += 1
    return added


@pytest.mark.parametrize(
    "correct, answered, expected",
    [
        (19, 20, 0),
        (3, 3, 7),
        (4, 6, 14),
        (0, 0, 10),
    ],
)
def test_worked_example_from_the_design(correct, answered, expected):
    assert answers_needed(category(correct, answered)) == expected


def test_matches_counting_for_every_combination_up_to_60_answers():
    for answered in range(61):
        for correct in range(answered + 1):
            expected = count_answers_needed(correct, answered)
            assert answers_needed(category(correct, answered)) == expected, (correct, answered)
