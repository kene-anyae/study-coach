"""What the student sees and what they can type."""

import pytest

from coach.screen import Screen
from fakes import FakeStudent

ANSWER_PROMPT = "Your answer (/quit to stop): "
GRADE_PROMPT = "s = save, f = flip the grade and save, /quit = stop: "


def ask_answer(*lines):
    """Type the lines at the answer prompt. Return the result and the screen."""
    student = FakeStudent(*lines)
    answer = Screen(student.read, student.write).ask_answer("Cells", "What is a nucleus?")
    assert student.lines == []  # nothing is left, so the prompt came exactly that often
    return answer, student.screen


def ask_grade(*lines, correct=False):
    """Type the lines at the grade prompt. Return the result and the screen."""
    student = FakeStudent(*lines)
    reply = Screen(student.read, student.write).ask_grade(correct, "Your notes say more.")
    assert student.lines == []
    return reply, student.screen


# The answer prompt


def test_the_question_and_the_answer():
    assert ask_answer("the control center") == (
        "the control center",
        ["", "[Cells] What is a nucleus?", ANSWER_PROMPT + "the control center"],
    )


@pytest.mark.parametrize(
    "line, answer",
    [
        ("  the control center \t", "the control center"),
        ("x", "x"),
        ("x" * 2000, "x" * 2000),
        (" " * 50 + "x" * 2000 + " " * 50, "x" * 2000),
        ("quit", "quit"),
        ("q", "q"),
        ("/quit now", "/quit now"),
        ("s", "s"),
        ("I don't know", "I don't know"),
        ("日本語 \U0001f600", "日本語 \U0001f600"),
        # Characters that could not be saved or sent are removed before anything is checked.
        ("a\x00b\x1b[31mc\x07", "ab[31mc"),
        ("a\ud83db", "ab"),
        ("\ud83d" * 10 + "x" * 2000, "x" * 2000),
    ],
)
def test_answers_that_are_accepted(line, answer):
    assert ask_answer(line)[0] == answer


@pytest.mark.parametrize("line", ["", " ", " \t ", "\x00", "\ud83d", "\x1a "])
def test_an_empty_answer_is_asked_again(line):
    answer, screen = ask_answer(line, line, "x")
    help_text = "Please type an answer. If you do not know, type: I don't know"
    assert answer == "x"
    assert screen[2:] == [
        ANSWER_PROMPT + line,
        help_text,
        ANSWER_PROMPT + line,
        help_text,
        ANSWER_PROMPT + "x",
    ]


def test_a_long_answer_is_asked_again():
    answer, screen = ask_answer("x" * 2001, "x")
    assert answer == "x"
    assert screen[3] == "That is too long. Use at most 2,000 characters."


# The grade prompt


@pytest.mark.parametrize("correct, word", [(True, "CORRECT"), (False, "NOT CORRECT")])
def test_the_grade(correct, word):
    assert ask_grade("s", correct=correct) == (
        "keep",
        ["", f"The coach says: {word}", "Your notes say more.", GRADE_PROMPT + "s"],
    )


@pytest.mark.parametrize("correct", [True, False])
@pytest.mark.parametrize(
    "line, reply",
    [
        ("s", "keep"),
        ("save", "keep"),
        (" S ", "keep"),
        ("SAVE", "keep"),
        ("f", "flip"),
        ("flip", "flip"),
        ("\tFlip", "flip"),
    ],
)
def test_save_and_flip(line, reply, correct):
    assert ask_grade(line, correct=correct)[0] == reply


@pytest.mark.parametrize("line", ["", "  ", "y", "yes", "sf", "s f", "quit", "/save", "x" * 3000])
def test_anything_else_never_saves_a_grade(line):
    reply, screen = ask_grade(line, line, "f")
    assert reply == "flip"
    assert screen[4] == screen[6] == "Type s, f or /quit."


# Stopping


@pytest.mark.parametrize("ask", [ask_answer, ask_grade])
@pytest.mark.parametrize(
    "stop", ["/quit", " /QUIT ", "/Quit\x00", KeyboardInterrupt(), EOFError()], ids=repr
)
def test_stopping_works_at_both_prompts(ask, stop):
    assert ask(stop)[0] is None
    assert ask("", stop)[0] is None


def test_the_text_after_ctrl_c_starts_on_a_new_line():
    assert ask_answer(KeyboardInterrupt())[1][-1] == ""


# The table


def progress(*categories):
    """Return progress with these (name, correct, answered, score)."""
    fields = ["name", "correct", "answered", "score"]
    return {
        "topic": "Photosynthesis",
        "mastered": False,
        "overall": {"correct": 0, "answered": 0, "score": None},
        "categories": [dict(zip(fields, category)) for category in categories],
    }


def table(*categories):
    student = FakeStudent()
    Screen(student.read, student.write).show_progress(progress(*categories))
    return student.screen


def test_the_table_of_a_new_topic():
    # Copied from docs/design.md.
    assert table(
        ("Light reactions", 0, 0, None),
        ("Calvin cycle", 0, 0, None),
        ("Why it matters", 0, 0, None),
    ) == [
        "",
        "  Category          Correct  Answered  Score",
        "  Light reactions         0         0      -",
        "  Calvin cycle            0         0      -",
        "  Why it matters          0         0      -",
    ]


def test_the_table_with_scores():
    assert table(
        ("A", 10, 10, 100.0), ("B", 8, 9, 88.8), ("C", 0, 1, 0.0), ("D", 900, 1000, 90)
    ) == [
        "",
        "  Category   Correct  Answered  Score",
        "  A               10        10 100.0%",
        "  B                8         9  88.8%",
        "  C                0         1   0.0%",
        "  D              900      1000  90.0%",
    ]


def test_long_names_are_cut_in_the_table():
    lines = table(("x" * 40, 0, 0, None), ("y" * 41, 0, 0, None), ("z" * 100, 0, 0, None))
    assert [line.split()[0] for line in lines[2:]] == ["x" * 40, "y" * 37 + "...", "z" * 37 + "..."]
    assert len({len(line) for line in lines[1:]}) == 1


def test_long_names_are_not_cut_in_a_question():
    student = FakeStudent("x")
    Screen(student.read, student.write).ask_answer("y" * 100, "Why?")
    assert student.screen[1] == f"[{'y' * 100}] Why?"
