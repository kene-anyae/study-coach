"""What counts as a fact. The tables are in docs/window/design.md."""

import time
from pathlib import Path

import pytest

from coach.notes import parse_notes
from window.facts import find_facts, is_same_sentence, is_same_text, read_blocks

SAMPLE = Path(__file__).parent.parent / "notes" / "sample.md"

WORKED_EXAMPLE = """\
The war began in 1914. Most of Europe was at war within a week, e.g. Germany. Who expected that?

- `break` ends the loop at once.
- inertia

| Planet | Moons |
|---|---|
| Earth | 1 |
| Mars | 2 |
"""


def block(kind, text):
    return {"kind": kind, "text": text}


def test_the_worked_example_has_5_facts():
    assert find_facts(WORKED_EXAMPLE) == [
        "The war began in 1914.",
        "Most of Europe was at war within a week, e.g. Germany.",
        "`break` ends the loop at once.",
        "Planet: Earth; Moons: 1",
        "Planet: Mars; Moons: 2",
    ]
    assert read_blocks(WORKED_EXAMPLE) == [
        block("text", WORKED_EXAMPLE.split("\n")[0]),
        block("item", "`break` ends the loop at once."),
        block("item", "inertia"),
        block("table", "| Planet | Moons |\n|---|---|\n| Earth | 1 |\n| Mars | 2 |"),
    ]


def test_the_sample_notes_have_11_facts_in_each_part():
    notes = parse_notes(SAMPLE.read_text(encoding="utf-8"), file_topic="sample")
    assert [len(find_facts(text)) for text in notes.sections.values()] == [11, 11, 11]


# Items


def test_a_year_at_the_start_of_a_line_is_not_the_number_of_a_list():
    text = "The war began in the summer of\n1914. Most of Europe was at war within a week."
    assert find_facts(text) == [
        "The war began in the summer of 1914.",
        "Most of Europe was at war within a week.",
    ]
    timeline = "1914. The war begins in Europe.\n1918. The war ends in November."
    assert find_facts(timeline) == timeline.split("\n")
    assert find_facts("- 1914. The war begins.") == ["1914. The war begins."]


def test_a_quote_and_a_callout_lose_their_signs():
    text = """\
> [!note]- Cells
> - The nucleus holds the DNA.
> - Ribosomes build proteins.
>
> > Plants have cell walls. Animals do not have them.

A cell with a > b is fine.

> ```python
> x = 1
> ```
```
> this is the output
```
"""
    assert read_blocks(text) == [
        block("text", "Cells"),
        block("item", "The nucleus holds the DNA."),
        block("item", "Ribosomes build proteins."),
        block("text", "Plants have cell walls. Animals do not have them."),
        block("text", "A cell with a > b is fine."),
        block("code", "x = 1"),
        block("code", "> this is the output"),
    ]


@pytest.mark.parametrize(
    "marker", ["- ", "* ", "+ ", "1. ", "12) ", "- [ ] ", "* [x] ", "      - ", "\t\t1. ", "-\t"]
)
def test_an_item_is_one_fact_at_any_depth(marker):
    text = f"{marker}Cells are small. They have a nucleus."
    assert read_blocks(text) == [block("item", "Cells are small. They have a nucleus.")]
    assert find_facts(text) == ["Cells are small. They have a nucleus."]


def test_lines_directly_below_an_item_belong_to_it():
    text = (
        "- Cells are\n  very   small\nin most animals.\n"
        "  - A nucleus is inside.\n\n"
        "Other text here."
    )
    assert read_blocks(text) == [
        block("item", "Cells are very small in most animals."),
        block("item", "A nucleus is inside."),
        block("text", "Other text here."),
    ]


@pytest.mark.parametrize("empty", ["-", "- ", "*", "  +  "])
def test_an_item_without_text_is_nothing(empty):
    text = f"- Cells are small.\n{empty}\n- Atoms are smaller."
    assert find_facts(text) == ["Cells are small.", "Atoms are smaller."]
    assert len(read_blocks(text)) == 2


# Text


