"""Tests of the check command, and of how an exercise counts as started.

None of them use the student's own files, because those change: every test writes its own.
"""

import os
import re
import shutil
import subprocess
import sys

import pytest

import test_ex4
from exercises.__main__ import main
from exercises.status import EXERCISES, EXERCISES_FOLDER, is_untouched

PROJECT = EXERCISES_FOLDER.parent

ONE_FUNCTION = '''"""Exercise 1."""

from exercises.status import ExerciseNotDone


def pick_category(state: dict) -> dict:
    """Choose a category."""
    raise ExerciseNotDone(1)  # delete this line when you start
'''

TWO_FUNCTIONS = '''"""Exercise 3."""

from exercises.status import ExerciseNotDone


def ask_student(state: dict) -> dict:
    """Ask."""
    raise ExerciseNotDone(3)


def confirm_grade(state: dict) -> dict:
    """Confirm."""
    raise ExerciseNotDone(3)
'''

RAISE_LINE = "    raise ExerciseNotDone(1)  # delete this line when you start\n"


# is_untouched


def is_untouched_with(folder, number, text, encoding="utf-8"):
    """Write the text as the file of this exercise and ask whether it is untouched."""
    (folder / EXERCISES[number].file_name).write_bytes(text.encode(encoding))
    return is_untouched(number, folder)


@pytest.mark.parametrize(
    "text",
    [
        ONE_FUNCTION,
        ONE_FUNCTION.replace(RAISE_LINE, "    # First I look at the list.\n" + RAISE_LINE),
        ONE_FUNCTION + "\n# TODO: ask about ties\n",
        ONE_FUNCTION.replace("Choose a category.", "My own words."),
        ONE_FUNCTION.replace("\n", "\r\n"),
        "\ufeff" + ONE_FUNCTION,
        ONE_FUNCTION.replace("\nfrom", "\nimport random\nfrom", 1),
        ONE_FUNCTION.replace("import ExerciseNotDone", "import ExerciseNotReady"),
        ONE_FUNCTION.replace("(state: dict)", "()"),
        ONE_FUNCTION.replace("-> dict", "-> str"),
    ],
    ids=[
        "as delivered",
        "comment in the function",
        "comment at the end",
        "other docstring",
        "Windows line ends",
        "byte order mark",
        "another import",
        "changed import",
        "changed brackets",
        "changed type of the result",
    ],
)
def test_untouched(tmp_path, text):
    assert is_untouched_with(tmp_path, 1, text)


@pytest.mark.parametrize(
    "text",
    [
        ONE_FUNCTION.replace(RAISE_LINE, ""),
        ONE_FUNCTION.replace(RAISE_LINE, "    pass\n"),
        ONE_FUNCTION.replace(RAISE_LINE, "    print(state)\n" + RAISE_LINE),
        ONE_FUNCTION.replace(RAISE_LINE, RAISE_LINE + "    return {}\n"),
        ONE_FUNCTION.replace("ExerciseNotDone(1)", "ValueError(1)"),
        ONE_FUNCTION + "\n\ndef my_helper(category):\n    return 0\n",
        ONE_FUNCTION + "\nLIMIT = 10\n",
        ONE_FUNCTION.replace("def pick_category", "@print\ndef pick_category"),
        ONE_FUNCTION.replace("pick_category", "pick_a_category"),
        ONE_FUNCTION.replace("def pick_category", "async def pick_category"),
        ONE_FUNCTION.replace("-> dict:", "-> dict"),
        "",
    ],
    ids=[
        "line deleted",
        "line replaced",
        "code before the line",
        "code after the line",
        "another error raised",
        "extra function",
        "extra variable",
        "decorator",
        "renamed",
        "async",
        "syntax error",
        "empty file",
    ],
)
def test_started(tmp_path, text):
    assert not is_untouched_with(tmp_path, 1, text)


