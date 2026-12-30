"""Acceptance tests for issue #4, "Add exercises 1 to 3 and the check command".

Written from the ticket and docs/design.md. Each test name holds the number of the
criterion it checks: test_ac1_..., test_ac2_... and so on.

The real exercise tests run here against made-up student files, in a copy of the project.
So these tests give the same result whether the exercises are untouched or solved.
This file contains no solution: a version that must be right looks the expected value up in
the test that calls it.
"""

import ast
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import textwrap
from pathlib import Path
from typing import TypedDict

import pytest
import yaml  # comes with LangChain
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph

from coach.progress import answers_needed
from exercises.__main__ import main
from exercises.status import EXERCISES, EXERCISES_FOLDER

ROOT = EXERCISES_FOLDER.parent

# --- Made-up student files ---------------------------------------------------

LOOK_UP = '''
import sys

def from_test(name):
    """Look a value up in the test that is calling. Nothing here knows the right answer."""
    frame = sys._getframe()
    while frame and name not in frame.f_locals:
        frame = frame.f_back
    return frame.f_locals[name] if frame else None
'''


def stub(number):
    """An exercise as it is delivered, in the form that docs/design.md shows."""
    functions = "".join(
        f'\n\ndef {name}(state: CoachState) -> dict:\n    """What to return."""\n'
        f"    raise ExerciseNotDone({number})  # delete this line when you start\n"
        for name in EXERCISES[number].functions
    )
    return (
        f'"""Exercise {number}."""\n\nfrom coach.state import CoachState\n'
        f"from exercises.status import ExerciseNotDone\n{functions}"
    )


def version(number, body):
    """An exercise in which every function has this body."""
    body = textwrap.indent(textwrap.dedent(body).strip(), "    ")
    functions = [f"\n\ndef {name}(state):\n{body}\n" for name in EXERCISES[number].functions]
    # Only where it is needed, because importing LangGraph is slow.
    pause = "from langgraph.types import interrupt\n" if number == 3 else ""
    return pause + LOOK_UP + "".join(functions)


def pausing(shown, returned):
    """Exercise 3 with functions that show one value and return another."""
    return version(3, f"reply = interrupt({shown})\nreturn {returned}")


RIGHT = {
    1: version(1, 'return {"category": from_test("expected_name")}'),
    2: version(2, 'return from_test("expected")'),
    3: pausing('from_test("expected_pause")', 'from_test("expected")'),
}

RAISE = "    raise ExerciseNotDone(1)  # delete this line when you start\n"
assert RAISE in stub(1)

# Every way to be "started" in the design's table, and what students do to a file by accident.
STARTED = {
    "line deleted and nothing else": stub(1).replace(RAISE, ""),
    "code above the line": stub(1).replace(RAISE, "    print(state)\n" + RAISE),
    "code outside the function": stub(1) + "\nLIMIT = 10\n",
    "missing colon": stub(1).replace("-> dict:", "-> dict"),
    "wrong indentation": stub(1).replace(RAISE, "    x = 1\n      y = 2\n"),
    "code not indented": stub(1).replace(RAISE, "return {}\n"),
    "misspelled import": RIGHT[1].replace("import sys", "import sys, coach.progres"),
    "renamed": RIGHT[1].replace("pick_category", "pick_categories"),
    "renamed but not written": stub(1).replace("pick_category", "pick_categories"),
    "calls exit()": version(1, "exit()"),
    "empty file": "",
    "deleted file": None,
    "saved as UTF-16": b"\xff\xfe" + RIGHT[1].encode("utf-16-le"),
    "not written, saved as UTF-16": b"\xff\xfe" + stub(1).encode("utf-16-le"),
    "not saved as UTF-8": stub(1).replace(RAISE, "    # caf\u00e9\n" + RAISE).encode("cp1252"),
}

