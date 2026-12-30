"""The check command: `python -m exercises 1` checks one exercise, without a number all of them."""

import argparse
import signal
import subprocess
import sys
import time

from exercises.status import EXERCISES, EXERCISES_FOLDER, is_untouched

PROJECT = EXERCISES_FOLDER.parent

NOT_STARTED = "not started"
NOT_FINISHED = "not finished"
PASSED = "passed"

LAST = 4  # the exercise that connects the others


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m exercises", description="Check your exercises."
    )
    parser.add_argument(
        "number",
        nargs="?",
        type=int,
        choices=EXERCISES,
        help="the exercise to check (without it: all of them)",
    )
    number = parser.parse_args(argv).number
    return check_all() if number is None else check_one(number)


def check_one(number: int) -> int:
    """Check one exercise, say what to do next, and return the exit code."""
    if number == LAST and not check_earlier_exercises():
        return 1
    result = find_result(number, show_tests=True)

    if result == NOT_STARTED:
        print(
            f"Exercise {number} is not started. Read {lesson_path(number)}, "
            f"then edit exercises\\{EXERCISES[number].file_name}."
        )
        return 1
    if result == NOT_FINISHED:
        print(f"Exercise {number} is not finished yet. Start with the first failure above.")
        return 1

    print(f"Exercise {number} passed.")
    if number + 1 in EXERCISES:
        print(f"Next, read {lesson_path(number + 1)}.")
    else:
        print("Now check all exercises: .venv\\Scripts\\python -m exercises")
    return 0


def check_earlier_exercises() -> bool:
    """Say whether exercises 1 to 3 pass, and name the first one that does not.

    Exercise 4 runs the functions of the others. A mistake there would look like one in exercise 4.
    """
    for number in range(1, LAST):
        if find_result(number, show_tests=False) != PASSED:
            print(
                f"Exercise {LAST} needs exercises 1 to {LAST - 1}. "
                f"Exercise {number} does not pass yet."
            )
            return False
    return True


def check_all() -> int:
    """Show one line for each exercise. Return 0 only if all of them passed."""
    results = []
    for number in EXERCISES:
        # Shown before the tests run, so the student sees which exercise takes long or hangs.
        print(f"Exercise {number}: ", end="", flush=True)
        result = find_result(number, show_tests=False)
        print(result)
        results.append(result)
    return 0 if all(result == PASSED for result in results) else 1


def find_result(number: int, show_tests: bool) -> str:
    """Run the tests of a started exercise and return NOT_STARTED, NOT_FINISHED or PASSED."""
    # pytest also ends with 0 if every test was skipped, so its exit code alone is not enough.
    if is_untouched(number):
        return NOT_STARTED
    return PASSED if run_tests(number, show_tests) == 0 else NOT_FINISHED


def run_tests(number: int, show_tests: bool) -> int:
    """Run pytest and return its exit code. If the student presses Ctrl+C, the program ends."""
    tests = None
    ctrl_c_pressed = False

    def stop_tests(signal_number, frame):
        nonlocal ctrl_c_pressed
        ctrl_c_pressed = True
        if tests is not None:
            tests.kill()

    # Ctrl+C normally raises KeyboardInterrupt at whatever line is running. Inside Popen, pytest
    # would then go on in the background, because we do not have "tests" yet and cannot stop it.
    # So Ctrl+C calls stop_tests instead. It must stop pytest itself, because with "> out.txt"
    # PowerShell ends this program right after Ctrl+C, before the loop below can look.
    usual_handler = signal.signal(signal.SIGINT, stop_tests)

    output = None if show_tests else subprocess.DEVNULL  # None: on the screen, as usual
    tests = subprocess.Popen(
        [sys.executable, "-m", "pytest", f"tests/test_ex{number}.py"],
        cwd=PROJECT,
        stdout=output,
        stderr=output,
        # Ctrl+C then reaches only this program. pytest would answer with a long traceback.
        creationflags=subprocess.CREATE_NEW_PROCESS_GROUP,
    )
    # Not tests.wait(), because on Windows Ctrl+C cannot interrupt it.
    while tests.poll() is None and not ctrl_c_pressed:
        time.sleep(0.1)

    if ctrl_c_pressed:
        tests.kill()  # again, because inside Popen stop_tests had no "tests" to stop
        # \n first, because the last line on the screen may be half finished.
        print(
            f"\nStopped while testing exercise {number}, "
            f"exercises\\{EXERCISES[number].file_name}.\n"
            "If it never seemed to finish, that file may contain a loop that never ends."
        )
        sys.exit(1)

    # Not before sys.exit(1) above: a second Ctrl+C while the program ends would show an error.
    signal.signal(signal.SIGINT, usual_handler)
    return tests.returncode


def lesson_path(number: int) -> str:
    return f"exercises\\ex{number}_lesson.md"


if __name__ == "__main__":
    sys.exit(main())
