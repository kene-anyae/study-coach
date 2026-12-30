"""Reads the student's notes: the # heading is the topic, and each ## heading is a category."""

import codecs
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from coach.errors import NotesError

MAX_FILE_BYTES = 1_000_000

# Mastery API's own limits. A topic can never be changed there, so we check before creating it.
MAX_NAME_LENGTH = 100
MAX_CATEGORIES = 50

NOT_TEXT = "This is not UTF-8 or UTF-16 text. Save the notes as plain text in UTF-8."

# Up to 3 spaces, "#" or "##", a space or tab, then the rest of the line.
HEADING_LINE = re.compile(r" {0,3}(##?)[ \t](.*)")

# What stands before each item of a list, such as "- ", "* " or "1. ". A task also has a box,
# such as "- [ ] " or "- [x] ".
LIST_MARKER = r"(?:[-*+]|[0-9]+[.)])[ \t]+(?:\[.\][ \t]+)?"

# Up to 3 spaces, then any list markers, then the 3 or more backticks or tildes that start a
# code block.
FENCE_LINE = re.compile(r"( {0,3}(?:" + LIST_MARKER + r")*)(`{3,}|~{3,})")


@dataclass(frozen=True)
class Notes:
    topic: str
    sections: dict[str, str]  # category -> text, in file order
    has_intro: bool  # there is text before the first ##
    title_in_properties: str | None = None  # a # line there, if the topic is the file name

    def text_for(self, category: str) -> str:
        """Return the text of a category. Mastery API may spell its name in another case."""
        for name, text in self.sections.items():
            if name.casefold() == category.casefold():
                return text
        raise KeyError(category)


@dataclass(frozen=True)
class Heading:
    line_number: int  # the first line is 1
    level: int  # 1 for "#", 2 for "##"
    name: str


@dataclass(frozen=True)
class Fence:
    """The start of a code block."""

    line_number: int  # the first line is 1
    marks: str  # the backticks or tildes
    column: int  # how far to the right they stand, 0 at the start of the line


def load_notes(path: Path) -> Notes:
    """Read a notes file, or raise NotesError with the path and the problem."""
    try:
        return parse_notes(read_text(path), file_topic=path.stem)
    except NotesError as error:
        raise NotesError(f"{path}: {error}") from error


def read_text(path: Path) -> str:
    """Return the text of the file."""
    # Without this check, Windows calls it "Permission denied", which does not help.
    if path.is_dir():
        raise NotesError("This is a folder. Give the path of one notes file.")

    try:
        with path.open("rb") as file:
            # One byte more than allowed is enough to see that a file is too large.
            data = file.read(MAX_FILE_BYTES + 1)
    except OSError as error:
        raise NotesError(f"The file cannot be opened ({error.strerror}).") from error

    if len(data) > MAX_FILE_BYTES:
        raise NotesError(f"The file is too large. Use at most {MAX_FILE_BYTES:,} bytes.")
    return decode(data)


def decode(data: bytes) -> str:
    """Turn the bytes of a file into text. Other encodings are refused, not guessed."""
    # PowerShell 5.1 writes UTF-16 with ">". It always starts with a byte order mark.
    is_utf16 = data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE))
    try:
        text = data.decode("utf-16" if is_utf16 else "utf-8-sig")
    except UnicodeDecodeError as error:
        raise NotesError(NOT_TEXT) from error

    # Notes never contain a zero character, but Word files and other encodings do.
    if "\0" in text:
        raise NotesError(NOT_TEXT)
    return text


def clean_text(text: str) -> str:
    """Remove control characters except line ends and tabs, and surrogates."""
    # Cc = control characters, Cs = surrogates, which cannot be saved or sent as UTF-8.
    return "".join(
        character
        for character in text
        if character in "\n\t" or unicodedata.category(character) not in ("Cc", "Cs")
    )


