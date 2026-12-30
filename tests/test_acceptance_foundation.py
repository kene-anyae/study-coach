"""Acceptance tests for issue #1, "Build the foundation and read notes".

Written from docs/design.md, not from the code. Each test name holds the number of
the criterion it checks: test_ac1_..., test_ac2_... and so on.
"""

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml  # comes with LangChain

from coach.errors import CoachError, NotesError
from coach.notes import load_notes, split_into_parts
from coach.progress import answers_needed

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def load(tmp_path):
    """Save text or bytes as a notes file and load it, as the coach would."""

    def save_and_load(content, name="my file.md"):
        path = tmp_path / name
        path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))
        return load_notes(path)

    save_and_load.folder = tmp_path
    return save_and_load


def names(notes):
    return list(notes.sections)


def problem(load, content, name="my file.md"):
    """Load notes that must be refused, and return the message without the folder.

    The name of the temporary folder has numbers in it, which could look like a line number.
    """
    with pytest.raises(NotesError) as error:
        load(content, name)
    assert isinstance(error.value, CoachError)
    assert error.value.exit_code == 3
    return str(error.value).replace(str(load.folder), "")


def has_number(message, number):
    """True if the number is in the message by itself, not as part of a longer one."""
    return re.search(rf"(?<!\d){number}(?!\d)", message) is not None


# --- Criterion 1: "Reading the text" ---------------------------------------

STORY = "# Zellen – 細胞 🧬\n\n## Größe\nEine Zelle ist klein.\n\n## Форма\nКруглая.\n"


@pytest.mark.parametrize(
    "content",
    [
        STORY.encode("utf-8"),
        b"\xef\xbb\xbf" + STORY.encode("utf-8"),
        b"\xff\xfe" + STORY.encode("utf-16-le"),
        b"\xfe\xff" + STORY.encode("utf-16-be"),
    ],
    ids=["utf-8", "utf-8 with mark", "utf-16 little endian", "utf-16 big endian"],
)
def test_ac1_reads_utf8_and_utf16(load, content):
    notes = load(content)
    assert notes.topic == "Zellen – 細胞 🧬"
    assert names(notes) == ["Größe", "Форма"]
    assert notes.text_for("Größe").strip() == "Eine Zelle ist klein."


@pytest.mark.parametrize(
    "content",
    [
        "# T\n## Größe\ntext\n".encode("cp1252"),
        "# T\n## A\ntext\n".encode("utf-16-le"),
        "# T\n## A\ntext\n".encode("utf-32"),
        b"\xff\xfe" + "# T\n## A\ntext\n".encode("utf-16-le") + b"x",
        b"\xff\xfe" + "# T\n## A\ntext\n".encode("utf-16-le") + b"\x00\xd8",
        b"# T\n## A\ntext\x00more\n",
        b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n1 0 obj\n",
        b"PK\x03\x04\x14\x00\x06\x00\x08\x00\x00\x00!\x00",
        "# T\n## A\ntext".encode("utf-8") + b"\xed\xa0\x80",
    ],
    ids=["cp1252", "utf-16 without mark", "utf-32", "utf-16 with half a character",
         "utf-16 with half a pair", "zero character", "pdf", "docx", "surrogate in utf-8"],
)
def test_ac1_refuses_other_encodings_and_zero_characters(load, content):
    assert "UTF-8" in problem(load, content)


@pytest.mark.parametrize("end", ["\n", "\r\n", "\r"], ids=["LF", "CRLF", "CR"])
def test_ac1_every_line_end_works(load, end):
    notes = load(end.join(["# T", "", "## A", "one", "two", "## B", "three"]))
    assert notes.topic == "T"
    assert names(notes) == ["A", "B"]
    assert notes.text_for("A").strip() == "one\ntwo"


def test_ac1_mixed_line_ends_keep_the_right_line_numbers(load):
    # Lines: 1 "# T", 2 "## A", 3 "one", 4 "", 5 "## a", 6 "two"
    message = problem(load, "# T\r\n## A\rone\n\r\n## a\rtwo")
    assert has_number(message, 2) and has_number(message, 5)


def test_ac1_control_characters_are_removed_but_tabs_stay(load):
    notes = load("# T\x07opic\n## A\x1b\tB\x0b\nx\x08y\tz\x7f\x0c\x85\n")
    assert notes.topic == "Topic"
    assert names(notes) == ["A B"]
    assert notes.text_for("A B").strip() == "xy\tz"


