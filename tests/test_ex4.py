"""Tests of exercise 4. `python -m exercises 4` runs them.

They use your functions from exercises 1 to 3, and a fake model and a fake Mastery API.
"""

from types import SimpleNamespace

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command

from coach.nodes import Nodes
from coach.notes import Notes
from fakes import FakeApi, FakeModel, needs_exercises

pytestmark = needs_exercises(4)

YOUR_NODES = ["pick_category", "ask_student", "confirm_grade"]
FINISHED_NODES = [
    "check_progress",
    "write_question",
    "grade_answer",
    "count_answers",
    "save_answer",
]

# The arrows of the picture in the lesson.
ARROWS = {
    "START -> check_progress",
    "check_progress -> END (conditional)",
    "check_progress -> pick_category (conditional)",
    "pick_category -> write_question",
    "write_question -> ask_student",
    "ask_student -> grade_answer",
    "grade_answer -> confirm_grade",
    "confirm_grade -> count_answers",
    "count_answers -> save_answer",
    "save_answer -> check_progress",
}

NOTES = Notes(
    topic="Biology",
    sections={"Cells": "A cell has a nucleus.", "Plants": "Plants need light."},
    has_intro=False,
)

# recursion_limit: a graph that goes round and round without a pause must not run for minutes.
CONFIG = {"configurable": {"thread_id": "test"}, "recursion_limit": 25}


def fail(message):
    pytest.fail(message, pytrace=False)


def fake_api():
    return FakeApi(NOTES.topic, NOTES.sections)


def build(checkpointer=None, api=None, nodes=None):
    """Call the student's function, and check that it returns a graph."""
    # Imported here and not at the top, so a mistake in the file breaks only these tests.
    from exercises.ex4_build_graph import build_graph

    if nodes is None:
        nodes = Nodes(NOTES, FakeModel(), api or fake_api())
    graph = build_graph(nodes, checkpointer or InMemorySaver())

    if isinstance(graph, StateGraph):
        fail("build_graph returned the builder. Compile it, and return the result.")
    if not isinstance(graph, CompiledStateGraph):
        fail(f"build_graph must return the compiled graph.\nReturned: {graph!r}")
    return graph


def build_with(checkpointer, api):
    """Build a graph to run, and check that it saves its state in the right place."""
    graph = build(checkpointer, api)
    # LangGraph may keep a copy of the checkpointer, but the copy has the same storage.
    if getattr(graph.checkpointer, "storage", None) is not checkpointer.storage:
        fail(
            "The graph does not save its state in the checkpointer that build_graph was given.\n"
            "It would still pause, and LangGraph would show no error. But the question would be\n"
            "lost when the program ends. Look at the line that compiles the graph."
        )
    return graph


# What the graph looks like


def compare(kind, expected, actual, note=None):
    """Name everything that is missing, and everything that should not be there."""
    missing, extra = sorted(expected - actual), sorted(actual - expected)
    lines = []
    if missing:
        lines += [f"Missing {kind}:", *(f"  {name}" for name in missing)]
    if extra:
        lines += [f"Extra {kind}:", *(f"  {name}" for name in extra)]
    if not lines:
        return

    lines.append(f"Compare your {kind} with the picture in the lesson.")
    if any("(conditional)" in line for line in lines):
        lines.append("(conditional) means that a function decides whether to go there.")
    # An arrow to END can only come from LangGraph itself if its node has no other arrow.
    starts = [name.split(" -> ")[0] for name in actual]
    if any("-> END" in name and starts.count(name.split(" -> ")[0]) == 1 for name in extra):
        lines.append("LangGraph adds an arrow to END by itself if a node has no way on.")
    if note:
        lines.append(note)
    fail("\n".join(lines))


def test_the_nodes_are_those_of_the_picture():
    nodes = set(build().get_graph().nodes) - {"__start__", "__end__"}
    compare("nodes", {*FINISHED_NODES, *YOUR_NODES}, nodes)


