"""The rules of rounds and reviews. No function here reads the clock or the database."""

from datetime import date, timedelta

SHORT_SIZE = 4            # questions in a practice and in a review
REVIEW_DAYS = (3, 7, 21)  # how long a part stays away at step 0, 1 and 2


def round_size(setting: int, facts: int) -> int:
    """A round never has more questions than the part has facts."""
    return min(setting, facts)


def needed(size: int) -> int:
    """Return how many right answers are at least 90 %. Whole numbers, so nothing is rounded wrongly."""
    return (size * 9 + 9) // 10


def kind_at(position: int, size: int, setting: str) -> str:
    """Return "choice" or "typed" for a place in a run. The first place is 0."""
    if setting != "mix":
        return setting
    return "choice" if position < (size + 1) // 2 else "typed"


def after_round(right: int, size: int, today: date) -> tuple[int | None, date | None]:
    """Return the step and the day the part comes back. (None, None) means not mastered."""
    if right < needed(size):
        return None, None
    return 0, today + timedelta(days=REVIEW_DAYS[0])


def after_review(step: int, right: int, today: date) -> tuple[int | None, date | None]:
    """All 4 right: the next step. 3 right: the same step again. Fewer: back to learning."""
    if right < SHORT_SIZE - 1:
        return None, None
    if right == SHORT_SIZE:
        step = min(step + 1, len(REVIEW_DAYS) - 1)
    return step, today + timedelta(days=REVIEW_DAYS[step])


def corrected_due(step: int, due: date, today: date) -> date:
    """A part never stays away longer than its step says. This repairs a clock that was wrong."""
    return min(due, today + timedelta(days=REVIEW_DAYS[step]))
