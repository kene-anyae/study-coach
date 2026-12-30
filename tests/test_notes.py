import codecs
from pathlib import Path

import pytest

from coach.errors import NotesError
from coach.notes import Notes, clean_text, load_notes, parse_notes, split_into_parts

SAMPLE = Path(__file__).parent.parent / "notes" / "sample.md"
SMALL_NOTES = "# Biology\n## Cells\nCells are small.\n"


@pytest.fixture
def save(tmp_path):
    """Return a function that writes bytes to a notes file and returns its path."""

    def write(data, name="notes.md"):
        path = tmp_path / name
        path.write_bytes(data)
        return path

    return write


def parse(text):
    return parse_notes(text, file_topic="my file")


def error_from(function, *arguments):
    """Call the function, check that it raises NotesError, and return the message."""
    with pytest.raises(NotesError) as caught:
        function(*arguments)
    return str(caught.value)


# Reading the file


@pytest.mark.parametrize(
    "data",
    [
        "# Zoë\n## Zellen\nGrün 🌱\n".encode(),
        "# Zoë\n## Zellen\nGrün 🌱\n".encode("utf-8-sig"),
        "# Zoë\n## Zellen\nGrün 🌱\n".encode("utf-16"),
        codecs.BOM_UTF16_LE + "# Zoë\n## Zellen\nGrün 🌱\n".encode("utf-16-le"),
        codecs.BOM_UTF16_BE + "# Zoë\n## Zellen\nGrün 🌱\n".encode("utf-16-be"),
    ],
    ids=["utf-8", "utf-8 with mark", "utf-16", "utf-16 little endian", "utf-16 big endian"],
)
def test_reads_utf_8_and_utf_16(save, data):
    assert load_notes(save(data)) == Notes("Zoë", {"Zellen": "Grün 🌱"}, has_intro=False)


@pytest.mark.parametrize(
    "data",
    [
        "## Zellen\nGrün".encode("cp1252"),
        "## Cells\nSmall".encode("utf-16-le"),
        "## Cells\nSmall".encode("utf-32"),
        codecs.BOM_UTF16_LE + b"#",
        b"## Cells\nSmall\0",
        b"%PDF-1.7\n%\xe2\xe3\xcf\xd3\n",
        b"PK\x03\x04\x14\x00\x06\x00",
    ],
    ids=["cp1252", "utf-16 without mark", "utf-32", "half a character", "zero", "pdf", "word"],
)
def test_refuses_anything_else(save, data):
    path = save(data)
    message = error_from(load_notes, path)
    assert "UTF-8" in message
    assert str(path) in message


def test_accepts_any_extension(save):
    assert load_notes(save(SMALL_NOTES.encode(), "notes.txt")).topic == "Biology"
    assert load_notes(save(SMALL_NOTES.encode(), "notes")).topic == "Biology"


def test_missing_file(tmp_path):
    path = tmp_path / "missing.md"
    assert str(path) in error_from(load_notes, path)


def test_folder(tmp_path):
    message = error_from(load_notes, tmp_path)
    assert str(tmp_path) in message
    assert "folder" in message


def test_file_that_cannot_be_opened(save, monkeypatch):
    path = save(SMALL_NOTES.encode())

    def refuse(*arguments):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(Path, "open", refuse)
    message = error_from(load_notes, path)
    assert str(path) in message
    assert "Permission denied" in message


def test_file_size_limit(save):
    start = SMALL_NOTES.encode()
    largest = start + b"x" * (1_000_000 - len(start))
    assert load_notes(save(largest)).topic == "Biology"
    assert "too large" in error_from(load_notes, save(largest + b"x"))


def test_every_line_end_counts_as_one_line():
    notes = parse("# Biology\r\n## Cells\rSmall\nand\r\n\r\nmany")
    assert notes == Notes("Biology", {"Cells": "Small\nand\n\nmany"}, has_intro=False)


