"""Notes, topics, settings and the home screen, as in docs/window/api.md."""

import time
from datetime import date, timedelta
from pathlib import Path

import pytest

from window.data import Data, RequestError
from window.study import get_study, open_part, start_run
from window.topics import check_notes, delete_topic, get_home, save_notes, save_settings
from window_fakes import DAY, MODEL, add_notes, finish_run, make_notes, read, take_step, write_all

SAMPLE = Path(__file__).parent.parent / "notes" / "sample.md"
SETTINGS = {"kind": "mix", "size": 10, "practice": True, "reviews": True, "theme": "late-night"}
ALL_TABLES = ("topics", "parts", "facts", "rounds", "questions")


@pytest.fixture
def data(tmp_path):
    data = Data(tmp_path / "study.sqlite")
    yield data
    data.close()


def save(data, text, source="biology.md", replace=False, today=DAY):
    return save_notes(data, MODEL, today, text, source, replace)


def change_settings(data, **changes):
    return save_settings(data, MODEL, DAY, **SETTINGS | changes)


def error_from(function, *arguments, **fields):
    """Call the function, check that it is refused, and return the code and the message."""
    with pytest.raises(RequestError) as caught:
        function(*arguments, **fields)
    return caught.value.code, str(caught.value)


def count_rows(data):
    return [read(data, f"SELECT count(*) FROM {table}")[0][0] for table in ALL_TABLES]


def parts_of(data, today=DAY):
    """Return the parts of the only topic in Home, by their names."""
    [topic] = get_home(data, MODEL, today)["topics"]
    return {part["name"]: part for part in topic["parts"]}


# The home screen


def test_home_at_the_first_start(data):
    assert get_home(data, MODEL, DAY) == {
        "settings": SETTINGS,
        "model": MODEL,
        "current_part": None,
        "topics": [],
    }


def test_home_as_in_the_contract(data):
    """The example of api.md, with the sample notes."""
    text = SAMPLE.read_text(encoding="utf-8")
    home = save(data, text, "photosynthesis.md")
    light, calvin, why = [part["id"] for part in home["topics"][0]["parts"]]
    finish_run(data, light, "round", right=10)
    finish_run(data, calvin, "round", right=7)
    study = start_run(data, MODEL, DAY, calvin, "round")
    while study["run"]["position"] < 3:
        study = take_step(data, study, right=study["run"]["position"] < 2)

    assert get_home(data, MODEL, DAY) == {
        "settings": SETTINGS,
        "model": MODEL,
        "current_part": calvin,
        "topics": [
            {
                "id": 1,
                "name": "Photosynthesis",
                "source": "photosynthesis.md",
                "next_part": calvin,
                "parts": [
                    {"id": light, "name": "Light reactions", "facts": 11, "last_right": 10,
                     "last_total": 10, "mastered": True, "comes_back_in": 3, "open_run": None},
                    {"id": calvin, "name": "Calvin cycle", "facts": 11, "last_right": 7,
                     "last_total": 10, "mastered": False, "comes_back_in": None,
                     "open_run": {"type": "round", "position": 3, "size": 10, "right": 2}},
                    {"id": why, "name": "Why it matters", "facts": 11, "last_right": None,
                     "last_total": None, "mastered": False, "comes_back_in": None,
                     "open_run": None},
                ],
            }
        ],
    }


def test_topics_stand_in_the_order_in_which_they_were_added(data):
    save(data, "# Zoology\n## A\nAnimals can move.")
    save(data, "# Art\n## A\nPictures have colors.")
    home = save(data, "# Zoology\n## A\nAnimals can move fast.", replace=True)
    assert [topic["name"] for topic in home["topics"]] == ["Zoology", "Art"]


def test_which_part_is_next(data):
    first, second, third = add_notes(data, First=5, Second=5, Third=5)

    def next_part(today=DAY):
        return get_home(data, MODEL, today)["topics"][0]["next_part"]

    assert next_part() == first  # never tried
    start_run(data, MODEL, DAY, third, "round")
    assert next_part() == third  # begun
    finish_run(data, third, "round", right=0)
    finish_run(data, second, "round", right=5)
    assert next_part() == third  # tried, and not mastered
    assert next_part(DAY + timedelta(days=3)) == second  # comes back today
    finish_run(data, third, "round", right=5)
    assert next_part() == first
    finish_run(data, first, "round", right=5)
    assert next_part() is None  # all are mastered
    assert next_part(DAY + timedelta(days=3)) == first


