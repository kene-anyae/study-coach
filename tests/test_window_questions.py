"""The prompts, the form of the replies and the checks, as in docs/window/design.md, "Prompts"."""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from window.questions import (
    CHECK_RULES,
    CHOICE_RULES,
    GRADE_RULES,
    TYPED_RULES,
    Check,
    ChoiceDraft,
    Draft,
    GradeReply,
    TypedDraft,
    agrees_with_key,
    choose_notes,
    gives_away,
    is_repeated,
    name_options,
    read_draft,
    read_grade,
    says_nothing_new,
    simplify_option,
)

DESIGN = Path(__file__).parent.parent / "docs" / "window" / "design.md"

WRONG_ANSWERS = [
    {"text": "three", "why_wrong": "These are the atoms of half of the new molecule."},
    {"text": "six", "why_wrong": "This is the number of molecules for one glucose."},
    {"text": "seven", "why_wrong": "No molecule in these notes has seven."},
]
TYPED = {"question": "How many carbon atoms does RuBP have?", "right_answer": "five"}
CHOICE = TYPED | {"wrong_answers": WRONG_ANSWERS}


def read_choice(**changes):
    return read_draft(ChoiceDraft.model_validate_json(json.dumps(CHOICE | changes)))


def read_typed(**changes):
    return read_draft(TypedDraft.model_validate_json(json.dumps(TYPED | changes)))


def wrong_answers(first):
    """Return the 3 wrong answers, with another text for the first one."""
    return [WRONG_ANSWERS[0] | {"text": first}, *WRONG_ANSWERS[1:]]


# The prompts


def read_prompt(title):
    """Return the text of a prompt as it stands in the design."""
    section = DESIGN.read_text(encoding="utf-8").split(f"### {title}\n")[1]
    return section.split("```\n")[1].rstrip("\n")


def test_the_prompts_are_those_of_the_design():
    assert CHOICE_RULES == read_prompt("Writing a choice")
    assert CHECK_RULES == read_prompt("Checking a choice")
    assert GRADE_RULES == read_prompt("Grading")


def test_the_prompt_for_a_typed_question_has_only_two_differences():
    choice, typed = CHOICE_RULES.split("\n"), TYPED_RULES.split("\n")
    assert typed[0] == choice[0].replace("multiple-choice", "short")
    start = choice.index('- "right_answer" is short.')
    end = choice.index("- Write in the language of the notes.")
    assert typed[1:] == [*choice[1:start], read_prompt("Writing a typed question"), *choice[end:]]


# The notes for the model


def test_short_notes_are_sent_completely_in_their_order():
    assert choose_notes(["one", "two", "three"], "two") == "- one\n- two\n- three"


def test_long_notes_are_cut_to_the_nearest_neighbors_on_both_sides():
    facts = [f"{number} ".ljust(498, "x") for number in range(20)]  # with "- " 500 characters

    def chosen(number):
        notes = choose_notes(facts, facts[number])
        assert len(notes) <= 4000
        return [int(line.split()[1]) for line in notes.split("\n")]

    assert chosen(10) == [7, 8, 9, 10, 11, 12, 13]
    assert chosen(0) == [0, 1, 2, 3, 4, 5, 6]
    assert chosen(18) == [13, 14, 15, 16, 17, 18, 19]


@pytest.mark.parametrize("last_length, lines", [(1997, 2), (1998, 1)])
def test_notes_have_at_most_4000_characters(last_length, lines):
    # Two lines with "- " in front and a line break between them: 2000 + 1 + 1999
    notes = choose_notes(["a" * 1998, "b" * last_length], "a" * 1998)
    assert len(notes) == (4000 if lines == 2 else 2000)


# A good reply


def test_a_good_choice():
    draft = read_choice()
    assert (draft.question, draft.answer) == ("How many carbon atoms does RuBP have?", "five")
    assert sorted(draft.options, key=lambda option: option["text"]) == [
        {"text": "five", "why": None},
        {"text": "seven", "why": "No molecule in these notes has seven."},
        {"text": "six", "why": "This is the number of molecules for one glucose."},
        {"text": "three", "why": "These are the atoms of half of the new molecule."},
    ]