def test_ac1_joiners_in_emoji_and_persian_are_not_control_characters(load):
    notes = load("# T\n## 👩‍🔬 می‌خواهم\nمی‌خواهم 👨‍👩‍👧\n")
    assert names(notes) == ["👩‍🔬 می‌خواهم"]
    assert "می‌خواهم 👨‍👩‍👧" in notes.text_for("👩‍🔬 می‌خواهم")


# --- Criterion 1: "Finding headings" ----------------------------------------


@pytest.mark.parametrize(
    "line, name",
    [
        ("## Cells", "Cells"),
        (" ## Cells", "Cells"),
        ("   ## Cells", "Cells"),
        ("##\tCells", "Cells"),
        ("##   Cells   ", "Cells"),
        ("## Cells ##", "Cells"),
        ("## Cells #", "Cells"),
        ("## Cells ########   ", "Cells"),
        ("## C#", "C#"),
        ("## C# ##", "C#"),
        ("## C##", "C##"),
        ("## # of cells", "# of cells"),
        ("## Cells\tand\ttissue", "Cells and tissue"),
        ("## 🧬 DNA 🔬", "🧬 DNA 🔬"),
        ("## 光合作用", "光合作用"),
        ("## التمثيل الضوئي", "التمثيل الضوئي"),
        ("## [[Cell|Cells]] and **DNA** #biology", "[[Cell|Cells]] and **DNA** #biology"),
    ],
)
def test_ac1_category_headings(load, line, name):
    assert names(load(f"# T\n{line}\ntext\n")) == [name]


@pytest.mark.parametrize(
    "line, topic",
    [("# Cells", "Cells"), ("   #\tCells", "Cells"), ("# Cells #", "Cells"), ("# C#", "C#")],
)
def test_ac1_topic_headings(load, line, topic):
    assert load(f"{line}\n## A\ntext\n").topic == topic


def test_ac1_first_topic_heading_counts_anywhere_in_the_file(load):
    notes = load("## A\none\n## B\ntwo\n\n# Late topic\nthree\n# Second\nfour\n")
    assert notes.topic == "Late topic"
    assert names(notes) == ["A", "B"]
    text = notes.text_for("B")
    assert "two" in text and "three" in text and "# Second" in text and "four" in text


@pytest.mark.parametrize(
    "file_name, topic",
    [("Biology.md", "Biology"), ("my.notes.v2.txt", "my.notes.v2"), ("Biology", "Biology"),
     ("Größe 🧬.md", "Größe 🧬")],
)
def test_ac1_file_name_is_the_topic_without_a_topic_heading(load, file_name, topic):
    assert load("## A\ntext\n#tag\n# \n# #\n", file_name).topic == topic


@pytest.mark.parametrize(
    "line",
    ["# Another", "### Deeper", "###### Deepest", "##NoSpace", "#tag", "##", "## ", "##\t",
     "## ##", "## #", "## ## ##  ", "    ## Four spaces", "\t## Tab", "\\## Escaped", "> ## Quoted",
     "- ## In a list", "Title\n-----"],
)
def test_ac1_ordinary_text_stays_in_its_section(load, line):
    notes = load(f"# T\n## A\nbefore\n{line}\nafter\n## B\ntext\n")
    assert notes.topic == "T"
    assert names(notes) == ["A", "B"]
    text = notes.text_for("A")
    assert text.index("before") < text.index(line.strip()) < text.index("after")


@pytest.mark.parametrize(
    "block",
    [
        "```\n## X\n# Y\n```",
        "```python\n# a comment\n## X\n```",
        "~~~\n## X\n~~~",
        "~~~\n```\n## X\n~~~",
        "```\n~~~\n## X\n```",
        "````\n```\n## X\n```\n## Y\n````",
        "```\n## X\n`````",
        "```\n``` still inside\n## X\n```",
        "```\n## X\n```   ",
        "   ```\n## X\n   ```",
        "~~~ `odd` name\n## X\n~~~",
    ],
)
def test_ac1_headings_in_a_code_block_are_text(load, block):
    notes = load(f"## A\nbefore\n{block}\nafter\n## B\ntext\n# T\n")
    assert notes.topic == "T"
    assert names(notes) == ["A", "B"]
    assert block.rstrip() in notes.text_for("A")