@pytest.mark.parametrize("type", ["practice", "round"])
def test_an_open_run_counts_its_own_right_answers(data, type):
    """Also the one that is still on the screen with its grade, and none of an earlier round."""
    [part_id] = add_notes(data, Cells=4)
    change_settings(data, kind="choice")
    finish_run(data, part_id, "round", right=3)
    start_run(data, MODEL, DAY, part_id, type)
    write_all(data)
    study = get_study(data, MODEL)
    runs = [parts_of(data)["Cells"]["open_run"]]
    for is_right in (True, False, True):
        study = take_step(data, study, right=is_right)
        runs.append(parts_of(data)["Cells"]["open_run"])
        study = take_step(data, study)  # "Next question"
    assert runs == [
        {"type": type, "position": position, "size": 4, "right": right}
        for position, right in [(0, 0), (0, 1), (1, 1), (2, 2)]
    ]


# The calendar


def test_days_count_from_midnight_and_0_is_today_or_earlier(data):
    [part_id] = add_notes(data, Cells=5)
    finish_run(data, part_id, "round", right=5)
    days = [parts_of(data, DAY + timedelta(days=n))["Cells"]["comes_back_in"] for n in range(6)]
    assert days == [3, 2, 1, 0, 0, 0]


@pytest.mark.parametrize("step, days", [(0, 3), (1, 7), (2, 21)])
def test_a_clock_that_was_ahead_is_repaired(data, step, days):
    [part_id] = add_notes(data, Cells=5)
    wrong_day = date(2031, 6, 1)
    finish_run(data, part_id, "round", right=5, today=wrong_day)
    for _ in range(step):
        wrong_day += timedelta(days=21)
        finish_run(data, part_id, "review", right=4, today=wrong_day)
    assert read(data, "SELECT step FROM parts") == [(step,)]

    assert parts_of(data)["Cells"]["comes_back_in"] == days
    # It is saved, so the day comes nearer from now on.
    assert read(data, "SELECT due FROM parts") == [((DAY + timedelta(days=days)).isoformat(),)]
    assert parts_of(data, DAY + timedelta(days=1))["Cells"]["comes_back_in"] == days - 1
    assert parts_of(data, DAY + timedelta(days=days))["Cells"]["comes_back_in"] == 0


def test_reviews_off_and_on_again(data):
    first, second = add_notes(data, First=5, Second=5)
    finish_run(data, first, "round", right=5)
    late = DAY + timedelta(days=9)

    change_settings(data, reviews=False)
    [topic] = get_home(data, MODEL, late)["topics"]
    assert topic["parts"][0]["mastered"] is True
    assert topic["parts"][0]["comes_back_in"] is None
    assert topic["next_part"] == second
    assert error_from(start_run, data, MODEL, late, first, "review")[0] == "not_now"

    change_settings(data, reviews=True)
    [topic] = get_home(data, MODEL, late)["topics"]
    assert topic["parts"][0]["comes_back_in"] == 0
    assert topic["next_part"] == first


# Settings


def test_all_five_settings_are_saved(data):
    new = {"kind": "typed", "size": 15, "practice": False, "reviews": False, "theme": "deep-sea"}
    assert save_settings(data, MODEL, DAY, **new)["settings"] == new
    assert get_home(data, MODEL, DAY)["settings"] == new


def test_the_six_themes(data):
    for theme in ("late-night", "ember", "pure-black", "daylight", "sakura", "deep-sea"):
        assert change_settings(data, theme=theme)["settings"]["theme"] == theme


@pytest.mark.parametrize("wrong", [{"kind": "Mix"}, {"size": 4}, {"theme": "Late night"}])
def test_a_wrong_setting_saves_none_of_them(data, wrong):
    fields = {"kind": "typed", "size": 5, "practice": False, "reviews": False, "theme": "ember"}
    assert error_from(change_settings, data, **fields | wrong) == (
        "invalid",
        "This did not work, and it is not your fault. Close Study Coach and open it again.",
    )
    assert get_home(data, MODEL, DAY)["settings"] == SETTINGS


# Checking notes


def test_check_shows_what_is_in_new_notes_and_saves_nothing(data):
    text = "Some words first.\n" + make_notes(Cells=2, Atoms=3)
    assert check_notes(data, text, "biology.md") == {
        "topic": "Biology",
        "has_title": True,
        "has_intro": True,
        "parts": [{"name": "Cells", "facts": 2}, {"name": "Atoms", "facts": 3}],
        "replaces": None,
    }
    assert count_rows(data) == [0, 0, 0, 0, 0]