def test_control_characters_are_removed_except_tabs():
    notes = parse("# Bio\x07logy\n## Ce\tlls\x1b\nSmall\x0c\x85\tcells\x7f")
    assert notes == Notes("Biology", {"Ce lls": "Small\tcells"}, has_intro=False)


def test_clean_text():
    assert clean_text("a\0b\rc\x1b\x85\ud800d\te\nf Grün 🌱") == "abcd\te\nf Grün 🌱"


# Finding headings


@pytest.mark.parametrize(
    "line, name",
    [
        ("## Cells", "Cells"),
        ("   ## Cells", "Cells"),
        ("##\tCells", "Cells"),
        ("##   Cells   ", "Cells"),
        ("## Cells ##", "Cells"),
        ("## Cells #####  ", "Cells"),
        ("## Cells\t#", "Cells"),
        ("## C#", "C#"),
        ("## C# #", "C#"),
        ("## #1 rule", "#1 rule"),
        ("## Cells\tand\ttissue", "Cells and tissue"),
    ],
)
def test_category_heading(line, name):
    assert parse(f"{line}\nSome text").sections == {name: "Some text"}


@pytest.mark.parametrize(
    "line",
    [
        "# Second topic",
        "### Deeper",
        "###### Deepest",
        "##NoSpace",
        "##",
        "## ",
        "## ##",
        "## # #",
        "    ## Indented",
        "\t## Indented with a tab",
        "text ## not at the start",
    ],
)
def test_ordinary_text_that_looks_like_a_heading(line):
    notes = parse(f"# Biology\n## Cells\nBefore\n{line}\nAfter")
    assert notes.topic == "Biology"
    assert notes.sections == {"Cells": f"Before\n{line}\nAfter"}


def test_topic_can_stand_anywhere():
    notes = parse("## Cells\nSmall\n# Biology #\nMany\n## Plants\nGreen")
    assert notes.topic == "Biology"
    assert list(notes.sections) == ["Cells", "Plants"]
    assert notes.sections["Cells"].split() == ["Small", "Many"]


@pytest.mark.parametrize(
    "name, topic",
    [
        ("Biology.md", "Biology"),
        ("Biology", "Biology"),
        ("Week 1.2.txt", "Week 1.2"),
        (" Biology .md", "Biology"),
    ],
)
def test_topic_from_the_file_name(save, name, topic):
    # "# " without text is not a heading, so it is not the topic either.
    assert load_notes(save(b"# \n## Cells\nSmall", name)).topic == topic


@pytest.mark.parametrize(
    "block",
    [
        "```\n## A\n# B\n```",
        "~~~\n## A\n~~~",
        "```python\n## A\n```",
        "   ```\n## A\n   ```  ",
        "````\n```\n## A\n````",
        "```\n## A\n`````",
        "```\n~~~\n## A\n```",
        "```\n``` python\n## A\n```",
        "```\n    ```\n## A\n```",
        "```\n\t```\n## A\n```",
        "```\n  \t```\n## A\n```",
        "~~~ `x`\n## A\n~~~",
    ],
    ids=[
        "backticks",
        "tildes",
        "language",
        "indented fence",
        "shorter fence inside",
        "longer end",
        "other character inside",
        "end with text is no end",
        "end indented by 4 is no end",
        "end indented by a tab is no end",
        "end indented by spaces and a tab is no end",
        "tildes with backticks after them",
    ],
)
def test_headings_in_a_code_block_are_text(block):
    notes = parse(f"## Cells\n{block}\n## Plants\nGreen")
    assert notes.topic == "my file"
    assert notes.sections == {"Cells": block.rstrip("\n"), "Plants": "Green"}


