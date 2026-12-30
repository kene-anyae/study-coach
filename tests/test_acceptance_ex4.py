"""Acceptance tests for issue #5, "Run a full study session": criterion 8, exercise 4.

Written from the ticket and docs/design.md. This file contains no solution. The tests take the
graph that build_graph makes, change its plan just before it is compiled, and check that the
tests of exercise 4 notice it and say what is wrong. The tests of the lesson always run.
"""

import copy
import re

import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, StateGraph

import test_ex4
from exercises.status import EXERCISES_FOLDER
from fakes import needs_exercises

ROOT = EXERCISES_FOLDER.parent
LESSON = (EXERCISES_FOLDER / "ex4_lesson.md").read_text(encoding="utf-8")
LESSON_3 = (EXERCISES_FOLDER / "ex3_lesson.md").read_text(encoding="utf-8")
DESIGN = (ROOT / "docs" / "design.md").read_text(encoding="utf-8")

needs_solutions = needs_exercises(1, 2, 3, 4)


def arrows_of_the_picture(text):
    """Read the arrows of the coach's graph from the last picture that has all of them."""
    pictures = re.findall(r"```mermaid\n(.*?)```", text, re.S)
    [picture] = [picture for picture in pictures if "count_answers" in picture]
    names = {"begin([START])": "__start__", "finish([END])": "__end__"}
    arrows = set()
    for line in picture.splitlines():
        if match := re.match(r"\s*(\S+) -\.?->(\|.*?\|)? (\S+)$", line):
            source, label, target = match.groups()
            arrows.add((names.get(source, source), names.get(target, target), bool(label)))
    return arrows


ARROWS = arrows_of_the_picture(DESIGN)
FIXED_ARROWS = sorted((source, target) for source, target, conditional in ARROWS if not conditional)


# The tests of exercise 4 against changed graphs


@pytest.fixture
def results(monkeypatch):
    """Return a function that changes the plan, runs the tests of exercise 4, and returns the
    message of every test that failed."""

    def run(change=lambda plan: None, compile_options=lambda options: options):
        real_compile = StateGraph.compile

        def compile_changed(plan, checkpointer=None, **options):
            change(plan)
            return real_compile(plan, **compile_options({"checkpointer": checkpointer, **options}))

        failures = {}
        for name, test in vars(test_ex4).items():
            if not name.startswith("test_"):
                continue
            with monkeypatch.context() as patch:
                patch.setattr(StateGraph, "compile", compile_changed)
                arguments = [patch] if "monkeypatch" in test.__code__.co_varnames[:1] else []
                try:
                    test(*arguments)
                except (pytest.fail.Exception, Exception) as error:
                    failures[name] = str(error)
        return failures

    return run


def nice(name):
    return {"__start__": "START", "__end__": "END"}.get(name, name)


@needs_solutions
def test_ac8_the_solution_passes(results):
    assert results() == {}


@needs_solutions
@pytest.mark.parametrize("arrow", FIXED_ARROWS, ids=lambda arrow: "-".join(map(nice, arrow)))
def test_ac8_a_missing_arrow_is_named(results, arrow):
    failures = results(lambda plan: plan.edges.remove(arrow))
    first = next(iter(failures.values()))
    if arrow[0] == "__start__":
        assert "START" in first  # LangGraph itself refuses to compile this, and says why
    else:
        assert f"Missing arrows:\n  {nice(arrow[0])} -> {nice(arrow[1])}\n" in first


@needs_solutions
def test_ac8_the_missing_conditional_arrows_are_named(results):
    first = next(iter(results(lambda plan: plan.branches.clear()).values()))
    assert "  check_progress -> END (conditional)" in first
    assert "  check_progress -> pick_category (conditional)" in first


@needs_solutions
@pytest.mark.parametrize("has_plain_arrow", [False, True])
def test_ac8_the_note_about_a_graph_that_never_ends_is_true(results, has_plain_arrow):
    """Without the conditional edge, LangGraph ends the graph after check_progress. With a plain
    arrow in its place, the graph has no way out."""

    def change(plan):
        plan.branches.clear()
        if has_plain_arrow:
            plan.edges.add(("check_progress", "pick_category"))

    first = next(iter(results(change).values()))
    assert ("it can never end" in first) is has_plain_arrow
    assert ("  check_progress -> END\n" in first) is not has_plain_arrow


@needs_solutions
@pytest.mark.parametrize(
    "arrow",
    [("grade_answer", "count_answers"), ("save_answer", END), ("check_progress", END)],
    ids=lambda arrow: "-".join(map(nice, arrow)),
)
def test_ac8_an_extra_arrow_is_named(results, arrow):
    first = next(iter(results(lambda plan: plan.edges.add(arrow)).values()))
    assert f"Extra arrows:\n  {nice(arrow[0])} -> {nice(arrow[1])}\n" in first


@needs_solutions
def test_ac8_a_missing_node_is_named(results):
    def change(plan):
        del plan.nodes["count_answers"]
        plan.edges -= {("confirm_grade", "count_answers"), ("count_answers", "save_answer")}
        plan.edges.add(("confirm_grade", "save_answer"))

    assert "Missing nodes:\n  count_answers\n" in next(iter(results(change).values()))


@needs_solutions
def test_ac8_an_extra_node_is_named(results):
    def change(plan):
        plan.add_node("say_goodbye", lambda state: {})
        plan.edges.add(("say_goodbye", END))

    assert "Extra nodes:\n  say_goodbye\n" in next(iter(results(change).values()))