@pytest.mark.parametrize(
    "source, topic",
    [("photosynthesis.md", "photosynthesis"), ("week 1.2.txt", "week 1.2"), (None, "My notes")],
)
def test_the_topic_of_notes_without_a_heading(data, source, topic):
    text = "## Cells\nCells are small."
    found = check_notes(data, text, source)
    assert (found["topic"], found["has_title"]) == (topic, False)
    home = save(data, text, source)
    assert home["topics"][0]["name"] == topic
    assert home["topics"][0]["source"] == (source or "Pasted notes")


@pytest.mark.parametrize(
    "text, message",
    [
        ("", "There is no part yet. Each part starts with a line like this: ## Cells"),
        (
            "#Volcanoes\n##First part\nMagma is molten rock.",
            "Line 2: a space is missing after ##. Write it like this: ## First part",
        ),
        (
            "# A\n## Cells\nCells are small.\n\n  ##\u00a0Atoms ##\nAtoms are small.",
            "Line 5: a space is missing after ##. Write it like this: ## Atoms",
        ),
        (
            "##**1. Cells**\nCells are small.",
            "Line 1: a space is missing after ##. Write it like this: ## **1. Cells**",
        ),
        (
            "# A\n## Cells\n## Atoms\nAtoms are small.",
            'Line 2: there is no text under "Cells". '
            "Write some notes there, or remove the heading.",
        ),
        (
            "## Cells\nCells are small.\n## Pictures\n- A cell\n- Who knows that?",
            '"Pictures" has nothing that can be asked about. '
            "Write some facts there as sentences, or remove the heading.",
        ),
        (
            "## Cells\nCells are small.\n" + "ä" * 500_000,
            "The notes are too large. Use at most 1,000,000 bytes.",
        ),
    ],
    ids=["no part", "no space", "no space in one of two parts", "no space, bold",
         "part without text",
         "part without a fact", "too large"],
)
def test_notes_that_cannot_be_used(data, text, message):
    assert error_from(check_notes, data, text, None) == ("notes_invalid", message)
    assert error_from(save, data, text) == ("notes_invalid", message)
    assert count_rows(data) == [0, 0, 0, 0, 0]


@pytest.mark.parametrize(
    "before",
    ["---\n##draft\ntags: cells\n---\n", "```\n##this is code\n```\n", "###Smaller\n", "##\n"]
    + ["##------------\n", "##=====\n", "##! a comment\n"],
)
def test_this_is_not_a_part_without_a_space(data, before):
    found = check_notes(data, f"{before}# Biology\n## Cells\nCells are small.", None)
    assert (found["topic"], [part["name"] for part in found["parts"]]) == ("Biology", ["Cells"])


def test_a_comment_in_a_code_block_without_an_end_is_not_a_part(data):
    text = "# Biology\n## Cells\nCells are small.\n```\n##comment\nx = 1"
    assert [part["name"] for part in check_notes(data, text, None)["parts"]] == ["Cells"]


@pytest.mark.parametrize(
    "text, source, first_words",
    [
        ("# Biology", None, "There is no part yet."),
        ("##Cells\nCells are small.", None, "Line 1: a space is missing after ##."),
        ("## Cells\n```\ncode\n## Atoms\nAtoms are small.", None, "Line 2: the code block"),
        ("## " + "x" * 101 + "\nCells are small.", None, "Line 1: this heading has 101"),
        ("# " + "x" * 101 + "\n## Cells\nCells are small.", None, "Line 1: this heading has 101"),
        ("## Cells\nCells are small.", "x" * 101 + ".md", "There is no # heading, and the file"),
        ("".join(f"## {n}\nCells are small.\n" for n in range(51)), None, "There are 51 ##"),
        ("## Cells\nCells are small.\n## CELLS\nThey are.", None, "Lines 1 and 3 have the same"),
        ("## Cells\n\n## Atoms\nAtoms are small.", None, 'Line 1: there is no text under "Cells"'),
        ("## Cells\nWho knows that?", None, '"Cells" has nothing that can be asked about.'),
        ("x" * 1_000_001, None, "The notes are too large."),
    ],
)
def test_no_message_about_notes_has_a_word_of_the_terminal_version(
    data, text, source, first_words
):
    """All that parse_notes() can refuse, and what the window refuses itself."""
    code, message = error_from(check_notes, data, text, source)
    assert code == "notes_invalid"
    assert message.startswith(first_words)
    assert "categor" not in message.casefold()