def parse_notes(text: str, file_topic: str) -> Notes:
    """Find the topic and the categories. `file_topic` is the topic if there is no # heading."""
    # Line ends first, because clean_text would remove a lone "\r" and join two lines.
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = clean_text(text).split("\n")

    headings = find_headings(lines)
    topic_headings = [heading for heading in headings if heading.level == 1]
    categories = [heading for heading in headings if heading.level == 2]

    title_in_properties = None
    if topic_headings:
        # Only the first one is the topic. The others are ordinary text.
        topic_heading = topic_headings[0]
        check_heading_length(topic_heading)
        topic = topic_heading.name
        # The topic may stand inside a section, but it is not part of that section's text.
        lines[topic_heading.line_number - 1] = ""
    else:
        topic = topic_from_file_name(file_topic)
        title_in_properties = find_title_in_properties(lines)

    check_categories(categories)
    intro_lines = lines[: categories[0].line_number - 1]
    return Notes(
        topic=topic,
        sections=read_sections(lines, categories),
        has_intro=any(line.strip() for line in intro_lines),
        title_in_properties=title_in_properties,
    )


def find_headings(lines: list[str]) -> list[Heading]:
    """Return every # and ## heading that is not in the properties or inside a code block."""
    headings = []
    fence = None  # the start of the code block we are in
    skipped = count_property_lines(lines)
    for line_number, line in enumerate(lines[skipped:], start=skipped + 1):
        if fence is not None:
            if ends_code_block(line, fence):
                fence = None
            continue

        fence = find_fence(line, line_number)
        heading = read_heading(line, line_number)
        if heading is not None:
            headings.append(heading)

    if fence is not None:
        check_block_without_end(lines, fence)
    return headings


def count_property_lines(lines: list[str]) -> int:
    """Return how many lines the Obsidian properties take at the start of the file.

    They stand between two lines of "---", and a "# comment" in them is not a heading.
    """
    if lines[0].rstrip() != "---":
        return 0
    for line_number, line in enumerate(lines[1:], start=2):
        if line.rstrip() == "---":
            return line_number
        if is_category(line):
            break
    # Without an end, or with a category before it, the first line is only a horizontal rule.
    return 0


def find_title_in_properties(lines: list[str]) -> str | None:
    """Return a # line of the properties. The student may have meant it as the topic."""
    for line in lines[: count_property_lines(lines)]:
        heading = read_heading(line, line_number=0)  # only the name matters here
        if heading is not None:
            return heading.name
    return None


def find_fence(line: str, line_number: int) -> Fence | None:
    """Return the start of a code block, or None if no block starts on this line."""
    match = FENCE_LINE.match(line)
    if match is None:
        return None

    before, marks = match.groups()
    rest_of_line = line[match.end() :]
    # ```like this``` is code inside one line. If it started a block, every heading after it
    # would be lost.
    if "`" in marks and "`" in rest_of_line:
        return None
    return Fence(line_number=line_number, marks=marks, column=count_columns(before))


def count_columns(text: str) -> int:
    """Return how wide the text is. In Markdown, a tab goes on to the next multiple of 4."""
    return len(text.expandtabs(4))


def count_indentation(line: str) -> int:
    """Return how wide the spaces and tabs at the start of the line are."""
    return count_columns(line[: len(line) - len(line.lstrip(" \t"))])


def ends_code_block(line: str, fence: Fence) -> bool:
    """Say whether the line has only the character of the fence, at least as many times."""
    # A line that stands 4 or more columns further to the right than the start belongs to the
    # code, for example to a docstring.
    if count_indentation(line) >= fence.column + 4:
        return False
    marks = line.strip(" \t")
    return len(marks) >= len(fence.marks) and set(marks) == {fence.marks[0]}


def check_block_without_end(lines: list[str], fence: Fence) -> None:
    """Raise NotesError if a code block that never ends hides a category."""
    # Line numbers start at 1 and list positions at 0, so this starts after the fence.
    if any(is_category(line) for line in lines[fence.line_number :]):
        message = (
            f"Line {fence.line_number}: the code block that starts here never ends, so the "
            f"## headings after it would be lost. Add a line with only {fence.marks} after the code."
        )
        if fence.column > 0:
            message += f" Indent it as far as the {fence.marks} in line {fence.line_number}."
        raise NotesError(message)