WRONG_1 = {
    # Takes the first of the lowest scores. A score of None counts as 0.
    "lowest score first": version(
        1,
        """
        categories = state["progress"]["categories"]
        names = {item["score"] or 0: item["name"] for item in reversed(categories)}
        return {"category": names[sorted(names)[0]]}
        """,
    ),
    "returns the whole state": version(
        1, 'return {**state, "category": from_test("expected_name")}'
    ),
    "changes the state": version(
        1,
        'state["category"] = from_test("expected_name")\nreturn {"category": state["category"]}',
    ),
    "returns the name only": version(1, 'return from_test("expected_name")'),
    "returns nothing": version(1, 'print(from_test("expected_name"))'),
}

WRONG_2 = {
    "decides from the scores": version(
        2, 'return ["pick_category", "__end__"][state["progress"]["overall"]["score"] == 100]'
    ),
    "swapped": version(2, 'return ({"pick_category", "__end__"} - {from_test("expected")}).pop()'),
    "END in quotes": version(2, 'return from_test("expected").replace("__end__", "END")'),
    "returns a dictionary": version(2, 'return {"next": from_test("expected")}'),
    "returns nothing": version(2, "pass"),
}

WRONG_3 = {
    "keep and flip swapped": pausing(
        'from_test("expected_pause")',
        '{key: value if key == "answer" else not value'
        ' for key, value in from_test("expected").items()}',
    ),
    "returns the whole state": pausing(
        'from_test("expected_pause")', '{**state, **from_test("expected")}'
    ),
    "returns the reply as the grade": pausing(
        'from_test("expected_pause")', 'dict.fromkeys(from_test("expected"), reply)'
    ),
    "ignores the reply": pausing(
        'from_test("expected_pause")', '{key: state.get(key) for key in from_test("expected")}'
    ),
    "wrong kind": pausing('{**from_test("expected_pause"), "kind": "x"}', 'from_test("expected")'),
    "shows a text": pausing('str(from_test("expected_pause"))', 'from_test("expected")'),
    "does not pause": version(3, 'return from_test("expected")'),
    "calls input()": version(3, "return input()"),
    "hides the pause in try": version(
        3,
        """
        try:
            interrupt(from_test("expected_pause"))
        except Exception:
            pass
        return from_test("expected")
        """,
    ),
}

# The first function is right, the second one is as delivered.
HALF_3 = RIGHT[3][: RIGHT[3].index("def confirm_grade")] + stub(3)[stub(3).index("def confirm") :]
HALF_3 = "from exercises.status import ExerciseNotDone\nCoachState = dict\n" + HALF_3

# Writes down the categories of every check, so we can see which cases the tests contain.
# It is always right, because a test stops at the first wrong result.
WRITES_DOWN_THE_CASES = version(
    1,
    """
    import json
    winner = from_test("expected_name")
    with open("cases.txt", "a") as file:
        print(json.dumps([winner, state["progress"]["categories"]]), file=file)
    return {"category": winner}
    """,
)

# --- A copy of the project, and running the real exercise tests in it ----------

# One process for all versions of an exercise, because importing LangGraph takes two seconds.
RUN_VERSIONS = '''
import json, sys
from collections import defaultdict
from pathlib import Path
import pytest

class Results:
    def __init__(self):
        self.tests, self.message = defaultdict(list), ""
    def pytest_runtest_logreport(self, report):
        if report.when == "call" or not report.passed:
            self.tests[report.outcome].append(report.nodeid.partition("::")[2])
            self.message = self.message or report.longreprtext

number, file = sys.argv[1], Path("exercises", sys.argv[2])
answers = {}
for name, source in json.loads(Path(f"versions{number}.json").read_text()).items():
    file.unlink(missing_ok=True)
    if source is not None:
        file.write_bytes(source.encode("latin-1"))
    for module in [m for m in sys.modules if m.startswith(("exercises", "fakes", "test_ex"))]:
        del sys.modules[module]
    results = Results()
    exit_code = pytest.main(["-q", f"tests/test_ex{number}.py"], plugins=[results])
    answers[name] = {"exit_code": exit_code, "message": results.message, **results.tests}
Path(f"answers{number}.json").write_text(json.dumps(answers))
'''