def test_a_good_typed_question():
    question = "How many carbon atoms does RuBP have?"
    assert read_typed(right_answer="It has five.") == Draft(question, "It has five.", None)


def test_the_right_option_can_stand_in_every_place():
    places = {[option["why"] for option in read_choice().options].index(None) for _ in range(200)}
    assert places == {0, 1, 2, 3}


FULL_STOPS = [  # the right answer, the wrong ones, and all of them as the student sees them
    ("five.", ["three", "six", "seven"], ["five", "three", "six", "seven"]),
    ("five", ["three.", "six .", "seven"], ["five", "three", "six", "seven"]),
    ("five.", ["three.", "six.", "seven."], ["five.", "three.", "six.", "seven."]),
    ("five...", ["three", "six", "seven."], ["five...", "three", "six", "seven"]),
    (".", ["?", "!", "a comma."], [".", "?", "!", "a comma"]),
    ("at 3 p.m.", ["at 4 p.m.", "at noon.", "the U.S."], ["at 3 p.m.", "at 4 p.m.", "at noon", "the U.S."]),
    ("3.5.", ["4", "5", "6"], ["3.5", "4", "5", "6"]),
]


@pytest.mark.parametrize("right, wrong, expected", FULL_STOPS)
def test_a_full_stop_does_not_give_the_answer_away(right, wrong, expected):
    wrong_answers = [{"text": text, "why_wrong": "No."} for text in wrong]
    draft = read_choice(right_answer=right, wrong_answers=wrong_answers)
    assert sorted(option["text"] for option in draft.options) == sorted(expected)
    assert draft.answer == expected[0]
    assert {option["text"]: option["why"] for option in draft.options}[draft.answer] is None


def test_texts_are_cleaned():
    draft = read_choice(
        question="\u0007 How many? \n",
        right_answer=" five\u0000 ",
        wrong_answers=[{"text": f" {n}\t", "why_wrong": f" Not {n}. "} for n in (1, 2, 3)],
    )
    assert (draft.question, draft.answer) == ("How many?", "five")
    assert {(option["text"], option["why"]) for option in draft.options} == {
        ("five", None), ("1", "Not 1."), ("2", "Not 2."), ("3", "Not 3.")
    }


# The reply has exactly the fields


BAD_FORMS = {
    "empty": "",
    "not JSON": "How many carbon atoms does RuBP have?",
    "cut off": json.dumps(CHOICE)[:-1],
    "a list": json.dumps([CHOICE]),
    "extra field": json.dumps(CHOICE | {"level": "easy"}),
    "missing field": json.dumps({"question": "How many?", "wrong_answers": WRONG_ANSWERS}),
    "a number as the answer": json.dumps(CHOICE | {"right_answer": 5}),
    "null": json.dumps(CHOICE | {"question": None}),
    "wrong answers as texts": json.dumps(CHOICE | {"wrong_answers": ["three", "six", "seven"]}),
    "a wrong answer without its reason": json.dumps(
        CHOICE | {"wrong_answers": [*WRONG_ANSWERS[:2], {"text": "seven"}]}
    ),
}


@pytest.mark.parametrize("reply", BAD_FORMS.values(), ids=BAD_FORMS)
def test_a_reply_with_another_form_is_refused(reply):
    with pytest.raises(ValidationError):
        ChoiceDraft.model_validate_json(reply)


def test_a_typed_question_has_no_options():
    with pytest.raises(ValidationError):
        TypedDraft.model_validate_json(json.dumps(CHOICE))


# The other checks


@pytest.mark.parametrize("read", [read_choice, read_typed])
@pytest.mark.parametrize(
    "field, length", [("question", 500), ("right_answer", 300)], ids=["question", "answer"]
)
def test_the_length_of_the_question_and_the_answer(read, field, length):
    read(**{field: "a" * length})
    for text in ("", " \n\u0007", "a" * (length + 1)):
        with pytest.raises(ValueError, match="characters"):
            read(**{field: text})


@pytest.mark.parametrize("field", ["text", "why_wrong"])
def test_the_length_of_a_wrong_answer(field):
    def read_with(text):
        return read_choice(wrong_answers=[WRONG_ANSWERS[0] | {field: text}, *WRONG_ANSWERS[1:]])

    read_with("a" * 300)
    for text in ("", " ", "a" * 301):
        with pytest.raises(ValueError, match="characters"):
            read_with(text)


