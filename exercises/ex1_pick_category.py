"""Exercise 1: choose the category to practise next. Read ex1_lesson.md first."""

from coach.progress import answers_needed
from coach.state import CategoryProgress, CoachState


def practice_need(category: CategoryProgress) -> tuple[int, int]:
    """Return two numbers to compare categories by. The category with the larger pair goes first."""
    # Python compares the first numbers, and looks at the second ones only if those are equal.
    # The minus sign turns "fewest answers" into "largest number".
    return answers_needed(category), -category["answered"]


def pick_category(state: CoachState) -> dict:
    """Choose the category that needs most practice.

    Look at every category in state["progress"]["categories"] and take the one with the most
    answers needed. If several need the same number, take the one with the fewest answers so
    far. If they are still equal, take the one that comes first in the list.

    Return a dictionary with one field: "category", the name of that category.
    """
    categories = state["progress"]["categories"]

    chosen = categories[0]
    for category in categories[1:]:
        # Only ">", not ">=": if two are equal, the one that comes first in the list stays.
        if practice_need(category) > practice_need(chosen):
            chosen = category

    return {"category": chosen["name"]}