# Without the first, Python could run an older version of a file that changes quickly.
ENVIRONMENT = os.environ | {"PYTHONDONTWRITEBYTECODE": "1", "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"}


def as_bytes(source):
    return source.encode("utf-8") if isinstance(source, str) else source


def write_exercise(project, number, source):
    (project / "exercises" / EXERCISES[number].file_name).write_bytes(as_bytes(source))


def run_python(project, *arguments, **environment):
    """Run Python in the project, and return the exit code and the output."""
    result = subprocess.run(
        [sys.executable, *arguments],
        cwd=project,
        env=ENVIRONMENT | environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=60,
    )
    return result.returncode, result.stdout.decode("utf-8", "replace").replace("\r\n", "\n")


@pytest.fixture(scope="module")
def project(tmp_path_factory):
    """A copy with untouched exercises, in a folder that is not easy for programs."""
    folder = tmp_path_factory.mktemp("acceptance") / "my projects" / "study coach \u0142\u00f3"
    ignore = shutil.ignore_patterns("__pycache__")
    for name in ("coach", "exercises"):
        shutil.copytree(ROOT / name, folder / name, ignore=ignore)
    (folder / "tests").mkdir()
    for path in [*ROOT.glob("tests/test_ex?.py"), ROOT / "tests/fakes.py"]:
        shutil.copy(path, folder / "tests")
    shutil.copy(ROOT / "pytest.ini", folder)
    (folder / "run_versions.py").write_text(RUN_VERSIONS, encoding="utf-8")
    for number in EXERCISES:
        write_exercise(folder, number, stub(number))
    return folder


@pytest.fixture(scope="module")
def results(project):
    """Run the real tests of each exercise once for each version of its file."""
    versions = {number: {"untouched": stub(number), "right": RIGHT[number]} for number in RIGHT}
    versions[1] |= STARTED | WRONG_1 | {"writes down the cases": WRITES_DOWN_THE_CASES}
    versions[1]["right, saved by Notepad"] = (
        b"\xef\xbb\xbf" + RIGHT[1].replace("\n", "\r\n").encode("utf-8")
    )
    versions[2] |= WRONG_2
    versions[3] |= WRONG_3 | {"only ask_student": HALF_3}

    processes = {}  # all three at once, because each of them needs a few seconds
    for number, sources in versions.items():
        # JSON has no bytes, and latin-1 turns every byte into one character and back.
        as_text = {
            name: source if source is None else as_bytes(source).decode("latin-1")
            for name, source in sources.items()
        }
        (project / f"versions{number}.json").write_text(json.dumps(as_text))
        processes[number] = subprocess.Popen(
            [sys.executable, "run_versions.py", str(number), EXERCISES[number].file_name],
            cwd=project,
            env=ENVIRONMENT,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )

    results = {}
    empty = {"passed": [], "failed": [], "skipped": []}
    for number, process in processes.items():
        output = process.communicate(timeout=60)[0]
        assert process.returncode == 0, output.decode("utf-8", "replace")
        write_exercise(project, number, stub(number))
        answers = json.loads((project / f"answers{number}.json").read_text())
        results[number] = {name: empty | answer for name, answer in answers.items()}
    return results


# --- Criterion 1: pytest passes with untouched exercises and says what it skipped ----


def test_ac1_untouched_exercises_are_skipped_with_the_reason(project):
    exit_code, output = run_python(project, "-m", "pytest")
    assert exit_code == 0, output
    assert re.search(r"= \d+ skipped in", output), output  # nothing passed and nothing failed
    for number in (1, 2, 3):
        reason = f"Exercise {number} is not started, see exercises\\ex{number}_lesson.md."
        assert reason in output


# --- Criterion 2: the check command ------------------------------------------


