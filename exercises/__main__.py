"""The check command: `python -m exercises 1` checks one exercise, without a number all of them."""

import argparse
import subprocess
import sys

from exercises.status import EXERCISES, EXERCISES_FOLDER, is_untouched

PROJECT = EXERCISES_FOLDER.parent

NOT_STARTED = "not started"
NOT_FINISHED = "not finished"
PASSED = "passed"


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


def check_all() -> int:
    """Show one line for each exercise. Return 0 only if all of them passed."""
    results = []
    for number in EXERCISES:
        result = find_result(number, show_tests=False)
        # flush, because the next exercise takes a few seconds.
        print(f"Exercise {number}: {result}", flush=True)
        results.append(result)
    return 0 if all(result == PASSED for result in results) else 1


def find_result(number: int, show_tests: bool) -> str:
    """Run the tests of a started exercise and return NOT_STARTED, NOT_FINISHED or PASSED."""
    # pytest also ends with 0 if every test was skipped, so its exit code alone is not enough.
    if is_untouched(number):
        return NOT_STARTED

    command = [sys.executable, "-m", "pytest", f"tests/test_ex{number}.py"]
    pytest_run = subprocess.run(command, cwd=PROJECT, capture_output=not show_tests)
    return PASSED if pytest_run.returncode == 0 else NOT_FINISHED


def lesson_path(number: int) -> str:
    return f"exercises\\ex{number}_lesson.md"


if __name__ == "__main__":
    sys.exit(main())
