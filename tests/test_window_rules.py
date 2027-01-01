"""The tables "Rounds, worked out" and "Reviews, worked out" in docs/window/design.md."""

from datetime import date

import pytest

from window.rules import after_review, after_round, corrected_due, kind_at, needed, round_size


@pytest.mark.parametrize(
    "setting, facts, size, right_needed, choices",
    [(5, 11, 5, 5, 3), (10, 11, 10, 9, 5), (15, 20, 15, 14, 8), (10, 7, 7, 7, 4)],
)
def test_rounds_worked_out(setting, facts, size, right_needed, choices):
    assert round_size(setting, facts) == size
    assert needed(size) == right_needed
    kinds = [kind_at(position, size, "mix") for position in range(size)]
    assert kinds == ["choice"] * choices + ["typed"] * (size - choices)


def test_reviews_worked_out():
    step, due = after_round(9, 10, date(2026, 3, 1))
    assert (step, due) == (0, date(2026, 3, 4))

    for today, right, expected in [
        (date(2026, 3, 4), 4, (1, date(2026, 3, 11))),
        (date(2026, 3, 13), 3, (1, date(2026, 3, 20))),  # two days late
        (date(2026, 3, 20), 4, (2, date(2026, 4, 10))),
        (date(2026, 4, 10), 4, (2, date(2026, 5, 1))),
        (date(2026, 5, 1), 2, (None, None)),
    ]:
        step, due = after_review(step, right, today)
        assert (step, due) == expected


@pytest.mark.parametrize("size", range(1, 16))
def test_needed_is_the_smallest_number_with_90_percent(size):
    assert needed(size) * 100 >= size * 90
    assert (needed(size) - 1) * 100 < size * 90


def test_one_right_answer_less_is_not_enough():
    assert after_round(8, 10, date(2026, 3, 1)) == (None, None)
    assert after_round(4, 5, date(2026, 3, 1)) == (None, None)
    assert after_round(1, 1, date(2026, 3, 1)) == (0, date(2026, 3, 4))


def test_3_of_4_keeps_the_step_and_2_of_4_ends_it():
    today = date(2026, 12, 31)
    assert [after_review(step, 3, today) for step in (0, 1, 2)] == [
        (0, date(2027, 1, 3)),
        (1, date(2027, 1, 7)),
        (2, date(2027, 1, 21)),
    ]
    assert [after_review(step, 2, today) for step in (0, 1, 2)] == [(None, None)] * 3


@pytest.mark.parametrize("setting", ["choice", "typed"])
def test_without_mix_every_place_has_the_same_kind(setting):
    assert {kind_at(position, 10, setting) for position in range(10)} == {setting}


def test_a_day_that_is_too_far_away_is_corrected():
    today = date(2026, 3, 1)
    assert corrected_due(0, date(2031, 1, 1), today) == date(2026, 3, 4)
    assert corrected_due(1, date(2031, 1, 1), today) == date(2026, 3, 8)
    assert corrected_due(2, date(2031, 1, 1), today) == date(2026, 3, 22)
    # A day that fits stays, also one that has passed.
    assert corrected_due(2, date(2026, 3, 22), today) == date(2026, 3, 22)
    assert corrected_due(0, date(2026, 2, 1), today) == date(2026, 2, 1)