@pytest.mark.parametrize(
    "block",
    [
        "- ```bash\n  # A\n  ## B\n  ```",
        "* ```\n  ## A\n  ```",
        "+ ~~~\n  ## A\n  ~~~",
        "1. ```\n   ## A\n   ```",
        "12) ```\n## A\n    ```",
        "   - ```\n## A\n     ```",
        "-\t```\n## A\n\t```",
        "- 1. ```\n## A\n     ```",
        "- ```\n## A\n```",
        "- ````\n## A\n  ```\n## B\n  ````",
        "- ```\n- ```\n## A\n  ```",
        "- [ ] ```bash\n## A\n  ```",
        "* [x] ```\n## A\n  ```",
        "+ [X] ```\n## A\n      ```",
        "- [/] ~~~\n## A\n\t~~~",
        "1. [ ] ```\n## A\n   ```",
        "- 1. [ ]\t```\n## A\n     ```",
    ],
    ids=[
        "minus",
        "star",
        "plus and tildes",
        "number",
        "number with a bracket",
        "indented marker",
        "tabs",
        "two markers",
        "end without indentation",
        "shorter fence inside",
        "end after a marker is no end",
        "empty task box",
        "task box with x",
        "task box with X",
        "task box with another character and tildes",
        "task box after a number",
        "task box after two markers",
    ],
)
def test_code_block_after_a_list_marker(block):
    notes = parse(f"## Cells\n{block}\n## Plants\nGreen")
    assert notes.topic == "my file"
    assert notes.sections == {"Cells": block, "Plants": "Green"}


@pytest.mark.parametrize("start", [" ", "  ", "   "])
@pytest.mark.parametrize("end", ["", "   ", "    ", "\t", "  \t"])
def test_code_block_that_starts_after_spaces_can_end_with_another_indentation(start, end):
    text = f"- item\n{start}```bash\n## A\n{end}```"
    notes = parse(f"## Cells\n{text}\n## Plants\nGreen")
    assert notes.sections == {"Cells": text, "Plants": "Green"}


@pytest.mark.parametrize(
    "block",
    [
        '- ```python\n  def f():\n      """\n      ```\n      f()\n      ```\n      """\n  ```',
        "- ```\n      ```\n  # A\n  ## B\n  ```",
        "- ```\n      ```\n```",
        "- item\n  ```\n      ```\n  ```",
        "1. ```\n       ```\n   ```",
        "-\t~~~\n\t\t~~~\n  ~~~",
        "- [ ] ```\n          ```\n  ```",
    ],
    ids=[
        "docstring",
        "one line, then headings in the code",
        "end without indentation",
        "block below the text of the item",
        "number",
        "tabs and tildes",
        "task box",
    ],
)
def test_line_far_to_the_right_does_not_end_a_code_block_in_a_list(block):
    text = f"## Cells\n{block}\n## Plants\nGreen\n```\n## A\n```\n## Animals\nMany"
    notes = parse(text)
    assert notes.topic == "my file"
    assert list(notes.sections) == ["Cells", "Plants", "Animals"]
    assert notes.sections["Cells"] == block


def test_line_with_no_break_spaces_does_not_end_a_code_block():
    # Code that was copied from a website can contain them. In Markdown, they are ordinary text.
    text = "```python\ndef f():\n\u00a0\u00a0```\n```"
    notes = parse(f"## Cells\n{text}\n## Plants\nGreen\n```\nx\n```")
    assert list(notes.sections) == ["Cells", "Plants"]


def test_line_that_is_only_3_spaces_further_to_the_right_ends_a_code_block():
    notes = parse("## Cells\n- ```\n     ```\n  ## Plants\nGreen")
    assert list(notes.sections) == ["Cells", "Plants"]


@pytest.mark.parametrize("line", ["text", "# B", "### B", "##NoSpace", "## #", "    ## B"])
def test_code_block_that_never_ends(line):
    notes = parse(f"## Cells\n```\n{line}\nmore")
    assert notes.topic == "my file"
    assert notes.sections == {"Cells": f"```\n{line}\nmore"}