LIST_BLOCKS = [
    "- ```bash\n  # install\n  ## X\n  ```",
    "* ~~~\n  # install\n  ## X\n  ~~~",
    "1. ```bash\n   # install\n   ## X\n   ```",
]


@pytest.mark.parametrize("block", LIST_BLOCKS)
def test_ac1_headings_in_a_code_block_that_starts_after_a_bullet_are_text(load, block):
    notes = load(f"## A\n{block}\n", "file.md")
    assert notes.topic == "file"
    assert names(notes) == ["A"]


@pytest.mark.parametrize("block", ["- ```\n  code\n  ```", *LIST_BLOCKS])
def test_ac1_categories_after_a_code_block_in_a_list_are_found(load, block):
    notes = load(f"# T\n## A\n{block}\n## B\ntext\n## C\ntext\n")
    assert names(notes) == ["A", "B", "C"]


@pytest.mark.parametrize("block", ["```", "~~~~\n~~~", "```\n~~~"])
def test_ac1_a_code_block_that_never_ends_runs_to_the_end(load, block):
    notes = load(f"## A\n{block}\n# T\ntext\n", "file.md")
    assert notes.topic == "file"
    assert names(notes) == ["A"]
    assert "# T\ntext" in notes.text_for("A")

    # With a category in the block, the coach must not lose it without a message.
    message = problem(load, f"## A\n{block}\n## B\n# T\ntext\n", "file.md")
    assert "never ends" in message and has_number(message, 2)


@pytest.mark.parametrize(
    "start, has_intro",
    [
        ("", False),
        ("# T\n", False),
        ("\n  \n# T\n\t\n\n", False),
        ("hello\n", True),
        ("# T\nhello\n", True),
        ("---\ntags: [bio]\naliases:\n  - Cells\n---\n# T\n", True),
        ("# T\n### Deeper\n", True),
    ],
)
def test_ac1_text_before_the_first_category_is_only_reported(load, start, has_intro):
    notes = load(f"{start}## A\ntext\n")
    assert notes.has_intro is has_intro
    assert names(notes) == ["A"]
    assert notes.text_for("A").strip() == "text"


def test_ac1_text_for_ignores_case(load):
    notes = load("# T\n## Straße\ntext\n")
    assert notes.text_for("STRASSE") == notes.text_for("straße") == notes.sections["Straße"]


# --- Criterion 1: every problem and the words in its message ------------------


def test_ac1_error_missing_file(tmp_path):
    path = tmp_path / "not there.md"
    with pytest.raises(NotesError) as error:
        load_notes(path)
    assert str(path) in str(error.value)


def test_ac1_error_folder(tmp_path):
    with pytest.raises(NotesError) as error:
        load_notes(tmp_path)
    assert str(tmp_path) in str(error.value)


def test_ac1_error_path_that_cannot_be_opened(tmp_path):
    path = tmp_path / ("x" * 300 + ".md")
    with pytest.raises(NotesError) as error:
        load_notes(path)
    assert str(path) in str(error.value)


def test_ac1_size_limit(load):
    start = b"# T\n## A\n"
    exact = start + b"x" * (1_000_000 - len(start))
    assert len(load(exact).text_for("A").strip()) == 1_000_000 - len(start)
    assert "too large" in problem(load, exact + b"x")


@pytest.mark.parametrize("content", ["", " \n\n", "# T\n", "just text", "# T\n##A\n### B\ntext"])
def test_ac1_error_no_category(load, content):
    assert "##" in problem(load, content)


def test_ac1_category_limit(load):
    fifty = "# T\n" + "".join(f"## C{n}\ntext\n" for n in range(1, 51))
    assert len(load(fifty).sections) == 50
    assert has_number(problem(load, fifty + "## C51\ntext\n"), 50)


@pytest.mark.parametrize("letter", ["x", "ß", "細", "🧬"])
def test_ac1_name_limit(load, letter):
    name = letter * 100
    notes = load(f"# {name}  ##\n##   {name} #\ntext\n")
    assert notes.topic == name and names(notes) == [name]

    message = problem(load, f"\n\n\n\n\n\n# {name}{letter}\n## A\ntext\n")
    assert has_number(message, 100) and has_number(message, 7)
    message = problem(load, f"# T\n\n## A\ntext\n\n## {name}{letter}\ntext\n")
    assert has_number(message, 100) and has_number(message, 6)