def test_ac2_not_started(project):
    # pytest alone ends with 0 here (see the test above), so this must not be "passed".
    assert run_python(project, "-m", "exercises", "3") == (
        1,
        "Exercise 3 is not started. Read exercises\\ex3_lesson.md, "
        "then edit exercises\\ex3_pause.py.\n",
    )


def test_ac2_passed_not_finished_and_not_started_in_one_run(project):
    write_exercise(project, 1, RIGHT[1])
    write_exercise(project, 2, WRONG_2["swapped"])
    try:
        answer = run_python(project, "-m", "exercises")
    finally:
        write_exercise(project, 1, stub(1))
        write_exercise(project, 2, stub(2))
    assert answer == (
        1,
        "Exercise 1: passed\nExercise 2: not finished\nExercise 3: not started\n",
    )


@pytest.mark.parametrize(
    "source, expected_code, expected_end",
    [
        (RIGHT[1], 0, "\nExercise 1 passed.\nNext, read exercises\\ex2_lesson.md.\n"),
        (
            version(1, 'print("\u2192 \u65e5\u672c")\nreturn {"category": "\u2192 \U0001f600"}'),
            1,
            "\nExercise 1 is not finished yet. Start with the first failure above.\n",
        ),
        (
            STARTED["missing colon"],
            1,
            "\nExercise 1 is not finished yet. Start with the first failure above.\n",
        ),
    ],
    ids=["passed", "failed, with characters the console cannot show", "syntax error"],
)
def test_ac2_one_exercise_in_an_old_console(project, source, expected_code, expected_end):
    write_exercise(project, 1, source)
    try:
        exit_code, output = run_python(
            project, "-m", "exercises", "1", PYTHONIOENCODING="cp1252", PYTHONUTF8="0"
        )
    finally:
        write_exercise(project, 1, stub(1))
    assert exit_code == expected_code, output
    assert output.endswith(expected_end)
    assert "test session starts" in output  # pytest's own output comes first
    assert "INTERNALERROR" not in output


@pytest.mark.parametrize("arguments", [["0"], ["99"], ["-1"], ["abc"], ["1", "2"], ["1.0"], [""]])
def test_ac2_other_arguments_show_the_usage(arguments, capsys):
    with pytest.raises(SystemExit) as stopped:
        main(arguments)
    assert stopped.value.code == 2
    assert "usage: python -m exercises" in capsys.readouterr().err


# --- Criterion 3: a started exercise is never skipped --------------------------


@pytest.mark.parametrize("name", STARTED)
def test_ac3_a_started_exercise_fails_and_is_not_skipped(results, name):
    result = results[1][name]
    assert result["exit_code"] == 1
    assert result["skipped"] == []
    assert result["failed"]


def test_ac3_one_of_two_functions_done(results):
    result = results[3]["only ask_student"]
    assert result["exit_code"] == 1
    assert result["skipped"] == []


@pytest.mark.parametrize("number", [1, 2, 3])
def test_ac3_only_an_untouched_exercise_is_skipped(results, number):
    untouched = results[number]["untouched"]
    assert untouched["exit_code"] == 0
    assert untouched["skipped"] and not untouched["passed"] and not untouched["failed"]


# --- Criterion 4: the exercise tests ------------------------------------------


@pytest.mark.parametrize("number", [1, 2, 3])
def test_ac4_right_results_are_accepted(results, number):
    # Without this, the tests below could pass because everything is rejected.
    right = results[number]["right"]
    assert right["exit_code"] == 0, right["message"]
    assert right["passed"] and not right["skipped"]


def test_ac4_a_file_saved_by_notepad_is_accepted(results):
    # With a byte order mark and Windows line ends.
    assert results[1]["right, saved by Notepad"]["exit_code"] == 0


@pytest.mark.parametrize(
    "number, name",
    [(1, name) for name in WRONG_1] + [(2, name) for name in WRONG_2] + [(3, n) for n in WRONG_3],
)
def test_ac4_wrong_solutions_are_rejected(results, number, name):
    result = results[number][name]
    assert result["exit_code"] == 1
    assert result["failed"]