def test_each_sentence_of_a_text_is_a_fact():
    text = (
        "Cells are small. They have\na nucleus! 3 of them (or more) are here.\n\n"
        "Another text here."
    )
    assert len(read_blocks(text)) == 2
    assert find_facts(text) == [
        "Cells are small.",
        "They have a nucleus!",
        "3 of them (or more) are here.",
        "Another text here.",
    ]


@pytest.mark.parametrize(
    "sentence",
    [
        "Many animals, e.g. Dogs, have four legs.",
        "The book by J. Smith is famous.",
        "J. Smith wrote a famous book.",
        "J. R. Smith wrote a famous book.",
        "Pi is about 3.14 in most books.",
        "It costs 5 dollars. or less.",
    ],
)
def test_these_points_do_not_end_a_sentence(sentence):
    assert find_facts(sentence) == [sentence]


@pytest.mark.parametrize("start", ['"', "'", "(", "["])
def test_a_sentence_can_start_with_a_quote_or_a_bracket(start):
    assert find_facts(f"Cells are small. {start}Atoms are smaller.") == [
        "Cells are small.",
        f"{start}Atoms are smaller.",
    ]


# Tables


def test_a_table_without_outer_lines_and_with_an_escaped_one():
    text = "Sign | Meaning\n:--- | :---:\na \\| b | either one is true"
    assert find_facts(text) == ["Sign: a | b; Meaning: either one is true"]


def test_a_cell_or_a_name_can_be_missing():
    text = (
        "| | Moons | Color |\n|-|-|-|\n"
        "| Mars | 2 | red |\n| The Earth | | blue | extra |\n| | | |"
    )
    assert find_facts(text) == ["Mars; Moons: 2; Color: red", "The Earth; Color: blue"]


def test_a_table_can_stand_directly_between_other_text():
    text = "All the planets:\n| Planet | Moons |\n|---|---|\n| Mars | 2 |\nMars is very red."
    assert [found["kind"] for found in read_blocks(text)] == ["text", "table", "text"]
    assert find_facts(text) == ["Planet: Mars; Moons: 2", "Mars is very red."]


@pytest.mark.parametrize(
    "text", ["One | two are here\n---", "a | b is here\n|---|", "| one or two |", "|\n|"]
)
def test_lines_with_a_bar_are_not_always_a_table(text):
    assert "table" not in [found["kind"] for found in read_blocks(text)]


# Code, headings and lines


def test_code_has_no_facts():
    code = "for x in y:\n    print(x is not None)"
    text = f"The loop runs twice:\n```python\n{code}\n```\nIt ends then."
    assert read_blocks(text) == [
        block("text", "The loop runs twice:"),
        block("code", code),
        block("text", "It ends then."),
    ]
    assert find_facts(text) == ["It ends then."]


def test_code_can_stand_deep_in_a_list():
    text = (
        "- Loops in Python:\n"
        "    - A loop can end early:\n"
        "        ~~~~\n"
        "        # this is a comment\n"
        "          - so is this one here\n"
        "        ~~~\n"
        "        ~~~~\n"
        "    - It can also go on."
    )
    assert read_blocks(text) == [
        block("item", "Loops in Python:"),
        block("item", "A loop can end early:"),
        block("code", "# this is a comment\n  - so is this one here\n~~~"),
        block("item", "It can also go on."),
    ]


def test_code_without_an_end_goes_on_to_the_last_line():
    assert read_blocks("```\nx is not None\n\n- y is not None") == [
        block("code", "x is not None\n\n- y is not None")
    ]


def test_headings_have_no_facts():
    text = "### All about the cells\nCells are small.\n###### Deeper and deeper\n# A second title"
    assert read_blocks(text) == [
        block("heading", "All about the cells"),
        block("text", "Cells are small."),
        block("heading", "Deeper and deeper"),
        block("heading", "A second title"),
    ]
    assert find_facts(text) == ["Cells are small."]


@pytest.mark.parametrize("line", ["---", "***", "___", "- - -", "-----------", "", "  \t"])
def test_a_line_between_two_texts_is_nothing(line):
    text = f"Cells are small\n{line}\nAtoms are tiny"
    assert read_blocks(text) == [block("text", "Cells are small"), block("text", "Atoms are tiny")]


# What does not count