def test_exactly_1000000_bytes_are_allowed(data):
    text = "## Cells\nCells are small.\n\n"
    home = save(data, text + "ä" * ((1_000_000 - len(text)) // 2))
    assert home["topics"][0]["parts"][0]["facts"] == 1


def test_large_notes_do_not_take_long(data):
    facts = "\n".join(f"- This is fact number {number}." for number in range(33_000))
    start = time.perf_counter()
    home = save(data, f"## Cells\n{facts}")
    assert home["topics"][0]["parts"][0]["facts"] == 33_000
    assert time.perf_counter() - start < 5  # it takes half a second


def test_half_an_emoji_is_left_out(data):
    """JSON can contain it, but SQLite cannot save it."""
    save(data, "# Bio\ud83clogy\n## Cells\nCells are\ud83c small.", "bio\ud83c.md")
    assert read(data, "SELECT name, source, notes FROM topics") == [
        ("Biology", "bio.md", "# Biology\n## Cells\nCells are small.")
    ]


def test_check_says_what_replacing_would_remove_and_restart(data):
    light, calvin, *_ = add_notes(data, Light=5, Calvin=5, Why=5)
    start_run(data, MODEL, DAY, light, "round")
    start_run(data, MODEL, DAY, calvin, "round")
    found = check_notes(data, "# BIOLOGY" + make_notes(LIGHT=4, Plants=4)[9:], None)
    assert found["replaces"] == {
        "topic_id": 1, "name": "Biology", "removed": ["Calvin", "Why"], "restarts": ["Light"]
    }


def test_only_an_open_run_with_changed_notes_starts_again(data):
    open_part_id, finished, _ = add_notes(data, Open=5, Finished=5, Untouched=5)
    start_run(data, MODEL, DAY, open_part_id, "round")
    finish_run(data, finished, "round", right=5)

    same = check_notes(data, make_notes(Untouched=5, Finished=5, Open=5), None)
    assert same["replaces"]["restarts"] == []
    changed = check_notes(data, make_notes(Open=6, Finished=6, Untouched=6), None)
    assert changed["replaces"] == {
        "topic_id": 1, "name": "Biology", "removed": [], "restarts": ["Open"]
    }


# Saving notes


def test_the_whole_text_is_kept_as_it_was_given(data):
    text = "# Biology\r\nAn intro.\r\n## Cells\r\n- Cells are small.\r\n\r\n- They have a core.\r\n"
    save(data, text)
    assert read(data, "SELECT notes FROM topics") == [(text,)]
    assert read(data, "SELECT notes FROM parts") == [("- Cells are small.\n\n- They have a core.",)]
    assert read(data, "SELECT position, text, failed FROM facts ORDER BY position") == [
        (0, "Cells are small.", 0), (1, "They have a core.", 0)
    ]


def test_the_same_notes_twice_change_nothing(data):
    save(data, make_notes(Cells=5))
    before = get_home(data, MODEL, DAY)
    for text in (make_notes(Cells=5), make_notes(Cells=7).replace("Biology", "BIOLOGY")):
        assert error_from(save, data, text) == (
            "topic_exists", "You already have notes for this topic."
        )
    assert get_home(data, MODEL, DAY) == before


def test_replace_without_such_a_topic_adds_it(data):
    home = save(data, make_notes(Cells=5), replace=True)
    assert [topic["name"] for topic in home["topics"]] == ["Biology"]


def test_replacing_notes_line_by_line_of_the_table(data):
    same, changed, _ = add_notes(data, Same=5, Changed=5, Gone=5)
    for part_id in (same, changed):
        finish_run(data, part_id, "round", right=5)
        finish_run(data, part_id, "review", right=2, today=DAY + timedelta(days=3))
        finish_run(data, part_id, "round", right=5)
        open_part(data, MODEL, part_id)
        write_all(data)
    [same_before] = read(data, "SELECT * FROM parts WHERE id = ?", same)
    questions = "SELECT * FROM questions JOIN facts ON facts.id = fact_id WHERE part_id = ?"
    questions_before = read(data, questions, same)
    assert len(questions_before) == 18

    text = make_notes(New=3, CHANGED=6, Same=5).replace("# Biology", "# BIOLOGY", 1)
    home = save(data, text, "new.md", replace=True)

    [topic] = home["topics"]
    assert (topic["id"], topic["name"], topic["source"]) == (1, "BIOLOGY", "new.md")
    assert read(data, "SELECT notes, name_key FROM topics") == [(text, "biology")]
    assert [part["name"] for part in topic["parts"]] == ["New", "CHANGED", "Same"]
    parts = parts_of(data)

    # Same name, same text: only its place in the order can change.
    [same_after] = read(data, "SELECT * FROM parts WHERE id = ?", same)
    assert same_before[2] == 0 and same_after[2] == 2
    assert same_after[3:] == same_before[3:]
    assert read(data, questions, same) == questions_before

    # Same name, other text: result, step and day stay. Facts, questions and runs are new.
    assert parts["CHANGED"] == {
        "id": changed, "name": "CHANGED", "facts": 6, "last_right": 5, "last_total": 5,
        "mastered": True, "comes_back_in": 3, "open_run": None,
    }
    assert read(data, "SELECT count(*) FROM rounds WHERE part_id = ?", changed) == [(0,)]
    assert read(data, questions, changed) == []

    # New: added. Gone: deleted with everything that belongs to it.
    assert parts["New"]["facts"] == 3 and parts["New"]["last_total"] is None
    assert read(data, "SELECT count(*) FROM facts") == [(3 + 6 + 5,)]


def test_an_open_run_goes_on_if_its_notes_are_the_same(data):
    part_id, _ = add_notes(data, Cells=5, Atoms=5)
    study = start_run(data, MODEL, DAY, part_id, "round")
    for _ in range(4):  # write, answer, next, write
        study = take_step(data, study)
    save(data, make_notes(Atoms=6, Cells=5), replace=True)
    assert get_study(data, MODEL) == study


def test_an_open_run_starts_again_if_its_notes_have_changed(data):
    [part_id] = add_notes(data, Cells=5)
    study = start_run(data, MODEL, DAY, part_id, "round")
    for _ in range(4):
        study = take_step(data, study)

    home = save(data, make_notes(Cells=6), replace=True)
    assert home["current_part"] == part_id
    assert home["topics"][0]["parts"][0]["open_run"] is None
    study = get_study(data, MODEL)
    assert (study["stage"], study["notes"]["missed"]) == ("notes", [])
    assert start_run(data, MODEL, DAY, part_id, "round")["run"]["marks"] == [None] * 6


def test_a_review_with_changed_notes_comes_back_at_once(data):
    [part_id] = add_notes(data, Cells=5)
    finish_run(data, part_id, "round", right=5)
    later = DAY + timedelta(days=3)
    start_run(data, MODEL, later, part_id, "review")
    home = save(data, make_notes(Cells=6), replace=True, today=later)
    [part] = home["topics"][0]["parts"]
    assert (part["comes_back_in"], part["open_run"]) == (0, None)
    assert get_study(data, MODEL)["stage"] == "none"


def test_removing_the_part_that_was_opened_last(data):
    _, gone = add_notes(data, Cells=5, Gone=5)
    start_run(data, MODEL, DAY, gone, "round")
    assert save(data, make_notes(Cells=5), replace=True)["current_part"] is None
    assert get_study(data, MODEL)["stage"] == "none"


# Deleting


def test_deleting_a_topic_deletes_everything_that_belongs_to_it(data):
    [part_id] = add_notes(data, Cells=5)
    finish_run(data, part_id, "round", right=5)
    save(data, "# Art\n## Colors\nPictures have colors.")
    home = delete_topic(data, MODEL, DAY, 1)
    assert home["current_part"] is None
    assert [topic["name"] for topic in home["topics"]] == ["Art"]
    assert count_rows(data) == [1, 1, 1, 0, 0]
    assert delete_topic(data, MODEL, DAY, 1) == home  # the same request again


def test_deleting_another_topic_keeps_the_open_run(data):
    [part_id] = add_notes(data, Cells=5)
    study = start_run(data, MODEL, DAY, part_id, "round")
    save(data, "# Art\n## Colors\nPictures have colors.")
    assert delete_topic(data, MODEL, DAY, 2)["current_part"] == part_id
    assert get_study(data, MODEL) == study


def test_a_number_is_never_used_twice(data):
    """A late click on something that was deleted must not hit something new."""
    [old_part] = add_notes(data, Cells=5)
    delete_topic(data, MODEL, DAY, 1)
    [new_part] = add_notes(data, Cells=5)
    assert new_part != old_part
    assert error_from(open_part, data, MODEL, old_part)[0] == "not_found"
