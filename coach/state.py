"""The state that LangGraph passes from node to node and saves to disk after each step.

It holds plain values only (text, numbers, lists, dictionaries), because it is written to disk.
"""

from typing import TypedDict


class Score(TypedDict):
    correct: int
    answered: int
    score: float | None  # percentage, None when there are no answers


class CategoryProgress(Score):
    name: str


class Progress(TypedDict):
    """Exactly the body of Mastery API's GET /progress."""

    topic: str
    mastered: bool
    overall: Score
    categories: list[CategoryProgress]


class CoachState(TypedDict, total=False):
    """One study session. total=False, because the fields appear as the graph runs."""

    topic: str
    progress: Progress
    category: str
    excerpt: str  # the part of the notes the question came from
    question: str
    asked: dict[str, list[str]]  # category -> its last 5 questions, oldest first
    answer: str
    correct: bool  # the model's grade, then the student's final decision
    explanation: str
    answered_before: int  # answers in this category just before saving