@pytest.mark.parametrize(
    "text, line_number, closing_line",
    [
        ("## Cells\n\n```\ntext\n## A\n## B\ntext", 3, "```"),
        ("```\n## A\ntext", 1, "```"),
        ("## Cells\n- [ ] ~~~~\n  ~~~\n## A", 2, "~~~~"),
        ("## Cells\n```\n## A\n```\n```python\n## B", 5, "```"),
        ("---\ntags: school\n---\n## Cells\n```\n    ```\n## A", 5, "```"),
    ],
    ids=["two headings", "no other heading", "in a list", "second block", "after properties"],
)
def test_code_block_that_never_ends_must_not_hide_a_category(text, line_number, closing_line):
    message = error_from(parse, text)
    assert f"Line {line_number}:" in message
    assert "never ends" in message
    assert f"only {closing_line} " in message


@pytest.mark.parametrize(
    "later", ["```\ncode\n```", "```python\ncode\n```", "- ```\n  code\n  ```"]
)
@pytest.mark.parametrize(
    "block",
    ["- ```\n## A\n  ```", "- ```\ncode\n## A\n# B\n```", "text\n   ```\n   code\n## A\n   ```"],
    ids=["in a list", "in a list without indentation", "not in a list"],
)
def test_code_block_with_its_own_end_can_contain_a_heading(block, later):
    notes = parse(f"## Cells\n{block}\n## Plants\nGreen\n{later}\n## Animals\nMany")
    assert list(notes.sections) == ["Cells", "Plants", "Animals"]


def test_code_block_in_a_list_that_ends_too_far_to_the_right():
    message = error_from(parse, "## Cells\n- ```\n  code\n      ```\n## Plants\nGreen")
    assert "Line 2:" in message
    assert "never ends" in message
    assert "Indent it as far as the ``` in line 2." in message


def test_code_block_at_the_start_of_a_line_brings_no_hint_about_the_indentation():
    assert "Indent" not in error_from(parse, "## Cells\n```\n    ```\n## Plants\nGreen")


@pytest.mark.parametrize(
    "line",
    [
        "``not a block",
        "    ```",
        "```code in one line```",
        "- ```code in one line```",
        "- text ```",
        "-```",
        "1 ```",
        "- [ ] ```code in one line```",
        "- [ ]```",
        "- [] ```",
        "- [ab] ```",
        "[ ] ```",
    ],
)
def test_line_that_does_not_start_a_code_block(line):
    notes = parse(f"## Cells\n{line}\n## Plants\nGreen")
    assert notes.sections == {"Cells": line, "Plants": "Green"}


@pytest.mark.parametrize(
    "intro, has_intro",
    [
        ("", False),
        ("# Biology\n", False),
        ("\n  \n# Biology\n\t\n", False),
        ("# Biology\nMy notes\n", True),
        ("---\ntags: school\n---\n# Biology\n", True),
        ("# Biology\n# Second\n", True),
    ],
)
def test_text_before_the_first_category(intro, has_intro):
    notes = parse(f"{intro}## Cells\nSmall")
    assert notes.has_intro is has_intro
    assert notes.sections == {"Cells": "Small"}


@pytest.mark.parametrize("mark", [b"", codecs.BOM_UTF8], ids=["no mark", "byte order mark"])
@pytest.mark.parametrize("line_end", [b"\n", b"\r\n", b"\r"], ids=["LF", "CRLF", "CR"])
def test_obsidian_properties_are_never_headings(save, mark, line_end):
    text = b"---\n# comment\ntags: school\n---\n# Biology\n## Cells\nSmall"
    notes = load_notes(save(mark + text.replace(b"\n", line_end)))
    assert notes == Notes("Biology", {"Cells": "Small"}, has_intro=True)


def test_properties_in_utf_16(save):
    data = "---\n# comment\n---\n## Cells\nSmall".encode("utf-16")
    assert load_notes(save(data, "Biology.md")).topic == "Biology"


