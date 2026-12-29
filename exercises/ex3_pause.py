"""Exercise 3: wait for the student, twice. Read ex3_lesson.md first."""

from langgraph.types import interrupt

from coach.state import CoachState
from exercises.status import ExerciseNotDone


def ask_student(state: CoachState) -> dict:
    """Pause until the student has answered the question.

    Give interrupt() a dictionary with three fields: "kind", which is always the text
    "question", and "category" and "question" from the state. The reply is the student's answer.

    Return a dictionary with one field: "answer", the reply.
    """
    raise ExerciseNotDone(3)  # delete this line when you start


def confirm_grade(state: CoachState) -> dict:
    """Pause until the student has kept or flipped the grade.

    Give interrupt() a dictionary with three fields: "kind", which is always the text "grade",
    and "correct" and "explanation" from the state. The reply is the text "keep" or "flip".

    Return a dictionary with one field: "correct". It is the grade from the state if the reply
    is "keep", and the opposite if the reply is "flip".
    """
    raise ExerciseNotDone(3)  # delete this line when you start
