"""Exercise 1: choose the category to practise next. Read ex1_lesson.md first."""

from coach.progress import answers_needed
from coach.state import CoachState
from exercises.status import ExerciseNotDone


def pick_category(state: CoachState) -> dict:
    """Choose the category that needs most practice.

    Look at every category in state["progress"]["categories"] and take the one with the most
    answers needed. If several need the same number, take the one with the fewest answers so
    far. If they are still equal, take the one that comes first in the list.

    Return a dictionary with one field: "category", the name of that category.
    """
    raise ExerciseNotDone(1)  # delete this line when you start