def test_two_functions_are_untouched_only_together(tmp_path):
    first_done = TWO_FUNCTIONS.replace("raise ExerciseNotDone(3)", "return {}", 1)
    second_deleted = TWO_FUNCTIONS[: TWO_FUNCTIONS.index("def confirm_grade")]

    assert is_untouched_with(tmp_path, 3, TWO_FUNCTIONS)
    assert not is_untouched_with(tmp_path, 3, first_done)
    assert not is_untouched_with(tmp_path, 3, second_deleted)


def test_a_missing_or_unreadable_file_counts_as_started(tmp_path):
    # Otherwise a deleted file would only be skipped, and nobody would notice.
    assert not is_untouched(1, tmp_path)
    # PowerShell 5.1 writes UTF-16 with ">". Python cannot run such a file.
    assert not is_untouched_with(tmp_path, 1, ONE_FUNCTION, encoding="utf-16")


# The check command and pytest, in a small project of their own


COPIED_FILES = [
    "exercises/__init__.py",
    "exercises/__main__.py",
    "exercises/status.py",
    "tests/fakes.py",
    "pytest.ini",
]


def write_project(folder, *exercises):
    """Copy the check command into a new project. An exercise is right if it returns "right"."""
    (folder / "exercises").mkdir()
    (folder / "tests").mkdir()
    for path in COPIED_FILES:
        shutil.copy(PROJECT / path, folder / path)

    assert len(exercises) == len(EXERCISES)
    for number, text in enumerate(exercises, start=1):
        file_name = EXERCISES[number].file_name
        (folder / "exercises" / file_name).write_text(text, encoding="utf-8")

        module = file_name.removesuffix(".py")
        checks = "\n".join(
            f"    assert {module}.{function}({{}}) == 'right'"
            for function in EXERCISES[number].functions
        )
        (folder / "tests" / f"test_ex{number}.py").write_text(
            "from fakes import needs_exercises\n"
            f"pytestmark = needs_exercises({number})\n"
            f"def test_exercise():\n    from exercises import {module}\n{checks}\n",
            encoding="utf-8",
        )
    return folder


def run_python(project, *arguments, option="-m"):
    """Run python -m ... (or -c ...) in the project, and return its exit code and output."""
    # Other pytest plugins on this computer are not needed here, and loading them is slow.
    environment = os.environ | {"PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"}
    result = subprocess.run(
        [sys.executable, option, *arguments],
        cwd=project,
        env=environment,
        capture_output=True,
        text=True,
    )
    return result.returncode, result.stdout + result.stderr


def solved(number):
    """Return an exercise file that passes the small tests above."""
    return "".join(f"def {name}(state): return 'right'\n" for name in EXERCISES[number].functions)


NOT_STARTED_2 = ONE_FUNCTION.replace("pick_category", "choose_next_step").replace("(1)", "(2)")
NOT_STARTED_4 = ONE_FUNCTION.replace("pick_category", "build_graph").replace("(1)", "(4)")
WRONG_2 = "def choose_next_step(state): return 'wrong'\n"


@pytest.fixture(scope="module")
def mixed_project(tmp_path_factory):
    """Exercise 1 is right, 2 is wrong, and 3 and 4 are not started."""
    folder = tmp_path_factory.mktemp("mixed")
    return write_project(folder, solved(1), WRONG_2, TWO_FUNCTIONS, NOT_STARTED_4)


@pytest.fixture(scope="module")
def solved_project(tmp_path_factory):
    return write_project(tmp_path_factory.mktemp("solved"), *map(solved, EXERCISES))


def test_check_an_exercise_that_is_not_started(mixed_project):
    # pytest alone would end with 0 here, because it skips all the tests.
    assert run_python(mixed_project, "pytest", "tests/test_ex3.py")[0] == 0

    assert run_python(mixed_project, "exercises", "3") == (
        1,
        "Exercise 3 is not started. Read exercises\\ex3_lesson.md, "
        "then edit exercises\\ex3_pause.py.\n",
    )


