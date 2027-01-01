"""Cuts the notes of a part into blocks, finds its facts, and compares answers with them."""

import re
from dataclasses import replace
from textwrap import dedent

from coach.notes import LIST_MARKER, Fence, count_indentation, ends_code_block, find_fence

MIN_WORDS = 3
MAX_FACT_LENGTH = 500

# "1914. The war begins" starts with a year, and not with the number of a list.
ITEM_LINE = re.compile(r"[ \t]*(?!\d{4}[.)])" + LIST_MARKER + r"(.*)")
HEADING_LINE = re.compile(r" {0,3}#+[ \t]+(.*)")

# A "|" between two cells. "\|" is an ordinary character inside a cell.
CELL_BORDER = re.compile(r"(?<!\\)\|")
DASHES = re.compile(r":?-+:?")  # one cell of the line below the header row

# The signs of a quote, such as "> ", and the kind of an Obsidian callout, such as "[!note]".
QUOTE_SIGNS = re.compile(r"^ {0,3}>[> \t]*(\[!\w+\][+-]?[ \t]*)?")

# A ".", "!" or "?", then a space, then a capital letter or a digit. "e.g." and initials like
# "J. Smith" do not end a sentence, and neither does a year that starts one: "1914. The war begins."
SENTENCE_END = re.compile(
    r"(?<=[.!?])(?<![.\s]\w\.)(?<!^ \d{4}\.)(?<![.!?] \d{4}\.)\s+(?=[\"'(\[]?[A-Z0-9])"
)

# The signs around a word that make it bold or italic in the notes, such as "**" or "_".
BOLD = re.compile(r"""(?<!\w)[*_]+(?=["'(\w])|(?<=[\w.,;:!?"')])[*_]+(?!\w)""")

# "**bold**" and "*italic*", but not "2*3*4" and not "*args".
STARS = re.compile(r"(?<!\w)(\*{1,3})(?=\S)(.+?)(?<=\S)\1(?!\w)")

# The words of a text, and the signs that change what it says: "+", "*", "!=", and a "-" before a
# word. The signs that are left out are punctuation.
WORDS_AND_SIGNS = re.compile(
    r"""\w+|(?<!\w)-(?=\w)|!=|[^\w\s.,;:!?…¿¡،؛؟。，、"'`“”„‚‘’«»()\[\]{}\u2013\u2014-]"""
)


def read_blocks(text: str) -> list[dict]:
    """Cut the text into blocks such as {"kind": "item", "text": "..."}, in their order."""
    lines = remove_quote_signs(text.split("\n"))
    blocks = []
    start = 0
    while start < len(lines):
        kind = find_kind(lines, start)
        end = find_end(lines, start, kind)
        if kind is not None:
            blocks.append({"kind": kind, "text": read_text(lines[start:end], kind)})
        start = end
    return [block for block in blocks if block["text"].strip()]


def remove_quote_signs(lines: list[str]) -> list[str]:
    """Turn "> - a fact" into "- a fact". In a code block, ">" belongs to the code."""
    result = []
    fence = None
    is_quoted = False  # the code block itself stands in a quote
    for line in lines:
        without_signs = QUOTE_SIGNS.sub("", line)
        if fence is None:
            is_quoted = without_signs != line
            line = without_signs
            fence = read_fence(line)
        else:
            line = without_signs if is_quoted else line
            if ends_code_block(line, fence):
                fence = None
        result.append(line)
    return result


def find_kind(lines: list[str], number: int) -> str | None:
    """Return the kind of block that starts on this line, or None if the line has no text."""
    line = lines[number]
    if read_fence(line) is not None:
        return "code"
    # An empty line, a line of "---" or "***", or a bullet with nothing behind it.
    if line.strip().strip("-*_+ \t") == "":
        return None
    if HEADING_LINE.match(line):
        return "heading"
    if starts_table(lines, number):
        return "table"
    if ITEM_LINE.match(line):
        return "item"
    return "text"


def find_end(lines: list[str], start: int, kind: str | None) -> int:
    """Return the number of the first line after the block."""
    end = start + 1
    if kind == "code":
        fence = read_fence(lines[start])
        while end < len(lines) and not ends_code_block(lines[end], fence):
            end += 1
        return min(end + 1, len(lines))  # the line that ends the code belongs to it
    if kind == "table":
        while end < len(lines) and "|" in lines[end]:
            end += 1
    if kind in ("item", "text"):
        # Lines directly below that start nothing new belong to it.
        while end < len(lines) and find_kind(lines, end) == "text":
            end += 1
    return end