@needs_solutions
def test_ac8_a_node_with_the_wrong_function_is_named(results):
    def change(plan):
        nodes = plan.nodes
        nodes["count_answers"], nodes["save_answer"] = nodes["save_answer"], nodes["count_answers"]

    first = next(iter(results(change).values()))
    assert '"count_answers" must run the function count_answers' in first
    assert "save_answer" in first


@needs_solutions
@pytest.mark.parametrize(
    "other", [lambda: None, InMemorySaver, lambda: True], ids=["none", "a new one", "True"]
)
def test_ac8_a_graph_without_the_given_checkpointer_fails(results, other):
    failures = results(compile_options=lambda options: {**options, "checkpointer": other()})
    assert len(failures) == 2  # the run to mastery, and the second graph
    for message in failures.values():
        assert "checkpointer that build_graph was given" in message
        assert "compile" in message


@needs_solutions
def test_ac8_a_copy_of_the_given_checkpointer_passes(results):
    """LangGraph makes one if the environment variable LANGGRAPH_STRICT_MSGPACK is true."""

    def with_a_copy(options):
        return {**options, "checkpointer": copy.copy(options["checkpointer"])}

    assert results(compile_options=with_a_copy) == {}


@needs_solutions
def test_ac8_a_message_never_shows_the_code(results):
    messages = [
        *results(lambda plan: plan.edges.clear() or plan.edges.add(FIXED_ARROWS[0])).values(),
        *results(lambda plan: plan.branches.clear()).values(),
        *results(compile_options=lambda options: {}).values(),
    ]
    assert messages
    for message in messages:
        assert not re.search(r"add_node\(|add_edge\(|add_conditional_edges\(|compile\(", message)


# The lesson. Every claim about LangGraph is tried with the installed version.


def code_blocks(text):
    return [code for language, code in re.findall(r"^```(\w*)\n(.*?)^```", text, re.S | re.M)]


BLOCKS = code_blocks(LESSON)
PLANT = next(block for block in BLOCKS if "class Robot" in block)
CINEMA = next(block for block in code_blocks(LESSON_3) if "def sell_ticket" in block)


def run_example(code, capsys, *replacements):
    """Run an example of a lesson, and return its output and the error that stopped it."""
    for old, new in replacements:
        assert old in code
        code = code.replace(old, new)
    error = None
    try:
        exec(compile(code, "example.py", "exec"), {"__name__": "__main__"})
    except Exception as caught:
        error = f"{type(caught).__name__}: {caught}"
    return capsys.readouterr().out, error


def test_ac8_lesson_the_example_prints_what_the_lesson_shows(capsys):
    assert run_example(PLANT, capsys) == (BLOCKS[BLOCKS.index(PLANT) + 1], None)


def test_ac8_lesson_without_the_arrow_back_the_plant_is_watered_once(capsys):
    line = 'builder.add_edge("water", "measure")\n'
    output, error = run_example(PLANT, capsys, (line, ""))
    assert error is None
    assert output == "Wetness: 1\nFinished: {'wetness': 3}\n"


def test_ac8_lesson_the_error_for_a_spelling_mistake_is_real(capsys):
    line = 'add_edge("water", "measure")'
    error = run_example(PLANT, capsys, (line, 'add_edge("water", "mesure")'))[1]
    assert f"{error}\n" in BLOCKS


@pytest.mark.parametrize(
    "right, wrong, row, shown",
    [
        ("robot.water)", "robot.water())", 0, ["missing 1 required positional argument: 'state'"]),
        ('_edge("water", "measure")', '_edge(robot.water, "measure")', 1, ["object is not iterable"]),
        ('_edge("water", "measure")', '_edge(enough_water, "measure")', 1, ["object is not iterable"]),
        ('_edge("water", "measure")', '_edge("water", robot.measure)', 1, ["unknown node", "<bound method"]),
        ('_edge("water", "measure")', '_edge("water", enough_water)', 1, ["unknown node", "<function"]),
        ("_edge(START,", '_edge("START",', 2, ["unknown node", "START"]),
        ('_edge("water", "measure")', '_edge("water", "END")', 3, ["unknown node", "END"]),
        ('_edge("water", "measure")', '_edge("watr", "measure")', 4, ["unknown node"]),
    ],
)
def test_ac8_lesson_the_table_of_errors_is_real(capsys, right, wrong, row, shown):
    rows = LESSON.partition("look for its last line here:")[2].strip().splitlines()[2:7]
    message = rows[row].split(" | ")[0]
    error = run_example(PLANT, capsys, (right, wrong))[1]
    for text in shown:
        assert f"`{text}`" in message
        assert text in error


def test_ac8_lesson_without_a_checkpointer_only_the_reply_fails(capsys):
    without = ("compile(checkpointer=InMemorySaver())", "compile()")
    output, error = run_example(CINEMA, capsys, without)
    assert "Paused with:" in output
    assert output in BLOCKS
    assert f"{error}\n" in BLOCKS


def test_ac8_lesson_the_picture_and_the_table_are_those_of_the_design():
    assert len(ARROWS) == 10
    assert arrows_of_the_picture(LESSON) == ARROWS
    in_table = set(re.findall(r"^\| `(\w+)` \|", LESSON, re.M))
    assert in_table == {name for arrow in ARROWS for name in arrow[:2]} - {"__start__", "__end__"}