@pytest.mark.parametrize(
    "number, name, words",
    [
        (1, "returns the whole state", ["Expected: {'category': 'Why it matters'}", "Returned: {"]),
        (1, "changes the state", ["only read the state"]),
        (1, "returns nothing", ["Returned: None"]),
        (2, "END in quotes", ["Expected: '__end__'", "Returned: 'END'"]),
        (2, "decides from the scores", ['"mastered" was False', "20 of 20"]),
        (3, "does not pause", ["ask_student did not pause", "interrupt()"]),
        (3, "wrong kind", ["gave interrupt() the wrong value", "'kind': 'x'"]),
        (3, "keep and flip swapped", ["reply 'keep'", "{'correct': True}", "{'correct': False}"]),
    ],
)
def test_ac4_the_first_failure_points_at_the_mistake(results, number, name, words):
    message = results[number][name]["message"]
    for word in words:
        assert word in message
    # A long traceback would hide the message from a beginner.
    assert "Traceback" not in message and "site-packages" not in message


def cases_of_exercise_1(results, project):
    """Return the right name and the categories of every check in tests/test_ex1.py."""
    assert results[1]["writes down the cases"]["exit_code"] == 0
    return [json.loads(line) for line in (project / "cases.txt").read_text().splitlines()]


def test_ac4_exercise_1_tests_can_tell_correct_from_answered(results, project):
    """The first tie rule is "fewest answers". Using "correct" there must not pass.

    That only shows if two categories need the same and have the same number of answers, but
    not the same number of correct ones. Then the first in the list wins. Both orders are
    needed: one shows "fewest correct answers", the other one "fewest wrong answers".
    """
    first_is = set()
    for winner_name, categories in cases_of_exercise_1(results, project):
        for winner in categories:
            if winner["name"] != winner_name:
                continue
            for rival in categories:
                same_need = answers_needed(rival) == answers_needed(winner)
                if same_need and rival["answered"] == winner["answered"]:
                    if rival["correct"] < winner["correct"]:
                        first_is.add("better")
                    elif rival["correct"] > winner["correct"]:
                        first_is.add("worse")
    assert first_is == {"better", "worse"}, (
        "No test has a tie such as 1 of 1 and 0 of 1, in both orders. "
        "So a wrong tie rule is reported as passed."
    )


def test_ac4_exercise_1_tests_reject_comparing_with_the_category_before(results, project):
    """A common mistake in a loop: compare with the one before, not with the best one so far.

    Then the last category that needs more than the one before it is chosen. That is only wrong
    if the numbers go down after the largest one and then up again, such as 14, 0, 7.
    """
    for winner_name, categories in cases_of_exercise_1(results, project):
        needed = [answers_needed(item) for item in categories]
        rises = [i for i in range(1, len(needed)) if needed[i] > needed[i - 1]]
        if rises and needed[rises[-1]] < max(needed):
            return
    pytest.fail(
        "No test has numbers such as 14, 0, 7. So a loop that compares each category only "
        "with the one before it is reported as passed.",
        pytrace=False,
    )


# --- Criterion 5: the lessons --------------------------------------------------


def read_lesson(number):
    return (EXERCISES_FOLDER / f"ex{number}_lesson.md").read_text(encoding="utf-8")


def code_blocks(text, language="python"):
    blocks = re.findall(r"^```(\w*)\n(.*?)^```$", text, flags=re.MULTILINE | re.DOTALL)
    return [code for name, code in blocks if name == language]


def run_block(block):
    names = {}
    exec(block, names)
    return names


@pytest.mark.parametrize("number", [1, 2, 3])
def test_ac5_headings_and_hints(number):
    lesson = read_lesson(number)
    headings = re.findall(r"^## (.+)$", lesson, flags=re.MULTILINE)
    assert headings == ["What you will learn", "The idea", "Your task", "Check it", "Hints"]

    hints = lesson.partition("## Hints")[2]
    assert re.findall(r"<summary>Hint (\d)", hints) == ["1", "2", "3"]
    assert hints.count("<details>") == hints.count("</details>") == 3


