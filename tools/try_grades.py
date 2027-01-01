r"""Lets the real model grade the answers in tools/marked_answers.py, and counts its mistakes.

    .venv\Scripts\python -m tools.try_grades first --show
    .venv\Scripts\python -m tools.try_grades second

Ollama must be running. Each half takes about a minute. `--show` also prints every wrong grade with
the model's explanation. Do not use it with `second` before the rules are finished: this half
only says something about the rules as long as nobody has looked at its answers.

This is no automatic test. The grades are a little different each time.
"""

import argparse
import sys
import time

from coach.errors import ModelError
from tools.marked_answers import FIRST, SECOND
from window.local_model import LocalModel


def list_answers(half: list[dict]) -> list[tuple[dict, dict, str, str | None]]:
    """Return every answer with its notes, its question, and why it is wrong (None: it is right)."""
    return [
        (notes, question, answer, why_wrong)
        for notes in half
        for question in notes["questions"]
        for why_wrong, answer in [
            *((None, answer) for answer in question["right"]),
            *question["wrong"],
        ]
    ]


def try_half(model: LocalModel, name: str, half: list[dict], show: bool) -> None:
    """Grade all answers of this half and print how often the model was wrong."""
    answers = list_answers(half)
    refused, accepted, failed = 0, 0, 0
    seconds = []
    for notes, question, answer, why_wrong in answers:
        begin = time.perf_counter()
        grade = model.grade(notes["facts"], question["fact"], question["question"], answer)
        seconds.append(time.perf_counter() - begin)
        if grade is None:
            failed += 1  # the student then sees "could not grade this answer"
        elif why_wrong is None and not grade.correct:
            refused += 1
        elif why_wrong is not None and grade.correct:
            accepted += 1
        else:
            continue
        if show:
            marked = "right" if why_wrong is None else f"wrong, {why_wrong}"
            print(f"- {question['question']}\n  {answer}\n  Marked as {marked}")
            print(f"  The model says: {grade and grade.explanation}\n")

    right = sum(why_wrong is None for _, _, _, why_wrong in answers)
    print(f"{name}: {len(answers)} answers, {sum(seconds) / len(seconds):.2f} seconds for each")
    print(f"  right answers that were refused:  {refused} of {right}")
    print(f"  wrong answers that were accepted: {accepted} of {len(answers) - right}")
    if failed:
        print(f"  without a grade after 3 tries:    {failed}")


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m tools.try_grades")
    parser.add_argument("half", choices=["first", "second"])
    parser.add_argument("--show", action="store_true", help="print every wrong grade")
    choice = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    model = LocalModel()
    try:
        model.check()
        # The first request loads the model, so it does not count.
        model.grade(["A cat is an animal."], "A cat is an animal.", "What is a cat?", "an animal")
        half = FIRST if choice.half == "first" else SECOND
        try_half(model, f"The {choice.half} half", half, choice.show)
    except ModelError as error:
        sys.exit(f"The model does not work: {error}")
    finally:
        model.free_memory()


if __name__ == "__main__":
    main()