def test_ac1_name_limit_for_the_file_name(load):
    assert load("## A\ntext\n", "x" * 100 + ".md").topic == "x" * 100
    message = problem(load, "## A\ntext\n", "x" * 101 + ".md")
    assert has_number(message, 100) and "x" * 101 + ".md" in message


@pytest.mark.parametrize(
    "first, second",
    [("Cells", "Cells"), ("Cells", "  CELLS  ##"), ("Straße", "STRASSE"), ("ΣΑΣ", "σας"),
     ("A\tB", "a b")],
)
def test_ac1_error_equal_categories(load, first, second):
    message = problem(load, f"# T\n\n## {first}\none\n## Other\ntext\n\n## {second}\ntwo\n")
    assert first.replace("\t", " ") in message or second.strip(" #") in message
    assert has_number(message, 3) and has_number(message, 8)


@pytest.mark.parametrize(
    "empty", ["", "\n", " \t \n\n", "\x07\x1b\n", "\xa0\n"],
    ids=["nothing", "blank line", "spaces", "control characters", "no-break space"],
)
def test_ac1_error_empty_section(load, empty):
    middle = problem(load, f"# T\n\n\n## Hollow\n{empty}## Next\ntext\n")
    assert "Hollow" in middle and has_number(middle, 4)
    last = problem(load, f"# T\n## First\ntext\n\n\n\n## Hollow\n{empty}")
    assert "Hollow" in last and has_number(last, 7)


# --- Criterion 2: "Long sections" -------------------------------------------


def without_space(text):
    return re.sub(r"\s", "", text)


TEXTS = [
    "one\ntwo\nthree\nfour\nfive\nsix",
    "0123456789\nab\n0123456789\ncd",
    "0123456789x\nab\n" + "y" * 25 + "\ncd\nef",
    "\n\n\none\n\n\n\n\n\n\n\n\n\n\n\n\ntwo\n\n",
    " " * 30 + "far away" + " " * 30 + "\nend",
    "  - item one\n    - deeper\n\tcode\n\n| a | b |\n|---|---|",
    "細胞は小さい。\n" * 5 + "👩‍🔬" * 9,
]


@pytest.mark.parametrize("limit", [1, 2, 9, 10, 11, 25, 4000])
@pytest.mark.parametrize("text", TEXTS)
def test_ac2_parts_are_short_and_complete(text, limit):
    parts = split_into_parts(text, limit)
    assert all(0 < len(part) <= limit for part in parts)
    assert all(part.strip() for part in parts)
    assert without_space("".join(parts)) == without_space(text)

    lines_in_parts = [line for part in parts for line in part.split("\n")]
    for line in text.split("\n"):
        if line.strip() and len(line) <= limit:
            assert line in lines_in_parts, f"{line!r} was cut"


def test_ac2_lines_are_added_while_they_fit():
    assert split_into_parts("aaaa\nbbbbb\ncc", 10) == ["aaaa\nbbbbb", "cc"]
    assert split_into_parts("aaaa\nbbbbbb\ncc", 10) == ["aaaa", "bbbbbb\ncc"]


def test_ac2_a_line_of_exactly_the_limit_stays_whole():
    line = "x" * 4000
    assert split_into_parts(line) == [line]
    assert split_into_parts(f"{line}\n{line}\nend") == [line, line, "end"]


def test_ac2_a_longer_line_is_cut_every_4000_characters():
    line = "".join(chr(0x4E00 + n) for n in range(9000))
    assert split_into_parts(line) == [line[:4000], line[4000:8000], line[8000:]]


def test_ac2_blank_parts_are_dropped():
    assert split_into_parts("") == []
    assert split_into_parts("\n \n\t\n") == []
    parts = split_into_parts("one" + "\n" * 13000 + "two")
    assert [part.strip() for part in parts] == ["one", "two"]


def test_ac2_a_whole_file_as_one_section(load):
    lines = [f"Fact {n}: " + "word " * (n % 40) + "end" for n in range(7000)]
    parts = split_into_parts(load("# T\n## A\n" + "\n".join(lines)).text_for("A"))
    assert max(map(len, parts)) <= 4000
    assert "\n".join(parts).split("\n") == lines