@pytest.mark.parametrize(
    "properties",
    ["---\n---", "---  \n# comment\n---\t", "---\n```\n---", "---\n# comment\n##tag\n### A\n---"],
)
def test_properties_end_at_the_next_line_of_dashes(properties):
    notes = parse(f"{properties}\n# Biology\n## Cells\nSmall\n---\n## Plants\nGreen\n---")
    assert notes.topic == "Biology"
    assert notes.sections == {"Cells": "Small\n---", "Plants": "Green\n---"}


@pytest.mark.parametrize(
    "text, title",
    [
        ("---\n# Biology\n---\n", "Biology"),
        ("---\ntags: school\n  # Biology #\n# Second\n---\n", "Biology"),
        ("---\ntags: school\n---\n", None),
        ("---\n# comment\n---\n# Biology\n", None),
        ("```\n# Biology\n```\n", None),
        ("", None),
    ],
    ids=["title", "between others", "no title", "other topic", "code block", "no properties"],
)
def test_title_in_the_properties_is_kept_if_the_topic_is_the_file_name(text, title):
    assert parse(f"{text}## Cells\nSmall").title_in_properties == title


@pytest.mark.parametrize(
    "start",
    [
        "---\n# Biology",
        "---\n# Biology\n ---",
        "---\n# Biology\n----",
        "---\n# Biology\n--- x",
        " ---\n# Biology\n---",
        "----\n# Biology\n---",
        "--- x\n# Biology\n---",
        "\n---\n# Biology\n---",
        "Text\n---\n# Biology\n---",
    ],
    ids=[
        "no end",
        "end is indented",
        "end has 4 dashes",
        "end has text",
        "start is indented",
        "start has 4 dashes",
        "start has text",
        "start in the second line",
        "start under text",
    ],
)
def test_dashes_that_do_not_start_properties(start):
    # In properties, "# Biology" would be text, and the topic would be the name of the file.
    notes = parse(f"{start}\n## Cells\nSmall")
    assert notes == Notes("Biology", {"Cells": "Small"}, has_intro=True)


def test_dashes_around_a_category_are_horizontal_rules():
    notes = parse("---\n# Biology\n## Cells\nSmall\n---\n## Plants\nGreen")
    assert notes == Notes("Biology", {"Cells": "Small\n---", "Plants": "Green"}, has_intro=True)


def test_horizontal_rules_later_in_the_file_are_text():
    notes = parse("# Biology\n---\n## Cells\nSmall\n---\n## Plants\nGreen\n---")
    assert notes.topic == "Biology"
    assert notes.sections == {"Cells": "Small\n---", "Plants": "Green\n---"}


def test_line_numbers_in_errors_count_the_properties():
    assert "Line 5:" in error_from(parse, "---\ntags: school\n---\n# Biology\n## Cells\n")


@pytest.mark.parametrize("text", ["", "# Biology\nText\n### Cells\nSmall"])
def test_no_category(text):
    assert "##" in error_from(parse, text)


def test_at_most_50_categories():
    fifty = "".join(f"## Category {number}\ntext\n" for number in range(50))
    assert len(parse(fifty).sections) == 50
    assert "50" in error_from(parse, fifty + "## One more\ntext")


@pytest.mark.parametrize("mark", ["#", "##"])
def test_name_length_limit(mark):
    longest = "x" * 100
    template = "## Cells\nSmall\n{mark}   {name}   \nText"
    notes = parse(template.format(mark=mark, name=longest))
    assert longest in [notes.topic, *notes.sections]

    message = error_from(parse, template.format(mark=mark, name=longest + "x"))
    assert "100" in message
    assert "Line 3" in message


def test_length_of_a_heading_that_is_only_text_does_not_matter():
    assert parse(f"# Biology\n## Cells\n# {'x' * 101}").topic == "Biology"