@pytest.mark.parametrize("number", [1, 2, 3])
def test_ac5_no_code_in_a_lesson_defines_an_exercise_function(number):
    for block in code_blocks(read_lesson(number)):
        for exercise in EXERCISES.values():
            assert not any(f"def {name}" in block for name in exercise.functions)


def test_ac5_lesson_1_numbers_are_right():
    lesson = read_lesson(1)
    rows = re.findall(r"^\| (.+?) \| (\d+) of (\d+) \| (\d+) \|$", lesson, flags=re.MULTILINE)
    assert len(rows) == 7
    for name, correct, answered, needed in rows:
        category = {"name": name, "correct": int(correct), "answered": int(answered)}
        assert answers_needed(category) == int(needed), name


def test_ac5_lesson_1_example_returns_what_the_table_says():
    add_up = run_block(code_blocks(read_lesson(1))[0])["add_up"]
    state = {"customer": "Ada", "prices": [3, 4]}
    assert add_up(state) == {"total": 7}
    assert state == {"customer": "Ada", "prices": [3, 4]}


def test_ac5_lesson_2_example_returns_what_the_table_says():
    lesson = read_lesson(2)
    after_coin = run_block(code_blocks(lesson)[0])["after_coin"]
    rows = re.findall(r'^\| (\d) \| (\d) \| `"(\w+)"` \|', lesson, flags=re.MULTILINE)
    assert len(rows) == 3
    for paid, price, next_node in rows:
        assert after_coin({"paid": int(paid), "price": int(price)}) == next_node
    assert END == "__end__"


def test_ac5_lesson_2_says_which_tests_fail_when_the_scores_decide(results):
    assert "Two of the tests have scores that do not fit the decision" in read_lesson(2)
    assert results[2]["decides from the scores"]["failed"] == [
        "test_perfect_scores_go_on_while_mastered_is_false",
        "test_low_scores_end_when_mastered_is_true",
    ]


def test_ac5_lesson_3_example_prints_exactly_what_the_lesson_shows(project):
    lesson = read_lesson(3)
    # The lesson says: save it in the folder above the project, and run it from the project.
    (project.parent / "cinema.py").write_text(code_blocks(lesson)[0], encoding="utf-8")
    assert run_python(project, "..\\cinema.py") == (0, code_blocks(lesson, language="")[0])


def test_ac5_lesson_3_says_how_many_tests_pass_when_half_is_done(results):
    assert "When only `ask_student` is done, 1 test passes and 4 fail." in read_lesson(3)
    half = results[3]["only ask_student"]
    assert (len(half["passed"]), len(half["failed"])) == (1, 4)


class Basket(TypedDict, total=False):
    prices: list[int]
    total: int


def test_ac5_lesson_1_is_right_about_what_sorting_does_to_the_file_on_disk(tmp_path):
    """The lesson may not say that the state on disk keeps the old order. The real saver changes it."""

    def sort_in_place(state):
        state["prices"].sort()
        return {"total": sum(state["prices"])}

    builder = StateGraph(Basket)
    builder.add_node("sort_in_place", sort_in_place)
    builder.add_edge(START, "sort_in_place")
    builder.add_edge("sort_in_place", END)
    config = {"configurable": {"thread_id": "Ada"}}

    prices_on_disk = None
    for is_first_run in (True, False):
        connection = sqlite3.connect(tmp_path / "shop.sqlite", check_same_thread=False)
        try:
            graph = builder.compile(checkpointer=SqliteSaver(connection))
            if is_first_run:
                graph.invoke({"prices": [4, 3]}, config, durability="sync")
            else:
                prices_on_disk = graph.get_state(config).values["prices"]
        finally:
            connection.close()

    says_old = "the state on disk keeps the old one" in read_lesson(1)
    assert not says_old or prices_on_disk == [4, 3], (
        f"The lesson says that the disk keeps the old order [4, 3], but it has {prices_on_disk}."
    )


