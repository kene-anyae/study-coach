"""Helpers that several test files share."""

import pytest

from exercises.status import is_untouched


def needs_exercises(*numbers: int) -> pytest.MarkDecorator:
    """Skip the tests while one of these exercises is not started."""
    not_started = [number for number in numbers if is_untouched(number)]
    reason = " ".join(
        f"Exercise {number} is not started, see exercises\\ex{number}_lesson.md."
        for number in not_started
    )
    return pytest.mark.skipif(len(not_started) > 0, reason=reason)