@pytest.mark.parametrize("read", [read_choice, read_typed])
def test_the_answer_must_not_stand_in_the_question(read):
    with pytest.raises(ValueError, match="stands in the question"):
        read(question="What has five carbon atoms?")


@pytest.mark.parametrize(
    "question, answer, expected",
    [
        ("What does ATP synthase make?", "ATP synthase", True),
        ("What does the enzyme (atp-synthase) make?", "ATP Synthase.", True),
        ("Is it \u201cATP\u201d?", "ATP", True),
        ("What does ATP\nsynthase make?", "ATP synthase", True),
        ("What does the synthase of ATP make?", "ATP synthase", False),
        ("Which question is about charges?", "ion", False),  # questION
        ("How many atoms are in RuBP?", "RuBP has five atoms", False),
        ("Welche Farbe hat die Stra\u00dfe?", "STRASSE", True),
        ("Which sign stands for a product?", "*", False),  # an answer without any word
    ],
)
def test_gives_away(question, answer, expected):
    assert gives_away(question, answer) is expected


ONE_PLATE = "One plate sinks under another plate."


@pytest.mark.parametrize(
    "question, answer",
    [
        ("What occurs when one tectonic plate sinks beneath another plate?", ONE_PLATE),
        ("What occurs when one tectonic plate sinks beneath another?", ONE_PLATE),
        (
            "What occurs when one tectonic plate sinks beneath another plate?",
            "At a subduction zone, one plate sinks under another plate.",
        ),
        ("What is it called when a plate is sinking below the other one?", ONE_PLATE),
        ("What do arteries do when they carry blood from the heart?", "An artery carries blood."),
        ("What happens when warm, wet air rises?", "Warm air is rising."),
        ("What makes the cells' walls and the plants' leaves stiff?", "Cells, walls and leaves."),
        (
            "Why does testing yourself help memory more than re-reading a text?",
            "Testing yourself helps memory more than reading a text again.",
        ),
    ],
)
def test_the_question_must_not_say_the_same_as_the_answer(question, answer):
    assert says_nothing_new(question, answer)
    with pytest.raises(ValueError, match="stands in the question"):
        read_typed(question=question, right_answer=answer)
    with pytest.raises(ValueError, match="stands in the question"):
        read_choice(question=question, right_answer=answer)


@pytest.mark.parametrize(
    "question, answer",
    [
        ("What is subduction?", ONE_PLATE),
        ("What happens to a plate in such a zone?", "It sinks under another plate."),
        (
            "Where does a plate sink under another one?",
            "At a subduction zone, one plate sinks under another plate.",
        ),
        ("What happens when water freezes in a rock?", "In a rock, water freezes and expands."),
        ("How does water change the melting point of a rock?", "It lowers the melting point."),
        ("How many atoms does RuBP have?", "RuBP has five atoms."),
        ("How many chambers does the left side have?", "One chamber."),  # here it is a number
        ("Does rubber conduct electricity?", "Rubber does not conduct electricity."),
        # All words are in the question, but they say something else there.
        ("What happens to the supply when the price rises?", "The supply rises."),
        ("How does the pitch change with a higher frequency?", "The pitch is higher."),
        ("What is the force F for the mass m and the acceleration a?", "F = m * a"),
        ("What does the synthase of ATP make?", "ATP synthase"),
        ("Who is it?", "the other"),  # an answer without any word that says something
        ("Which sign stands for a product?", "*"),
        # Short answers, and words that differ only in their endings
        ("What is the past tense of the verb 'walk'?", "walked"),
        ("What is the past tense of 'walk'?", "The past tense of 'walk' is 'walked'."),
        ("¿Cuál es el plural de 'flor'?", "El plural de 'flor' es 'flores'."),
        ("What is the past tense of 'I walk home'?", "I walked home."),
        ("What is the past tense of \u201cI walk home\u201d?", "I walked home."),
        ("What happens to the pressure of a gas when its temperature increases?", "It increases."),
        ("Which vitamin is good for the eyes?", "Vitamin A."),
    ],
)
def test_a_question_that_has_some_words_of_the_answer_is_good(question, answer):
    assert not says_nothing_new(question, answer)
    assert read_typed(question=question, right_answer=answer).question == question


