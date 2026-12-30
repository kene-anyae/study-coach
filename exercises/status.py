"""Which exercises there are, and whether the student has started one.

An exercise that is not started has its tests skipped, so the project stays green. As soon as
it contains any code of its own, the tests run, so a mistake is not hidden behind a skip.
The only exceptions are the import lines, and what follows the name of a function in its `def`
line: the brackets and the type after `->`. A wrong import or default value shows as soon as the
student deletes the first `raise` line. A wrong type may show only in exercise 4, when a graph is
built.
"""

import ast
from dataclasses import dataclass
from pathlib import Path

EXERCISES_FOLDER = Path(__file__).parent


class ExerciseNotDone(Exception):
    """Raised by a function that the student has not written yet."""

    def __init__(self, number: int) -> None:
        super().__init__(f"A function of exercise {number} is not written yet.")


@dataclass(frozen=True)
class Exercise:
    file_name: str
    functions: list[str]  # what the student writes, in the order of the file


# A new exercise needs a line here, its file, exN_lesson.md and tests/test_exN.py.
EXERCISES = {
    1: Exercise("ex1_pick_category.py", ["pick_category"]),
    2: Exercise("ex2_choose_next_step.py", ["choose_next_step"]),
    3: Exercise("ex3_pause.py", ["ask_student", "confirm_grade"]),
    4: Exercise("ex4_build_graph.py", ["build_graph"]),
}


def is_untouched(number: int, folder: Path = EXERCISES_FOLDER) -> bool:
    """Say whether the exercise is not started: its file has only imports and empty functions.

    The file is read, not run. Comments and docstrings do not count as a start. Neither does a
    change to the imports or to the brackets after a function's name, because it does nothing
    until a function is written.
    """
    exercise = EXERCISES[number]
    try:
        # Bytes, not text, because Python then finds out the encoding by itself.
        file = ast.parse((folder / exercise.file_name).read_bytes())
    except (OSError, SyntaxError):
        # A missing or half-written file is a change too. Its tests must run and fail.
        return False

    names = [
        empty_function_name(statement, number)
        for statement in without_docstring(file)
        if not isinstance(statement, (ast.Import, ast.ImportFrom))
    ]
    # Any other statement gives None here, so extra code is a start too.
    return names == exercise.functions


def empty_function_name(statement: ast.stmt, number: int) -> str | None:
    """Return the name of a function that only raises ExerciseNotDone(number), or None."""
    if not isinstance(statement, ast.FunctionDef) or statement.decorator_list:
        return None
    code = [ast.unparse(line) for line in without_docstring(statement)]
    return statement.name if code == [f"raise ExerciseNotDone({number})"] else None


def without_docstring(node: ast.Module | ast.FunctionDef) -> list[ast.stmt]:
    """Return the statements of a file or a function, without the text that describes it."""
    has_docstring = ast.get_docstring(node) is not None
    return node.body[1:] if has_docstring else node.body
