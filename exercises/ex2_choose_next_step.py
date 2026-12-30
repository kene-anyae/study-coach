"""Exercise 2: decide whether the coach goes on. Read ex2_lesson.md first."""

from typing import Literal

from langgraph.graph import END

from coach.state import CoachState
from exercises.status import ExerciseNotDone


def choose_next_step(state: CoachState) -> Literal["pick_category", "__end__"]:
    """Name the next step after the coach has read the progress.

    Return END if Mastery API says that the topic is mastered. Otherwise return the text
    "pick_category". Do not work out from the scores whether the topic is mastered.
    """
    raise ExerciseNotDone(2)  # delete this line when you start