def test_check_an_exercise_with_failing_tests(mixed_project):
    exit_code, output = run_python(mixed_project, "exercises", "2")

    assert exit_code == 1
    assert "assert 'wrong' == 'right'" in output  # pytest's own output is shown
    assert output.endswith(
        "\nExercise 2 is not finished yet. Start with the first failure above.\n"
    )


def test_check_an_exercise_that_passes(mixed_project):
    exit_code, output = run_python(mixed_project, "exercises", "1")

    assert exit_code == 0
    assert output.endswith("\nExercise 1 passed.\nNext, read exercises\\ex2_lesson.md.\n")


def test_check_the_last_exercise_has_no_next_lesson(solved_project):
    exit_code, output = run_python(solved_project, "exercises", "4")

    assert exit_code == 0
    assert output.endswith(
        "\nExercise 4 passed.\n"
        "Now check all exercises: .venv\\Scripts\\python -m exercises\n"
    )


def test_exercise_4_needs_the_others(mixed_project, tmp_path):
    # Its tests run the functions of the others, so a mistake there would look like one here.
    assert run_python(mixed_project, "exercises", "4") == (
        1,
        "Exercise 4 needs exercises 1 to 3. Exercise 2 does not pass yet.\n",
    )
    # The same if exercise 4 is right, and one of the others is not started.
    project = write_project(tmp_path, solved(1), solved(2), TWO_FUNCTIONS, solved(4))
    assert run_python(project, "exercises", "4") == (
        1,
        "Exercise 4 needs exercises 1 to 3. Exercise 3 does not pass yet.\n",
    )


def test_check_all(mixed_project, solved_project):
    assert run_python(mixed_project, "exercises") == (
        1,
        "Exercise 1: passed\nExercise 2: not finished\n"
        "Exercise 3: not started\nExercise 4: not started\n",
    )
    assert run_python(solved_project, "exercises") == (
        0,
        "Exercise 1: passed\nExercise 2: passed\nExercise 3: passed\nExercise 4: passed\n",
    )


# The hardest case: "except" without a name also catches Ctrl+C, so the loop goes on.
# It stops by itself after 20 seconds, so a failed test leaves no program behind.
LOOP_2 = '''
import time
from pathlib import Path

def choose_next_step(state):
    Path("loop_started").touch()
    end = time.monotonic() + 20
    while time.monotonic() < end:
        try:
            time.sleep(0.01)
        except:
            pass
    Path("loop_ended").touch()
'''

STOPPED_IN_2 = (
    "\nStopped while testing exercise 2, exercises\\ex2_choose_next_step.py.\n"
    "If it never seemed to finish, that file may contain a loop that never ends.\n"
)

# Ctrl+C goes to every program in a console window, so the test runs this in a window of its own.
PRESS_CTRL_C = '''
import ctypes, os, signal, subprocess, sys, time
from pathlib import Path

# Programs can start with Ctrl+C switched off. Switch it on for the check command.
ctypes.windll.kernel32.SetConsoleCtrlHandler(None, False)
signal.signal(signal.SIGINT, signal.SIG_IGN)  # this script itself must go on

check = subprocess.Popen([sys.executable, "-m", "exercises", *sys.argv[1:]])
while not Path("loop_started").exists() and check.poll() is None:
    time.sleep(0.05)
print("[Ctrl+C]", flush=True)
os.kill(0, signal.CTRL_C_EVENT)  # 0 means every program in this window
sys.exit(check.wait())
'''


