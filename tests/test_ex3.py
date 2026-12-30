"""Tests of exercise 3. `python -m exercises 3` runs them.

Each function runs alone, in a small graph with one node, so exercise 4 is not needed.
"""

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command

from coach.state import CoachState
from fakes import needs_exercises

pytestmark = needs_exercises(3)


def check(name, state, reply, expected_pause, expected):
    """Run one of the student's functions until it pauses, send the reply, compare both."""
    # Imported here and not at the top, so a mistake in the file breaks only these tests.
    from exercises import ex3_pause

    returned = []  # stays empty until the function gets to its return line
    graph = graph_with_one_node(getattr(ex3_pause, name), returned)
    config = {"configurable": {"thread_id": "test"}}

    paused = graph.invoke(state, config).get("__interrupt__")
    if not paused:
        fail(f"{name} did not pause.", "a call to interrupt()", f"it returned {returned[0]}")
    if paused[0].value != expected_pause:
        fail(f"{name} gave interrupt() the wrong value.", expected_pause, paused[0].value)

    paused_again = graph.invoke(Command(resume=reply), config).get("__interrupt__")
    if paused_again:
        fail(f"{name} paused again after the reply.", "one pause", paused_again[0].value)
    if returned[0] != expected:
        fail(f"{name} returned the wrong value after the reply {reply!r}.", expected, returned[0])


def graph_with_one_node(function, returned):
    """Return a graph that runs the function and adds what it returned to the list."""

    def node(state: CoachState) -> dict:
        returned.append(function(state))
        # Not the student's value: if it is wrong, LangGraph would stop with its own error first.
        return {}

    builder = StateGraph(CoachState)
    builder.add_node("node", node)
    builder.add_edge(START, "node")
    builder.add_edge("node", END)
    return builder.compile(checkpointer=InMemorySaver())


def fail(problem, expected, actual):
    pytest.fail(f"{problem}\nExpected: {expected}\nActual:   {actual}", pytrace=False)


def test_ask_student_shows_the_question_and_returns_the_answer():
    question = "Where do the light reactions happen?"
    # The spaces and the capital letters show whether the answer comes back exactly as it was.
    answer = "  In the Stroma "
    check(
        "ask_student",
        state={
            "topic": "Photosynthesis",
            "category": "Light reactions",
            "excerpt": "They happen in the thylakoid membranes.",
            "question": question,
        },
        reply=answer,
        expected_pause={"kind": "question", "category": "Light reactions", "question": question},
        expected={"answer": answer},
    )


@pytest.mark.parametrize(
    "shown_grade, reply, final_grade",
    [(True, "keep", True), (False, "keep", False), (True, "flip", False), (False, "flip", True)],
    ids=["keep correct", "keep not correct", "flip correct", "flip not correct"],
)
def test_confirm_grade_shows_the_grade_and_returns_the_final_one(shown_grade, reply, final_grade):
    explanation = "Your notes say something else."
    check(
        "confirm_grade",
        state={
            "topic": "Photosynthesis",
            "category": "Light reactions",
            "answer": "in the stroma",
            "correct": shown_grade,
            "explanation": explanation,
        },
        reply=reply,
        expected_pause={"kind": "grade", "correct": shown_grade, "explanation": explanation},
        expected={"correct": final_grade},
    )