@pytest.mark.parametrize(
    "question, expected",
    [
        ("What is RuBP?", True),
        ("what is rubp", True),
        (" What is \u201cRuBP\u201d ?", True),
        ("What is G3P?", True),  # not only the newest one
        ("What is RuBP made of?", False),
        ("What is m * a?", True),
        ("What is m / a?", False),
    ],
)
def test_repeated_questions(question, expected):
    asked = ["What is G3P?", "What is m * a?", "What is RuBP?"]
    assert is_repeated(question, asked) is expected
    assert not is_repeated(question, [])


@pytest.mark.parametrize("number", [0, 1, 2, 4])
def test_there_must_be_3_wrong_answers(number):
    answers = [{"text": f"wrong {n}", "why_wrong": "No."} for n in range(number)]
    with pytest.raises(ValueError, match=f"{number + 1} options"):
        read_choice(wrong_answers=answers)


@pytest.mark.parametrize("text", ["five", "Five", " five ", "five.", "fi ve", "SIX."])
def test_equal_options_are_refused(text):
    # The last one is equal to another wrong answer, the others to the right one.
    with pytest.raises(ValueError, match="same"):
        read_choice(wrong_answers=wrong_answers(text))


@pytest.mark.parametrize(
    "one, other",
    [("m * a", "m / a"), ("-5", "5"), ("x", "x'"), ("5 cm", "5 m"), (".5", "5"), ("a.b", "ab")],
)
def test_other_signs_make_options_different(one, other):
    assert simplify_option(one) != simplify_option(other)
    read_choice(right_answer=one, wrong_answers=wrong_answers(other))


# The second request


def test_the_options_get_letters_in_their_mixed_order():
    options = [{"text": text, "why": None} for text in ("six", "five", "three", "seven")]
    assert name_options(options) == {"A": "six", "B": "five", "C": "three", "D": "seven"}


@pytest.mark.parametrize(
    "right_letters, expected", [("B", True), ("", False), ("C", False), ("BC", False)]
)
def test_the_check_must_find_exactly_our_option(right_letters, expected):
    options = [{"text": "x", "why": why} for why in ("No.", None, "No.", "No.")]
    judged = {
        letter: {"reason": "The notes say so.", "is_right": letter in right_letters}
        for letter in "ABCD"
    }
    check = Check.model_validate_json(json.dumps(judged))
    assert agrees_with_key(check, options) is expected


def test_the_check_explains_before_it_decides():
    # The model writes the fields in the order of the schema.
    judged = Check.model_json_schema()["$defs"]["Judged"]
    assert list(judged["properties"]) == ["reason", "is_right"]


# A grade


GRADE = {
    "answer_says": "five",
    "missing_part": "none",
    "verdict": "right",
    "explanation": " Your notes say the same.\u0007 ",
    "correct": True,
}


@pytest.mark.parametrize(
    "verdict, correct",
    [("right", True), ("wrong", False), ("only a part", False), ("no answer", False)],
)
def test_only_the_verdict_right_is_correct(verdict, correct):
    # The explanation gives the reason for the verdict, so the verdict counts.
    for last_field in (True, False):
        grade = read_grade(json.dumps(GRADE | {"verdict": verdict, "correct": last_field}))
        assert grade.correct is correct
        assert grade.explanation == "Your notes say the same."


@pytest.mark.parametrize(
    "changes",
    [
        {"verdict": "maybe"},
        {"verdict": None},
        {"explanation": " "},
        {"explanation": "a" * 1001},
        {"correct": "yes"},
        {"more": "x"},
    ],
)
def test_a_grade_with_another_form_is_refused(changes):
    with pytest.raises(ValueError):
        read_grade(json.dumps(GRADE | changes))


def test_a_grade_without_a_verdict_is_refused():
    with pytest.raises(ValueError):
        read_grade(json.dumps({"explanation": "Your notes say the same.", "correct": True}))


def test_the_verdict_comes_before_its_explanation_and_something_short_after_it():
    """The model writes the fields in this order. An explanation at the end went on and on."""
    fields = list(GradeReply.model_json_schema()["properties"])
    assert fields == ["answer_says", "missing_part", "verdict", "explanation", "correct"]