def read_text(lines: list[str], kind: str) -> str:
    """Return the text of a block without the marks that only say what kind it is."""
    if kind == "code":
        fence = read_fence(lines[0])
        return dedent("\n".join(line for line in lines[1:] if not ends_code_block(line, fence)))
    if kind == "table":
        return dedent("\n".join(lines))

    first_line = lines[0]
    if kind == "item":
        first_line = ITEM_LINE.match(first_line)[1]
    if kind == "heading":
        first_line = HEADING_LINE.match(first_line)[1]
    # split() without an argument also removes tabs and repeated spaces.
    return " ".join(" ".join([first_line, *lines[1:]]).split())


def read_fence(line: str) -> Fence | None:
    """Return the start of a code block, or None.

    find_fence() allows 3 spaces in front. Here it counts at any depth, because code often stands
    in a list inside another list.
    """
    fence = find_fence(line.lstrip(" \t"), line_number=0)  # only marks and column matter here
    if fence is None:
        return None
    return replace(fence, column=fence.column + count_indentation(line))


def starts_table(lines: list[str], number: int) -> bool:
    """Say whether this line is a header row. Below it is a line of dashes with as many cells."""
    if number + 1 == len(lines) or "|" not in lines[number] or "|" not in lines[number + 1]:
        return False
    cells = read_cells(lines[number + 1])
    only_dashes = cells != [] and all(DASHES.fullmatch(cell) for cell in cells)
    return only_dashes and len(cells) == len(read_cells(lines[number]))


def read_cells(line: str) -> list[str]:
    """Return the cells of one line of a table. The "|" at its start and end can be missing."""
    cells = [cell.strip().replace("\\|", "|") for cell in CELL_BORDER.split(line.strip())]
    if cells[0] == "":
        cells = cells[1:]
    if cells and cells[-1] == "":
        cells = cells[:-1]
    return cells


def find_facts(text: str) -> list[str]:
    """Return everything in the notes of a part that can be asked about, in its order."""
    facts = []
    for block in read_blocks(text):
        if block["kind"] == "item":
            facts.append(block["text"])
        elif block["kind"] == "text":
            facts.extend(split_sentences(block["text"]))
        elif block["kind"] == "table":
            facts.extend(read_rows(block["text"]))
    # A dictionary keeps the order and has each fact only once.
    return [fact for fact in dict.fromkeys(facts) if can_be_asked(fact)]


def split_sentences(text: str) -> list[str]:
    # The space in front lets SENTENCE_END see that "J." at the very start is an initial.
    return [sentence.strip() for sentence in SENTENCE_END.split(" " + text)]


def read_rows(table: str) -> list[str]:
    """Return each row below the line of dashes, such as "Planet: Mars; Moons: 2"."""
    header_row, _, *rows = table.split("\n")
    names = read_cells(header_row)
    facts = []
    for row in rows:
        cells = [
            f"{name}: {cell}" if name else cell
            for name, cell in zip(names, read_cells(row))
            if cell
        ]
        facts.append("; ".join(cells))
    return facts


def can_be_asked(fact: str) -> bool:
    """Say whether this is a statement, and neither too short nor too long."""
    is_statement = not fact.rstrip("*_").endswith(("?", ":"))  # "**Causes:**" ends with ":" too
    return is_statement and len(fact.split()) >= MIN_WORDS and len(fact) <= MAX_FACT_LENGTH


def is_same_sentence(answer: str, text: str) -> bool:
    """Say whether a student has written this sentence. Only then it is right without the model.

    Spaces and the full stop do not matter, and nobody has to type the signs for bold text and code.
    Small letters are always fine, but other capital letters are not: "5 mW" is not "5 MW".

    False for less than 3 words. There, a small thing can be all that counts: "Cl-", "mW" or ";".
    """
    words = split_sentence(answer)
    without_signs = STARS.sub(r"\2", text).replace("`", "")
    return len(words) >= 3 and any(
        len(words) == len(saved) and all(a in (b, b.lower()) for a, b in zip(words, saved))
        for saved in (split_sentence(text), split_sentence(without_signs))
    )


def split_sentence(text: str) -> list[str]:
    """Return the words, without the capital letter at the start and the full stop at the end."""
    text = text.strip().replace("\u2019", "'")
    return (text[:1].lower() + text[1:]).removesuffix(".").split()


def is_same_text(answer: str, fact: str) -> bool:
    """Say whether both have the same words in the same order. Case and punctuation do not matter.

    Enough to show a text only once, but not for a grade: "(a + b) * 2" is the same as "a + b * 2".
    """
    answer_words, fact_words = [
        WORDS_AND_SIGNS.findall(BOLD.sub("", text.casefold())) for text in (answer, fact)
    ]
    return answer_words == fact_words