@pytest.mark.parametrize(
    "arguments, shown_before",
    [
        (["2"], "test_ex2.py [Ctrl+C]\n"),
        ([], "Exercise 1: passed\nExercise 2: [Ctrl+C]\n"),
        (["4"], "[Ctrl+C]\n"),
    ],
    ids=["check one", "check all", "check the others before exercise 4"],
)
def test_ctrl_c_names_the_exercise_that_was_running(tmp_path, arguments, shown_before):
    project = write_project(tmp_path, solved(1), LOOP_2, TWO_FUNCTIONS, NOT_STARTED_4)
    result = subprocess.run(
        [sys.executable, "-c", PRESS_CTRL_C, *arguments],
        cwd=project,
        env=os.environ | {"PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1"},  # faster
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        timeout=60,
        creationflags=subprocess.CREATE_NO_WINDOW,  # a console window of its own, but hidden
    )

    assert result.returncode == 1
    assert not (project / "loop_ended").exists()  # Ctrl+C stopped it, not the 20 seconds
    assert shown_before in result.stdout  # what the student sees while the loop is running
    assert result.stdout.endswith(STOPPED_IN_2)
    assert "Traceback" not in result.stdout


# Ctrl+C can also arrive while Popen is still starting pytest. Here it always does.
CTRL_C_DURING_START = '''
import signal, subprocess, sys
from exercises.__main__ import main

class CtrlCDuringStart(subprocess.Popen):
    def __init__(self, *arguments, **options):
        super().__init__(*arguments, **options)
        # pytest is running now, but the check command does not have its process object yet.
        signal.raise_signal(signal.SIGINT)

subprocess.Popen = CtrlCDuringStart
sys.exit(main(["2"]))
'''


def test_ctrl_c_while_pytest_is_starting(tmp_path):
    project = write_project(tmp_path, solved(1), LOOP_2, TWO_FUNCTIONS, NOT_STARTED_4)

    # This returns only when pytest has ended too, because both write to the same output.
    exit_code, output = run_python(project, CTRL_C_DURING_START, option="-c")

    assert not (project / "loop_ended").exists()  # pytest did not go on in the background
    assert exit_code == 1
    assert output.endswith(STOPPED_IN_2)
    assert "Traceback" not in output


# With "> out.txt" or "| Tee-Object out.txt", PowerShell ends the check command right after
# Ctrl+C, so nothing after the signal handler runs. Here the check command ends itself there.
CTRL_C_AND_ENDED_AT_ONCE = '''
import os, signal, time
from pathlib import Path
from exercises.__main__ import main

usual_sleep = time.sleep

def press_ctrl_c(seconds):
    while not Path("loop_started").exists():
        usual_sleep(0.05)
    signal.raise_signal(signal.SIGINT)
    os._exit(1)

time.sleep = press_ctrl_c  # the check command sleeps while the tests run
main(["2"])
'''


def test_ctrl_c_stops_pytest_even_if_the_check_command_is_ended_at_once(tmp_path):
    project = write_project(tmp_path, solved(1), LOOP_2, TWO_FUNCTIONS, NOT_STARTED_4)

    # This returns only when pytest has ended too, because both write to the same output.
    exit_code, output = run_python(project, CTRL_C_AND_ENDED_AT_ONCE, option="-c")

    assert exit_code == 1, output
    assert (project / "loop_started").exists()
    assert not (project / "loop_ended").exists()  # pytest did not go on in the background


def test_ctrl_c_works_as_usual_after_the_check(mixed_project):
    code = """
import signal
from exercises.__main__ import main

usual = signal.getsignal(signal.SIGINT)
main(["1"])
assert signal.getsignal(signal.SIGINT) is usual
"""
    exit_code, output = run_python(mixed_project, code, option="-c")
    assert exit_code == 0, output


@pytest.mark.parametrize("argument", ["0", "9", "-1", "1.5", "one", ""])
def test_another_number_or_word_shows_the_usage(argument, capsys):
    with pytest.raises(SystemExit) as caught:
        main([argument])
    assert caught.value.code == 2
    assert "usage: python -m exercises" in capsys.readouterr().err