def test_ac5_readme_explains_messages_that_really_appear(project, results):
    readme = (EXERCISES_FOLDER / "README.md").read_text(encoding="utf-8")
    messages = re.findall(r"^\| `([^`]+)` \|", readme, flags=re.MULTILINE)
    assert len(messages) == 3
    run_button, utf_16, input_call = messages

    for number in EXERCISES:
        output = run_python(project, f"exercises\\{EXERCISES[number].file_name}")[1]
        assert run_button in output
    for name in ("saved as UTF-16", "not written, saved as UTF-16"):
        assert utf_16 in results[1][name]["message"]
    assert input_call in results[3]["calls input()"]["message"]


# --- Criterion 6: the exercises do not import each other -------------------------


@pytest.mark.parametrize("number", [1, 2, 3])
def test_ac6_no_exercise_imports_another_one(number):
    source = (EXERCISES_FOLDER / EXERCISES[number].file_name).read_bytes()
    imported = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            imported += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            imported += [f"{node.module}.{alias.name}" for alias in node.names]
    assert not [name for name in imported if re.search(r"\bex\d_", name)]


# --- Criterion 7: what GitHub checks on reference-solution -----------------------


def workflow_steps():
    text = (ROOT / ".github/workflows/tests.yml").read_text(encoding="utf-8")
    return yaml.safe_load(text)["jobs"]["tests"]["steps"]


def only_on_reference_solution():
    steps = [step for step in workflow_steps() if "if" in step]
    assert [step["if"] for step in steps] == ["github.ref_name == 'reference-solution'"] * 2
    return [step["run"] for step in steps]


def test_ac7_github_runs_the_check_command_and_has_main_to_compare_with():
    assert only_on_reference_solution()[0].strip() == ".venv\\Scripts\\python -m exercises"
    checkout = workflow_steps()[0]
    assert checkout["uses"].startswith("actions/checkout@")
    assert checkout["with"]["fetch-depth"] == 0


def test_ac7_github_fails_if_another_file_differs_from_main(tmp_path):
    def git(*arguments):
        identity = ["-c", "user.name=test", "-c", "user.email=test@example.invalid"]
        settings = [*identity, "-c", "core.autocrlf=false", "-c", "commit.gpgsign=false"]
        subprocess.run(["git", *settings, *arguments], cwd=tmp_path, check=True)

    def commit(path, text):
        (tmp_path / path).parent.mkdir(exist_ok=True)
        (tmp_path / path).write_text(text)
        git("add", ".")
        git("commit", "--quiet", "-m", path)

    def run_step():
        # GitHub adds the first and the last line to every PowerShell step.
        script = "\n".join(
            [
                "$ErrorActionPreference = 'stop'",
                only_on_reference_solution()[1],
                "if (Test-Path -LiteralPath variable:\\LASTEXITCODE) { exit $LASTEXITCODE }",
            ]
        )
        (tmp_path.parent / "step.ps1").write_text(script)
        command = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File"]
        result = subprocess.run(
            [*command, tmp_path.parent / "step.ps1"], cwd=tmp_path, capture_output=True, text=True
        )
        return result.returncode, result.stdout.split()

    git("init", "--quiet")
    commit("README.md", "The same on both branches.")
    commit("exercises/ex1_pick_category.py", "untouched")
    git("update-ref", "refs/remotes/origin/main", "HEAD")

    commit("exercises/ex1_pick_category.py", "solved")
    assert run_step() == (0, [])

    commit("exercises/ex1_lesson.md", "Only here.")
    exit_code, words = run_step()
    assert exit_code == 1
    assert "exercises/ex1_lesson.md" in words
    assert "exercises/ex1_pick_category.py" not in words