@pytest.mark.parametrize(
    "text",
    [
        "two words",
        "- What is a cell?",
        "- These are the cells:",
        "- **These are the cells:**",
        "- " + "a " * 250 + "b",
        "- " + "a" * 501,
        "```\nthis is code\n```",
        "",
    ],
)
def test_this_is_not_a_fact(text):
    assert find_facts(text) == []


def test_3_words_and_500_characters_are_still_a_fact():
    longest = "a b " + "c" * 496
    assert find_facts(f"- one two three\n- {longest}") == ["one two three", longest]


def test_two_equal_facts_count_once():
    text = "- Cells are small.\n- Atoms are smaller.\n\nCells are   small."
    assert find_facts(text) == ["Cells are small.", "Atoms are smaller."]


# Comparing an answer with a fact


@pytest.mark.parametrize(
    "answer, fact",
    [
        ("most volcanoes form at the edges", "Most volcanoes form at the edges."),
        ("Volcanoes, like Etna, can erupt", "Volcanoes - like Etna - can erupt!"),
        ("RuBP has five carbon atoms", "**RuBP** has `five`  carbon atoms."),
        ("RuBP has five carbon atoms", "__RuBP__ has _five_ carbon **atoms.**"),
        ("It is a light dependent reaction", 'It is a "light-dependent" reaction'),
        ("The war: 1914-1918", "The war (1914–1918)"),
        ("يحتوي الجزيء على خمس ذرات", "يحتوي الجزيء على خمس ذرات."),
    ],
)
def test_case_and_punctuation_make_no_other_text(answer, fact):
    assert is_same_text(answer, fact)
    assert is_same_text(fact, answer)


@pytest.mark.parametrize(
    "answer, fact",
    [
        ("five carbon atoms", "RuBP has five carbon atoms."),
        ("F = m / a", "F = m * a"),
        ("It freezes at 5 degrees", "It freezes at -5 degrees"),
        ("C is a language", "C# is a language"),
        ("About 50 of them", "About 50 % of them"),
        ("five has RuBP", "RuBP has five"),
        ("`x = y`", "`x != y`"),
        ("2 * 3 is 6", "2 ** 3 is 6"),
        ("2*3", "23"),
        ("snake_case", "snakecase"),
    ],
)
def test_other_words_and_signs_are_another_text(answer, fact):
    assert not is_same_text(answer, fact)
    assert not is_same_text(fact, answer)


@pytest.mark.parametrize(
    "answer, text, expected",
    [
        ("rubp has  five atoms", "RuBP has five atoms.", True),
        ("Five atoms are in it.", "five atoms are in it", True),
        ("RuBP has five atoms", "**RuBP** has `five` *atoms.*", True),
        ("**RuBP** has five atoms", "**RuBP** has five atoms.", True),
        ("It's a light reaction", "It\u2019s a light reaction", True),
        ("the plant makes 5 mw", "The plant makes 5 MW.", True),
        ("The plant makes 5 mW", "The plant makes 5 MW.", False),
        ("CO is a gas", "Co is a gas", False),
        ("F is 2m * a", "F is 2*m * a", False),
        ("init runs at first", "__init__ runs at first", False),
        ("RuBP has 5 atoms", "RuBP has five atoms.", False),
        ("C = F - 32 * 5/9", "C = (F - 32) * 5/9", False),
        ("five", "Five.", False),  # the model can judge that
        (":", ";", False),
        ("Cl", "Cl-", False),
        ("mw", "MW", False),
        (".", "", False),
    ],
)
def test_only_a_whole_sentence_is_right_without_the_model(answer, text, expected):
    assert is_same_sentence(answer, text) is expected


# Strange input


@pytest.mark.parametrize(
    "piece",
    [". ", "- ", "-  ", "- [x] ", "1", "#", "`", "|", "\\|", "| - ", "*_", "A.\t", "A. ", "1. "]
    + ["x. " + " " * 999, "|-\n", "```\n", "- a\n", "|a|b|\n|-|-|\n", "\n"],
)
def test_strange_notes_do_not_take_long(piece):
    start = time.perf_counter()
    find_facts(piece * (60_000 // len(piece)) + "x")
    # This takes up to a tenth of a second. An expression that tries everything takes hours.
    assert time.perf_counter() - start < 5