@pytest.mark.parametrize(
    "exercise_1, expected_error",
    [
        (ONE_FUNCTION + "\nLIMIT = 10\n", "ExerciseNotDone"),
        ("def pick_category(state)\n    return 'right'\n", "SyntaxError"),
        (solved(1).replace("pick_category", "pick_a_category"), "pick_category"),
    ],
    ids=["code added", "syntax error", "renamed"],
)
def test_pytest_fails_once_an_exercise_is_started(tmp_path, exercise_1, expected_error):
    project = write_project(tmp_path, exercise_1, NOT_STARTED_2, solved(3), solved(4))

    exit_code, output = run_python(project, "pytest")
    assert exit_code == 1
    assert expected_error in output
    # The mistake breaks only its own tests. Exercise 2 is skipped with its reason, 3 and 4 pass.
    assert "1 failed, 2 passed, 1 skipped" in output
    assert "Exercise 2 is not started, see exercises\\ex2_lesson.md." in output

    assert run_python(project, "exercises", "1")[0] == 1


# The files of each exercise


@pytest.mark.parametrize("number", EXERCISES)
def test_every_lesson_has_the_same_headings_and_three_closed_hints(number):
    lesson = (EXERCISES_FOLDER / f"ex{number}_lesson.md").read_text(encoding="utf-8")

    headings = re.findall(r"^## (.+)$", lesson, flags=re.MULTILINE)
    assert headings == ["What you will learn", "The idea", "Your task", "Check it", "Hints"]
    # "<details open>" would show the hint at once.
    assert lesson.count("<details>") == lesson.count("</details>") == 3


@pytest.mark.parametrize("number", [1, 2, 3])
def test_the_first_three_exercises_do_not_import_each_other(number):
    code = (EXERCISES_FOLDER / EXERCISES[number].file_name).read_text(encoding="utf-8")
    assert not re.search(r"^\s*(from|import)\b.*\bex\d_", code, flags=re.MULTILINE)


@pytest.mark.parametrize(
    "arrows, was_added",
    [({"a -> END"}, True), ({"a -> b", "a -> END"}, False)],
    ids=["no way on", "next to a right arrow"],
)
def test_exercise_4_explains_an_arrow_only_if_langgraph_added_it(arrows, was_added):
    with pytest.raises(pytest.fail.Exception) as caught:
        test_ex4.compare("arrows", {"a -> b"}, arrows)
    assert "Extra arrows:\n  a -> END\n" in str(caught.value)
    assert ("LangGraph adds" in str(caught.value)) is was_added


def code_blocks(number, language=""):
    """Return the blocks of a lesson. Those without a language show what a program prints."""
    lesson = (EXERCISES_FOLDER / f"ex{number}_lesson.md").read_text(encoding="utf-8")
    blocks = re.findall(r"^```(\w*)\n(.*?)^```$", lesson, flags=re.MULTILINE | re.DOTALL)
    return [text for name, text in blocks if name == language]


def test_lesson_4_shows_what_its_examples_really_print(tmp_path):
    plant = code_blocks(4, "python")[0]
    cinema = code_blocks(3, "python")[0]
    plant_output, unknown_node, no_start, cinema_output, no_checkpointer = code_blocks(4)[:5]

    def run(code):
        return run_python(tmp_path, code, option="-c")

    assert run(plant) == (0, plant_output)
    # A spelling mistake in the name of a node
    exit_code, output = run(plant.replace('("water", "measure")', '("water", "mesure")'))
    assert exit_code == 1
    assert output.endswith(unknown_node)
    # The arrow from START is forgotten
    exit_code, output = run(plant.replace('builder.add_edge(START, "measure")\n', ""))
    assert exit_code == 1
    assert output.endswith(no_start)
    # The example of lesson 3 without a checkpointer
    exit_code, output = run(cinema.replace("checkpointer=InMemorySaver()", ""))
    assert exit_code == 1
    assert output.startswith(cinema_output)
    assert output.endswith(no_checkpointer)