def is_category(line: str) -> bool:
    """Say whether the line is a ## heading."""
    heading = read_heading(line, line_number=0)  # only the level matters here
    return heading is not None and heading.level == 2


def read_heading(line: str, line_number: int) -> Heading | None:
    """Return the heading on this line, or None if it is ordinary text."""
    match = HEADING_LINE.match(line)
    if match is None:
        return None

    # Mastery API refuses tabs in names.
    name = match[2].replace("\t", " ").strip()

    # "Cells ##" is "Cells", but "C#" keeps its "#".
    without_closing = name.rstrip("#")
    if without_closing.endswith(" "):
        name = without_closing.strip()

    if not name.strip("# "):
        return None
    return Heading(line_number=line_number, level=len(match[1]), name=name)


def check_heading_length(heading: Heading) -> None:
    """Raise NotesError if the name is too long for Mastery API."""
    if len(heading.name) > MAX_NAME_LENGTH:
        raise NotesError(
            f"Line {heading.line_number}: this heading has {len(heading.name)} characters. "
            f"Use at most {MAX_NAME_LENGTH}."
        )


def topic_from_file_name(file_topic: str) -> str:
    """Return the topic for notes without a # heading."""
    topic = clean_text(file_topic).strip()
    if not 1 <= len(topic) <= MAX_NAME_LENGTH:
        raise NotesError(
            f'There is no # heading, and the file name "{file_topic}" cannot be the topic. '
            f"A topic has 1 to {MAX_NAME_LENGTH} characters. Add a # heading."
        )
    return topic


def check_categories(categories: list[Heading]) -> None:
    """Raise NotesError if Mastery API would refuse these categories."""
    if not categories:
        raise NotesError("There is no ## heading. Each category starts with one, like: ## Cells")
    if len(categories) > MAX_CATEGORIES:
        raise NotesError(
            f"There are {len(categories)} ## headings. Use at most {MAX_CATEGORIES}."
        )

    seen = {}  # name without case -> heading
    for category in categories:
        check_heading_length(category)
        key = category.name.casefold()
        if key in seen:
            first = seen[key]
            raise NotesError(
                f"Lines {first.line_number} and {category.line_number} have the same "
                f'## heading: "{first.name}" and "{category.name}". Rename one of them.'
            )
        seen[key] = category


def read_sections(lines: list[str], categories: list[Heading]) -> dict[str, str]:
    """Return the text under each category, up to the next category or the end of the file."""
    sections = {}
    for number, category in enumerate(categories):
        # Line numbers start at 1 and list positions at 0, so this is the line after the heading.
        start = category.line_number
        is_last = number == len(categories) - 1
        end = len(lines) if is_last else categories[number + 1].line_number - 1

        text = "\n".join(lines[start:end]).strip("\n")
        if not text.strip():
            # No question could ever be written, so the topic could never be mastered.
            raise NotesError(
                f'Line {category.line_number}: there is no text under "{category.name}". '
                "Write some notes there, or remove the heading."
            )
        sections[category.name] = text
    return sections


def split_into_parts(text: str, limit: int = 4000) -> list[str]:
    """Split a long section into parts of at most `limit` characters, between lines if possible."""
    pieces = []
    for line in text.split("\n"):
        pieces.extend(cut_line(line, limit))

    parts = [pieces[0]]
    for piece in pieces[1:]:
        longer_part = parts[-1] + "\n" + piece
        if len(longer_part) <= limit:
            parts[-1] = longer_part
        else:
            parts.append(piece)

    # A blank part has nothing to ask about.
    return [part for part in parts if part.strip()]


def cut_line(line: str, limit: int) -> list[str]:
    """Cut a line every `limit` characters. A line that fits stays whole."""
    if len(line) <= limit:
        return [line]
    return [line[start : start + limit] for start in range(0, len(line), limit)]