def test_file_name_length_limit(save):
    text = b"## Cells\nSmall"
    assert load_notes(save(text, "x" * 100 + ".md")).topic == "x" * 100

    message = error_from(load_notes, save(text, "x" * 101 + ".md"))
    assert "100" in message
    assert "x" * 101 + ".md" in message


def test_file_name_that_is_blank_cannot_be_the_topic(save):
    assert "file name" in error_from(load_notes, save(b"## Cells\nSmall", " .md"))


@pytest.mark.parametrize(
    "first, second",
    [("Cells", "Cells"), ("Cells", "  CELLS ##"), ("Straße", "STRASSE")],
)
def test_two_equal_categories(first, second):
    message = error_from(parse, f"## {first}\none\n\n## Plants\ntwo\n## {second}\nthree")
    assert first in message
    assert "1 and 6" in message


@pytest.mark.parametrize(
    "text",
    [
        "# Biology\n## Plants\n## Cells\nSmall",
        "# Biology\n## Plants\n \n\t\n## Cells\nSmall",
        "## Cells\nSmall\n## Plants",
        "## Cells\nSmall\n## Plants\n# Biology\n",
    ],
    ids=["next heading", "blank lines", "end of the file", "only the topic"],
)
def test_section_without_text(text):
    line_number = text.split("\n").index("## Plants") + 1
    message = error_from(parse, text)
    assert "Plants" in message
    assert f"Line {line_number}:" in message


def test_errors_in_the_text_name_the_file(save):
    path = save(b"no headings")
    assert str(path) in error_from(load_notes, path)


def test_text_for_ignores_case():
    notes = parse("## Cells\nSmall\n## Straße\nLong")
    assert notes.text_for("cELLS") == "Small"
    assert notes.text_for("STRASSE") == "Long"
    with pytest.raises(KeyError):
        notes.text_for("Plants")


# Splitting long sections


@pytest.mark.parametrize(
    "text, parts",
    [
        ("short", ["short"]),
        ("1234567890", ["1234567890"]),
        ("1234\n67890", ["1234\n67890"]),
        ("1234\n678901", ["1234", "678901"]),
        ("a\nb\nc\nd\ne\nf", ["a\nb\nc\nd\ne", "f"]),
        ("1234567890abcdefghijXYZ", ["1234567890", "abcdefghij", "XYZ"]),
        ("ab\n1234567890XYZ\ncd", ["ab", "1234567890", "XYZ\ncd"]),
        ("1234567890\n\n \n\nabcdefghij", ["1234567890", "abcdefghij"]),
        ("a\n\nb", ["a\n\nb"]),
        ("", []),
        (" \n\n", []),
    ],
)
def test_split_into_parts(text, parts):
    assert split_into_parts(text, limit=10) == parts


def test_split_uses_4000_characters():
    text = "x" * 4000
    assert split_into_parts(text) == [text]
    assert split_into_parts(text + "y") == [text, "y"]


def test_split_loses_no_text_and_cuts_only_lines_that_are_too_long():
    # Lines of every length from 0 to 25, so many of them end exactly at the limit.
    lines = ["abcdefghijklmnopqrstuvwxyz"[:length] for length in range(26)] * 3
    text = "\n".join(lines)
    for limit in range(1, 30):
        parts = split_into_parts(text, limit)
        assert all(0 < len(part) <= limit for part in parts)
        assert "".join(parts).replace("\n", "") == text.replace("\n", "")

        lines_in_parts = [line for part in parts for line in part.split("\n")]
        for line in lines:
            assert not line or len(line) > limit or line in lines_in_parts


# The sample note


def test_sample_note():
    notes = load_notes(SAMPLE)
    assert notes.topic == "Photosynthesis"
    assert list(notes.sections) == ["Light reactions", "Calvin cycle", "Why it matters"]
    assert not notes.has_intro
    for text in notes.sections.values():
        assert 60 <= len(text.split()) <= 150
        # Each fact is one line.
        facts = [line for line in text.split("\n") if line.startswith("- ")]
        assert len(set(facts)) >= 10