# --- Criterion 3: answers_needed ----------------------------------------------


def category(correct, answered):
    score = round(100 * correct / answered, 1) if answered else None
    return {"name": "A", "correct": correct, "answered": answered, "score": score}


@pytest.mark.parametrize(
    "correct, answered, needed", [(19, 20, 0), (3, 3, 7), (4, 6, 14), (0, 0, 10)]
)
def test_ac3_worked_example(correct, answered, needed):
    assert answers_needed(category(correct, answered)) == needed


def test_ac3_matches_counting_one_answer_at_a_time():
    def count(correct, answered):
        extra = 0
        while answered + extra < 10 or (correct + extra) * 100 < (answered + extra) * 90:
            extra += 1
        return extra

    wrong = [
        (correct, answered)
        for answered in range(61)
        for correct in range(answered + 1)
        if answers_needed(category(correct, answered)) != count(correct, answered)
    ]
    assert wrong == []


# --- Criterion 4: the sample ---------------------------------------------------

SAMPLE_CATEGORIES = ["Light reactions", "Calvin cycle", "Why it matters"]


def test_ac4_sample_topic_and_categories():
    notes = load_notes(ROOT / "notes" / "sample.md")
    assert notes.topic == "Photosynthesis"
    assert names(notes) == SAMPLE_CATEGORIES


@pytest.mark.parametrize("name", SAMPLE_CATEGORIES)
def test_ac4_sample_sections_have_60_to_150_words(name):
    text = load_notes(ROOT / "notes" / "sample.md").text_for(name)
    words = [word for word in text.split() if re.search(r"\w", word)]
    assert 60 <= len(words) <= 150


@pytest.mark.parametrize("name", SAMPLE_CATEGORIES)
def test_ac4_sample_sections_have_at_least_10_facts(name):
    # The sample has one fact on each line. That they really differ was checked by reading.
    text = load_notes(ROOT / "notes" / "sample.md").text_for(name)
    facts = {line for line in text.split("\n") if line.startswith("- ")}
    assert len(facts) >= 10


# --- Criterion 5: private files --------------------------------------------------


def is_ignored(name):
    """Ask Git, using only this project's rules and not the computer's own."""
    result = subprocess.run(
        ["git", "-c", "core.excludesFile=", "check-ignore", "--no-index", "-q", name], cwd=ROOT
    )
    assert result.returncode in (0, 1)
    return result.returncode == 0


@pytest.mark.parametrize("name", ["notes/my-notes.md", "sessions.sqlite", "mastery-api.log"])
def test_ac5_private_files_are_ignored(name):
    assert is_ignored(name)


def test_ac5_the_sample_is_not_ignored():
    assert not is_ignored("notes/sample.md")


# --- Criterion 6: tracing -----------------------------------------------------------


TRACING_NAMES = [
    "LANGSMITH_TRACING_V2", "LANGCHAIN_TRACING_V2", "LANGSMITH_TRACING", "LANGCHAIN_TRACING"
]

# The second answer proves that this check would notice tracing that is switched on.
TRACING_PROGRAM = """
import coach, os
from langsmith.utils import get_env_var, tracing_is_enabled
print(tracing_is_enabled())
os.environ["LANGSMITH_TRACING_V2"] = "true"
get_env_var.cache_clear()
print(tracing_is_enabled())
"""


def test_ac6_importing_coach_switches_tracing_off():
    result = subprocess.run(
        [sys.executable, "-c", TRACING_PROGRAM],
        cwd=ROOT,
        env=os.environ | dict.fromkeys(TRACING_NAMES, "true"),
        capture_output=True,
        text=True,
    )
    assert result.stdout.split() == ["False", "True"], result.stderr


# --- Criterion 7: GitHub --------------------------------------------------------------


def test_ac7_workflow_runs_the_suite_for_the_right_branches():
    text = (ROOT / ".github" / "workflows" / "tests.yml").read_text(encoding="utf-8")
    workflow = yaml.safe_load(text)
    events = workflow.get("on", workflow.get(True))  # YAML reads the word "on" as True
    assert events["pull_request"]["branches"] == ["main"]
    assert sorted(events["push"]["branches"]) == ["main", "reference-solution"]
    commands = [step.get("run", "") for job in workflow["jobs"].values() for step in job["steps"]]
    assert any("-m pytest" in command for command in commands)