def test_the_arrows_are_those_of_the_picture():
    graph = build()
    arrows = {
        arrow(edge.source, edge.target, edge.conditional) for edge in graph.get_graph().edges
    }
    # The drawing leaves out an arrow to END if the same node has other arrows.
    arrows |= {arrow(source, target) for source, target in graph.builder.edges}
    note = None
    if not graph.builder.branches and any("-> END (conditional)" in name for name in arrows):
        note = (
            "Your graph has no conditional edge, and it can never end. LangGraph then draws an\n"
            "arrow to END (conditional) from a node that it picks itself. Do not look there."
        )
    compare("arrows", ARROWS, arrows, note)


def arrow(source, target, conditional=False):
    names = {"__start__": "START", "__end__": "END"}
    text = f"{names.get(source, source)} -> {names.get(target, target)}"
    return f"{text} (conditional)" if conditional else text


# What the graph does


def test_each_node_runs_the_function_with_its_name(monkeypatch):
    from exercises import ex1_pick_category, ex3_pause, ex4_build_graph

    calls = []

    def stand_in(name):
        """Return a function that only notes its name."""

        def function(state):
            calls.append(name)
            return {}

        function.__name__ = name  # add_node uses it if it gets only a function
        return function

    for name in YOUR_NODES:
        function = stand_in(name)
        for module in [ex1_pick_category, ex3_pause, ex4_build_graph]:
            monkeypatch.setattr(module, name, function, raising=False)
    graph = build(nodes=SimpleNamespace(**{name: stand_in(name) for name in FINISHED_NODES}))

    for name, node in graph.nodes.items():
        if name == "__start__":
            continue
        calls.clear()
        node.invoke({"topic": "Biology"})
        if calls != [name]:
            fail(f'The node "{name}" must run the function {name}.\nIt ran: {calls}')


ENOUGH_ANSWERS = 20  # 10 in each category, and 9 of them correct


def test_a_run_from_the_first_question_to_mastery():
    checkpointer, api = InMemorySaver(), fake_api()
    graph = build_with(checkpointer, api)

    expected = []  # what Mastery API must have saved
    result = graph.invoke({"topic": "Biology"}, CONFIG)
    while pauses := result.get("__interrupt__"):
        pause = pauses[0].value
        if pause["kind"] == "question":
            check_saved(api, expected)
            if len(expected) == ENOUGH_ANSWERS:  # without this, some graphs would go on forever
                fail(
                    f"The student has given {ENOUGH_ANSWERS} answers. That is enough to master the "
                    "topic, but the graph asks\nanother question. After each saved answer, it must "
                    "get the new results and decide again."
                )
            category = pause["category"]
            reply = "right"
        else:
            # The student flips the first grade of each category.
            is_first = category not in [name for name, correct in expected]
            expected.append((category, not is_first))
            reply = "flip" if is_first else "keep"
        result = graph.invoke(Command(resume=reply), CONFIG)

    check_saved(api, expected)
    if not api.get_progress("Biology")["mastered"]:
        fail(
            f"The graph ended after {len(expected)} answers, but the topic is not mastered.\n"
            "It may end only when choose_next_step returns END."
        )


def check_saved(api, expected):
    """Every answer must be saved exactly once, with the final grade."""
    if api.answers != expected:
        fail(
            "Mastery API must have saved every grade that the student has confirmed, and each of "
            f"them once.\nExpected: {expected}\nSaved:    {api.answers}"
        )


def test_a_second_graph_continues_the_waiting_question():
    """The coach builds a new graph at every start. It must find the question from last time."""
    checkpointer, api = InMemorySaver(), fake_api()
    first_graph = build_with(checkpointer, api)
    waiting = first_graph.invoke({"topic": "Biology"}, CONFIG).get("__interrupt__")
    if not waiting:
        fail("The graph ended without a question.")

    second_graph = build_with(checkpointer, api)
    found = list(second_graph.get_state(CONFIG).interrupts)
    if found != waiting:
        fail(f"The second graph lost the question.\nExpected: {waiting}\nFound:    {found}")

    result = second_graph.invoke(Command(resume="right"), CONFIG)
    if result.get("answer") != "right" or not result.get("__interrupt__"):
        fail("The second graph did not go on to the grade after the answer.")
