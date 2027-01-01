"""Topics, Progress, and the dialogs for notes and settings, in a real browser."""

import json
from datetime import timedelta
from pathlib import Path

import pytest
from playwright.sync_api import expect
from window_fakes import (
    DAY,
    MODEL,
    add_notes,
    button,
    dialog,
    finish_run,
    hold,
    let_go,
    make_notes,
    read,
    running_server,
    start_run,
    take_step,
    type_notes,
)

from window.topics import delete_topic, save_notes, save_settings

PROJECT = Path(__file__).parent.parent
SAMPLE = (PROJECT / "notes" / "sample.md").read_text(encoding="utf-8")
ALL_TABLES = ("topics", "parts", "facts", "rounds", "questions", "settings")


def dump(data):
    """Return everything that is saved, to see that nothing has changed."""
    return {table: read(data, f"SELECT * FROM {table}") for table in ALL_TABLES}


def title(page):
    return page.locator("h1")


def spoken(page):
    """The hidden element that a screen reader reads."""
    return page.locator("#spoken")


def write_notes(page, text):
    """Open the dialog and paste notes."""
    page.click("#main-button, #add-notes" if page.locator("#sample").count() else "#add-notes")
    type_notes(page, text)


def choose_file(page, name, content):
    file = {"name": name, "mimeType": "text/plain", "buffer": content}
    page.get_by_label("Choose a file").set_input_files(file)


def rows_of(page, selector):
    """Return the text of each row, with its pieces in one line."""
    return [" | ".join(row.split("\n")) for row in page.locator(selector).all_inner_texts()]


def add_five_states(data):
    """Add two topics. Their parts have every state that a part can have."""
    facts = {"Mastered": 10, "Today": 10, "Open": 10, "Failed": 10, "New": 3}
    mastered, today, is_open, failed, _ = add_notes(data, **facts)
    finish_run(data, mastered, "round", right=9)
    finish_run(data, today, "round", right=10, today=DAY - timedelta(days=3))
    finish_run(data, failed, "round", right=7)
    study = start_run(data, MODEL, DAY, is_open, "round")
    while study["run"]["position"] < 3:
        study = take_step(data, study)

    text = make_notes(Worse=10, Later=10).replace("# Biology", "# Physics")
    home = save_notes(data, MODEL, DAY, text, None, replace=False)
    worse, later = [part["id"] for part in home["topics"][-1]["parts"]]
    finish_run(data, worse, "round", right=2)
    finish_run(data, later, "round", right=10, today=DAY - timedelta(days=2))


# The first start


def test_the_first_steps_and_the_sample_notes_with_one_button(open_page, server):
    page = open_page()
    expect(title(page)).to_have_text("Study from your own notes")
    expect(page.locator("ol li")).to_have_count(3)
    expect(button(page, "Add my notes")).to_be_visible()

    button(page, "Try it with sample notes").dblclick()
    expect(title(page)).to_have_text("What do you want to study?")
    assert rows_of(page, ".part") == [
        "Light reactions | Not started",
        "Calvin cycle | Not started",
        "Why it matters | Not started",
    ]
    expect(button(page, "Start Light reactions")).to_be_focused()
    expect(page.locator("#toast")).to_have_text('"Photosynthesis" is added.')
    expect(spoken(page)).to_have_text('"Photosynthesis" is added.')
    assert read(server.data, "SELECT name, source FROM topics") == [
        ("Photosynthesis", "sample.md")
    ]


def test_the_first_screen_and_the_readme_say_the_same_about_a_round(open_page):
    """A short part has fewer than 10 questions, so "9 of 10" would be wrong there."""
    readme = (PROJECT / "README.md").read_text(encoding="utf-8")
    for_the_window = readme.partition("## Use the window")[2].partition("## The terminal")[0]
    page = open_page()
    expect(page.locator("ol li").last).to_contain_text("Get at least 90 % right")
    assert "at least 90 % right" in for_the_window
    for text in (page.locator("main").inner_text(), for_the_window):
        assert "9 of 10" not in text
    # No part has new questions for ever, so nobody promises them.
    assert "the next round starts from zero and asks in other words" in for_the_window
    assert "new questions" not in for_the_window


def test_progress_and_question_at_the_first_start(open_page):
    page = open_page()
    button(page, "Progress").click()
    expect(title(page)).to_have_text("Your progress")
    button(page, "Question").click()
    expect(title(page)).to_have_text("No question open")
    button(page, "To your topics").click()
    expect(title(page)).to_have_text("Study from your own notes")


def test_the_first_request_fails_and_works_later(open_page, server, expected_errors):
    with server.data.transaction() as connection:
        connection.execute("ALTER TABLE topics RENAME TO hidden")
    page = open_page()
    expect(title(page)).to_have_text("Your topics cannot be shown")
    expect(page.locator("main")).to_contain_text("This could not be saved.")
    with server.data.transaction() as connection:
        connection.execute("ALTER TABLE hidden RENAME TO topics")
    button(page, "Try again").click()
    expect(title(page)).to_have_text("Study from your own notes")
    expected_errors.append("500")


# Adding notes


def test_pasted_notes_are_shown_before_anything_is_saved(open_page, server):
    page = open_page()
    write_notes(page, "Some words first.\n" + make_notes(Cells=12, Plants=1))
    found = page.locator("#found")
    expect(found.get_by_role("heading")).to_have_text("Biology")
    expect(found.get_by_role("listitem")).to_have_text(["Cells: 12 facts", "Plants: 1 fact"])
    expect(found).to_contain_text(
        "Parts with fewer than 10 facts get shorter rounds: one question for each fact."
    )
    expect(found).to_contain_text("Text before the first ## is not used for questions.")
    expect(dialog(page).locator("#spoken")).to_have_text("Biology: 2 parts, 13 facts.")
    assert read(server.data, "SELECT * FROM topics") == []

    button(page, "Add this topic").dblclick()
    expect(dialog(page)).to_be_hidden()
    expect(button(page, "Start Cells")).to_be_focused()
    expect(page.locator(".card-head")).to_contain_text("Pasted notes")
    assert read(server.data, "SELECT name FROM topics") == [("Biology",)]


def test_notes_are_checked_by_themselves_after_the_last_key(open_page):
    """In real time. All the other tests skip the pause, see type_notes()."""
    page = open_page(real_time=True)
    button(page, "Add my notes").click()
    field = page.get_by_label("Or paste them here")
    field.press_sequentially("## Cells\n- Cells have a thin wall.")
    expect(page.locator("#found li")).to_have_text(["Cells: 1 fact"])


def test_no_hints_if_there_is_nothing_to_say(open_page):
    page = open_page()
    write_notes(page, make_notes(Cells=10))
    expect(page.locator("#found li")).to_have_text(["Cells: 10 facts"])
    expect(page.locator("#found p")).to_have_count(0)


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16"])
def test_a_file_is_read(open_page, encoding):
    page = open_page()
    button(page, "Add my notes").click()
    text = "## Größe\n- Ein Wal ist größer als ein Auto.\n"
    choose_file(page, "Große Tiere.md", text.encode(encoding))
    expect(page.locator("#found")).to_contain_text("Große Tiere")
    expect(page.locator("#found li")).to_have_text(["Größe: 1 fact"])
    expect(page.get_by_label("Or paste them here")).to_have_value(text)
    button(page, "Add this topic").click()
    expect(page.locator(".card-head")).to_contain_text("Große Tiere.md")


def test_text_that_is_pasted_over_a_file_does_not_come_from_it(open_page):
    page = open_page()
    button(page, "Add my notes").click()
    choose_file(page, "history.md", b"## Kings\n- This king had eight castles.")
    expect(page.locator("#found h3")).to_have_text("history")
    field = page.get_by_label("Or paste them here")
    field.press("Control+A")
    field.press("Control+C")
    field.press("Control+V")
    page.clock.run_for(500)
    expect(page.locator("#found h3")).to_have_text("My notes")
    expect(page.get_by_label("Choose a file")).to_have_value("")


def test_the_same_file_can_be_chosen_again_after_a_correction(open_page):
    """The browser says nothing about a file that is chosen already, so the page forgets it."""
    page = open_page()
    button(page, "Add my notes").click()
    file = page.get_by_label("Choose a file")
    choose_file(page, "notes.md", b"## Cells\n- Cells have a thin wall.")
    expect(page.locator("#found li")).to_have_text(["Cells: 1 fact"])
    with page.expect_file_chooser():
        file.click()
    expect(file).to_have_value("")


def test_notes_that_cannot_be_used_say_why_and_stay(open_page, server, expected_errors):
    page = open_page()
    write_notes(page, "# Only a topic")
    message = "There is no part yet. Each part starts with a line like this: ## Cells"
    expect(page.locator("#found")).to_have_text(message)
    expect(spoken(page)).to_have_text(message)
    expect(button(page, "Add this topic")).to_be_disabled()
    field = page.get_by_label("Or paste them here")
    expect(field).to_have_value("# Only a topic")

    field.press("End")
    field.press_sequentially("\n## Cells\n- Cells have a thin wall.")
    page.clock.run_for(500)
    expect(page.locator("#found li")).to_have_text(["Cells: 1 fact"])
    expect(button(page, "Add this topic")).to_be_enabled()

    # A file that is not text says why, and the field keeps the good notes.
    choose_file(page, "essay.docx", b"PK\x03\x04\xff\x00")
    expect(page.locator("#found")).to_have_text(
        "This is not UTF-8 or UTF-16 text. Save the notes as plain text in UTF-8."
    )
    expect(field).to_have_value("# Only a topic\n## Cells\n- Cells have a thin wall.")

    type_notes(page, "")
    expect(page.locator("#found")).to_have_text("The coach shows here what it found in your notes.")
    expect(button(page, "Add this topic")).to_be_disabled()
    assert read(server.data, "SELECT * FROM topics") == []
    expected_errors += ["400", "400"]


def test_a_part_without_a_space_is_shown_as_it_should_be(open_page, expected_errors):
    page = open_page()
    write_notes(page, "#Volcanoes\n##First <b>part</b>\nMagma is molten rock.")
    message = "Line 2: a space is missing after ##. Write it like this: ## First <b>part</b>"
    expect(page.locator("#found")).to_have_text(message)
    expect(spoken(page)).to_have_text(message)
    expect(button(page, "Add this topic")).to_be_disabled()
    expected_errors.append("400")


def test_without_a_title_the_box_says_why_the_topic_has_this_name(open_page):
    def reason(name):
        return f'The topic is called "{name}", because there is no title line like this: # Biology'

    page = open_page()
    facts = "".join(f"- This is fact number {number}.\n" for number in range(10))
    write_notes(page, f"#Volcanoes\n\n## Lava\n{facts}")  # not a title without the space
    expect(page.locator("#found h3")).to_have_text("My notes")
    expect(page.locator("#found p").first).to_have_text(reason("My notes"))
    type_notes(page, f"# My notes\n## Lava\n{facts}")  # the same name, and here it is a title
    expect(page.locator("#found li")).to_have_count(1)
    expect(page.locator("#found p")).to_have_count(0)
    choose_file(page, f"{NASTY}.md", f"## Lava\n{facts}".encode())
    expect(page.locator("#found p")).to_have_text([reason(NASTY)])


@pytest.mark.parametrize("width, height", [(1100, 800), (1084, 761)])
def test_what_was_found_can_be_read_without_scrolling(open_page, width, height):
    """The window has 1100 x 800, and its frame takes some of it."""
    page = open_page(width=width, height=height)
    button(page, "Add my notes").click()
    found = page.locator("#found")
    notes = make_notes(Cells=8, Plants=8)
    every_hint = "Some words first.\n" + notes.replace("# Biology", "")
    for text, hints in [(notes, 1), (every_hint, 3)]:
        type_notes(page, text)
        expect(found.locator("p")).to_have_count(hints)
        expect(found.locator("li")).to_have_count(2)
        expect(found).to_be_in_viewport(ratio=1)
        box, buttons = found.bounding_box(), page.locator(".dialog-buttons").bounding_box()
        assert box["y"] + box["height"] <= buttons["y"]
        for element in (page.locator(".dialog-body"), found.locator("ul")):
            assert element.evaluate("one => one.scrollHeight - one.clientHeight") == 0


def test_the_largest_notes_that_are_allowed(open_page, expected_errors):
    page = open_page()
    button(page, "Add my notes").click()

    def paste(text):
        # Playwright's fill() needs more than 30 seconds for so much text. A real paste does not.
        page.get_by_label("Or paste them here").evaluate(
            "(field, text) => { field.value = text; field.dispatchEvent(new Event('input')); }",
            text,
        )
        page.clock.run_for(500)

    text = make_notes(Cells=20_000)
    text += "\n\n" + "x" * (999_998 - len(text))  # too long for a fact
    paste(text)
    expect(page.locator("#found li")).to_have_text(["Cells: 20000 facts"], timeout=20_000)
    button(page, "Add this topic").click()
    expect(button(page, "Start Cells")).to_be_focused()

    button(page, "Add notes").click()
    message = "The notes are too large. Use at most 1,000,000 bytes."
    paste(text + "x")
    expect(page.locator("#found")).to_have_text(message, timeout=20_000)
    paste(make_notes(Cells=3))
    expect(page.locator("#found li")).to_have_text(["Cells: 3 facts"])
    paste(text * 4)  # with its frame more than 4,000,000 bytes, where the server stops reading
    expect(page.locator("#found")).to_have_text(message, timeout=20_000)
    expect(button(page, "Add this topic")).to_be_disabled()
    expected_errors += ["400", "413"]


def test_an_older_check_does_not_replace_a_newer_one(open_page):
    page = open_page()
    with hold(page, "api/notes/check") as waiting:
        write_notes(page, make_notes(Old=3))
    type_notes(page, make_notes(New=5))
    expect(page.locator("#found li")).to_have_text(["New: 5 facts"])
    let_go(page, waiting)
    expect(page.locator("#found li")).to_have_text(["New: 5 facts"])


def test_an_older_file_does_not_replace_a_newer_one(open_page):
    page = open_page()
    button(page, "Add my notes").click()
    with hold(page, "api/notes/read") as waiting:
        choose_file(page, "old.md", make_notes(Old=3).encode())
    choose_file(page, "new.md", make_notes(New=5).encode())
    expect(page.locator("#found li")).to_have_text(["New: 5 facts"])
    let_go(page, waiting)
    expect(page.get_by_label("Or paste them here")).to_have_value(make_notes(New=5))


@pytest.mark.parametrize("next_button", ["Progress", "Add my notes", None])
def test_a_closed_dialog_does_not_take_the_focus_back_late(open_page, next_button):
    """The browser tells the page a moment later that a dialog was closed, and much later if the
    computer is busy. By then, somebody who uses only the keyboard can be on the next button.
    """
    page = open_page()
    page.evaluate(
        """() => window.addEventListener("close", (event) => {
          if (!event.isTrusted) return;
          event.stopImmediatePropagation();
          window.tellNow = () => event.target.dispatchEvent(new Event("close"));
          document.body.classList.add("is-late");
        }, { capture: true })"""
    )
    button(page, "Settings").press("Enter")
    expect(button(page, "Done")).to_be_focused()
    page.keyboard.press("Escape")
    if next_button is not None:
        button(page, next_button).focus()
    expect(page.locator("body.is-late")).to_be_attached()
    page.evaluate("() => window.tellNow()")
    expect(button(page, next_button or "Settings")).to_be_focused()
    expect(page.locator("dialog h2")).to_have_count(0)  # what it has shown is gone


def test_notes_that_were_not_saved_are_still_there(open_page):
    page = open_page()
    text = make_notes(Cells=3)
    write_notes(page, text)
    page.keyboard.press("Escape")
    expect(dialog(page)).to_be_hidden()
    button(page, "Add my notes").click()
    expect(page.get_by_label("Or paste them here")).to_have_value(text)
    button(page, "Add this topic").click()
    expect(dialog(page)).to_be_hidden()
    page.click("#add-notes")
    expect(page.get_by_label("Or paste them here")).to_have_value("")


def test_a_full_disk_keeps_the_notes_and_the_button_works_again(
    open_page, server, expected_errors
):
    with server.data.transaction() as connection:
        connection.execute(
            "CREATE TRIGGER full BEFORE INSERT ON topics BEGIN SELECT RAISE(ABORT, 'full'); END"
        )
    page = open_page()
    text = make_notes(Cells=3)
    write_notes(page, text)
    expect(spoken(page)).to_have_text("Biology: 1 part, 3 facts.")  # nobody clicks before that
    button(page, "Add this topic").click()
    message = "This could not be saved. Your disk may be full. Make some room and try again."
    expect(page.locator(".dialog-error")).to_have_text(message)
    expect(spoken(page)).to_have_text(message)
    expect(button(page, "Add this topic")).to_be_focused()
    expect(page.get_by_label("Or paste them here")).to_have_value(text)

    with server.data.transaction() as connection:
        connection.execute("DROP TRIGGER full")
    button(page, "Add this topic").click()
    expect(button(page, "Start Cells")).to_be_focused()
    expected_errors.append("500")


# Replacing and deleting


def test_replacing_asks_first_and_cancel_changes_nothing(open_page, server, expected_errors):
    cells, *_ = add_notes(server.data, Cells=10, Plants=10, Algae=10)
    finish_run(server.data, cells, "round", right=10)
    start_run(server.data, MODEL, DAY, cells + 1, "round")
    before = dump(server.data)

    page = open_page()
    new_notes = make_notes(Cells=12, Plants=12, Fungi=12).replace("# Biology", "# BIOLOGY")
    write_notes(page, new_notes)
    expect(spoken(page)).to_have_text("BIOLOGY: 3 parts, 36 facts.")
    button(page, "Add this topic").click()
    question = page.get_by_role("dialog", name='Replace the notes for "Biology"?')
    expect(question).to_contain_text("Parts with the same name keep their progress.")
    expect(question).to_contain_text(
        "These parts are not in the new notes. They are removed together with their progress: "
        "Algae."
    )
    expect(question).to_contain_text(
        "An open round starts again, because its notes have changed: Plants."
    )
    expect(button(page, "Cancel")).to_be_focused()
    expect(spoken(page)).to_have_text('Replace the notes for "Biology"?')

    button(page, "Cancel").click()
    expect(page.get_by_label("Or paste them here")).to_have_value(new_notes)
    button(page, "Add this topic").click()
    expect(question).to_be_visible()
    page.keyboard.press("Escape")
    expect(dialog(page)).to_be_hidden()
    expect(button(page, "Add notes")).to_be_focused()
    assert dump(server.data) == before

    button(page, "Add notes").click()
    button(page, "Add this topic").click()
    button(page, "Replace the notes").click()
    expect(page.locator("#topic-name")).to_have_text("BIOLOGY")
    assert rows_of(page, ".part") == [
        "Cells | Mastered, back in 3 days",
        "Plants | Not started",
        "Fungi | Not started",
    ]
    expect(button(page, "Start Plants")).to_be_focused()
    expected_errors += ["409"] * 3


def test_replacing_without_losses_says_nothing_about_them(open_page, server, expected_errors):
    add_notes(server.data, Cells=3)
    page = open_page()
    write_notes(page, make_notes(Cells=3, Plants=3))
    button(page, "Add this topic").click()
    expect(dialog(page).locator("p:visible")).to_have_text(
        ["Parts with the same name keep their progress."]
    )
    expected_errors.append("409")


def test_deleting_asks_first_and_is_still_done_after_a_restart(open_page, server, tmp_path):
    cells, _ = add_notes(server.data, Cells=10, Plants=10)
    finish_run(server.data, cells, "round", right=10)
    save_notes(server.data, MODEL, DAY, "## Forces\n- A force has a direction.", "p.md", False)
    before = dump(server.data)

    page = open_page()
    button(page, "Delete this topic").click()
    question = page.get_by_role("dialog", name='Delete "Biology"?')
    expect(question).to_contain_text(
        "Its notes, questions and progress are removed from this computer. Your own file is not "
        "touched."
    )
    expect(button(page, "Keep it")).to_be_focused()
    button(page, "Keep it").click()
    expect(question).to_be_hidden()
    expect(button(page, "Delete this topic")).to_be_focused()
    assert dump(server.data) == before

    button(page, "Delete this topic").click()
    question.get_by_role("button", name="Delete this topic").click()
    expect(question).to_be_hidden()
    expect(page.locator("#toast")).to_have_text('"Biology" is deleted.')
    expect(page.locator(".topic")).to_have_count(1)
    expect(button(page, "Start Forces")).to_be_focused()

    with running_server(tmp_path) as restarted:
        page.goto(restarted.url)
        expect(page.locator(".topic b")).to_have_text(["p"])
        assert read(restarted.data, "SELECT count(*) FROM parts") == [(1,)]


def test_after_deleting_the_last_topic_the_first_steps_are_back(open_page, server):
    add_notes(server.data, Cells=3)
    page = open_page()
    button(page, "Delete this topic").click()
    dialog(page).get_by_role("button", name="Delete this topic").click()
    expect(title(page)).to_have_text("Study from your own notes")
    expect(button(page, "Add my notes")).to_be_focused()


# Topics and Progress


def test_every_state_of_a_part_on_topics(open_page, server):
    add_five_states(server.data)
    page = open_page()
    expect(page.locator(".topic[aria-pressed=true] b")).to_have_text("Physics")  # used last
    button(page, "Biology Review 2 of 5 mastered").click()
    assert rows_of(page, ".part") == [
        "Mastered | Mastered, back in 3 days",
        "Today | Comes back today",
        "Open | Question 4 of 10",
        "Failed | 7 of 10 last time",
        "New | Not started",
    ]
    bars = page.locator(".part .bar i")
    widths = [bar.evaluate("bar => bar.style.width") for bar in bars.all()]
    assert widths == ["90%", "100%", "30%", "70%", "0%"]
    expect(page.locator(".part .bar.done")).to_have_count(2)  # the yellow ones
    expect(page.locator(".card-head")).to_contain_text("2 of 5 mastered")
    expect(page.get_by_role("heading", name="1 topic to review today")).to_be_visible()
    expect(button(page, "Review Today")).to_be_visible()
    expect(page.locator(".topic b")).to_have_text(["Biology", "Physics"])

    page.locator(".topic", has_text="Physics").click()
    assert rows_of(page, ".part") == [
        "Worse | 2 of 10 last time",
        "Later | Mastered, back tomorrow",
    ]
    expect(button(page, "Continue with Worse")).to_be_visible()
    expect(page.locator(".topic", has_text="Physics")).to_be_focused()
    expect(page.locator(".topic[aria-pressed=true] b")).to_have_text("Physics")


def test_every_state_of_a_part_on_progress(open_page, server):
    add_five_states(server.data)
    page = open_page()
    button(page, "Progress").click()
    expect(title(page)).to_have_text("3 of 7 parts mastered")
    expect(button(page, "Progress")).to_be_focused()
    assert rows_of(page, ".part") == [
        "Mastered | 9 of 10",
        "Today | 10 of 10",
        "Open | New",
        "Failed | 7 of 10",
        "New | New",
        "Worse | 2 of 10",
        "Later | 10 of 10",
    ]
    assert rows_of(page, ".topic") == [
        "Worse | 2 of 10 | Physics",  # the weakest first
        "Failed | 7 of 10 | Biology",
        "Today | Today | Biology",  # the nearest day first
        "Later | tomorrow | Physics",
        "Mastered | in 3 days | Biology",
    ]


def read_bars(page):
    """Return the width of each bar, and what a screen reader says about it."""
    return page.locator(".part .bar").evaluate_all(
        "bars => bars.map(bar => [bar.firstElementChild.style.width, bar.ariaLabel])"
    )


def test_the_bar_of_an_open_round_shows_this_round(open_page, server):
    """And not the last one. Next to it stands the question of this round too."""
    save_settings(server.data, MODEL, DAY, "choice", 10, True, True, "late-night")
    new, tried, practice, review = add_notes(server.data, New=8, Tried=8, Practice=8, Review=8)
    finish_run(server.data, tried, "round", right=6)
    finish_run(server.data, practice, "round", right=4)
    finish_run(server.data, review, "round", right=8, today=DAY - timedelta(days=3))
    for part_id, type in [
        (new, "round"), (tried, "round"), (practice, "practice"), (review, "review")
    ]:
        study = start_run(server.data, MODEL, DAY, part_id, type)
        while study["run"]["position"] < 3:
            study = take_step(server.data, study, right=study["run"]["position"] < 2)
    page = open_page()
    assert rows_of(page, ".part") == [
        "New | Question 4 of 8",
        "Tried | Question 4 of 8",
        "Practice | Practice 4 of 4",
        "Review | Question 4 of 4",
    ]
    assert read_bars(page) == [
        ["25%", "This round: 2 of 8 right so far"],
        ["25%", "This round: 2 of 8 right so far"],
        ["50%", "Last result: 4 of 8 right"],  # a practice does not count
        ["100%", "Last result: 8 of 8 right"],  # the part is still mastered
    ]
    expect(
        button(page, "New Question 4 of 8 This round: 2 of 8 right so far")
    ).to_be_visible()

    button(page, "Progress").click()
    expect(title(page)).to_have_text("1 of 4 parts mastered")
    assert read_bars(page) == [
        ["0%", "No result yet"],
        ["75%", "Last result: 6 of 8 right"],
        ["50%", "Last result: 4 of 8 right"],
        ["100%", "Last result: 8 of 8 right"],
    ]


def test_an_open_run_comes_before_everything_else(open_page, server):
    """A review that has begun is not "back today" any more, it goes on."""
    [cells] = add_notes(server.data, Cells=10)
    finish_run(server.data, cells, "round", right=10, today=DAY - timedelta(days=3))
    start_run(server.data, MODEL, DAY, cells, "review")
    page = open_page()
    assert rows_of(page, ".part") == ["Cells | Question 1 of 4"]
    button(page, "Continue with Cells").click()
    expect(page.locator(".card-head")).to_have_text("Cells Review 1 of 4", use_inner_text=True)


def test_all_parts_are_mastered(open_page, server):
    first, second = add_notes(server.data, Cells=5, Plants=5)
    save_settings(server.data, MODEL, DAY, "mix", 5, True, True, "late-night")
    finish_run(server.data, first, "round", right=5)
    finish_run(server.data, second, "round", right=5, today=DAY - timedelta(days=1))
    page = open_page()
    expect(page.locator(".card")).to_contain_text(
        "All parts are mastered. The first one comes back in 2 days."
    )
    page.locator(".part", has_text="Cells").click()
    expect(page.locator("#toast")).to_have_text("Cells is mastered and comes back in 3 days.")
    expect(title(page)).to_have_text("What do you want to study?")


def test_reviews_off(open_page, server):
    add_five_states(server.data)
    save_settings(server.data, MODEL, DAY, "mix", 10, True, False, "late-night")
    page = open_page()
    button(page, "Biology 2 of 5 mastered").click()
    assert rows_of(page, ".part")[:2] == ["Mastered | Mastered", "Today | Mastered"]
    expect(page.get_by_role("heading", name="Your topics")).to_be_visible()
    page.locator(".part", has_text="Today").click()
    expect(page.locator("#toast")).to_have_text("Today is mastered.")
    button(page, "Progress").click()
    expect(page.locator("main")).to_contain_text(
        "Reviews are off. You can turn them on in the settings."
    )
    expect(page.locator(".topic")).to_have_count(2)


def test_a_new_day_while_the_window_is_open(open_page, server, calendar):
    [cells] = add_notes(server.data, Cells=10)
    finish_run(server.data, cells, "round", right=10)
    page = open_page()
    expect(page.locator(".part")).to_contain_text("Mastered, back in 3 days")
    calendar.day = DAY + timedelta(days=3)
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    expect(page.locator(".part")).to_contain_text("Comes back today")


def test_a_part_opens_the_question_screen(open_page, server):
    add_notes(server.data, Cells=3)
    page = open_page()
    button(page, "Start Cells").click()
    expect(title(page)).to_have_text("Cells")
    expect(page.locator("nav [aria-current=page]")).to_have_text("Question")
    expect(button(page, "Practice first")).to_be_focused()


def test_a_short_message_does_not_come_along_to_another_screen(open_page, server):
    page = open_page()
    toast = page.locator("#toast")
    for screen, heading in [("Progress", "0 of 3 parts mastered"), ("Question", "No question open")]:
        button(page, "Topics").click()
        button(page, "Try it with sample notes").click()
        expect(toast).to_be_visible()
        button(page, "Topics").click()  # it is there already, so nothing changes
        assert toast.is_visible()
        button(page, screen).click()
        # Not expect(...).to_be_hidden(), because it waits until the message goes away by itself.
        assert toast.is_hidden()
        expect(title(page)).to_have_text(heading)
        page.evaluate("async () => (await fetch('api/home')).text()")
        delete_topic(server.data, MODEL, DAY, read(server.data, "SELECT max(id) FROM topics")[0][0])
        page.reload()
        page.clock.run_for(500)  # otherwise, the next click is the second one of a double click


# Settings


def test_each_setting_is_saved_at_once_and_is_there_after_a_restart(open_page, server, tmp_path):
    page = open_page()
    button(page, "Settings").click()

    clicks = [
        ("Ember", {"theme": "ember"}),
        ("Type your answer", {"kind": "typed"}),
        ("15", {"size": 15}),
        ("Practice before a round", {"practice": False}),
        ("Bring mastered parts back", {"reviews": False}),
    ]
    saved = {"kind": "mix", "size": 10, "practice": True, "reviews": True, "theme": "late-night"}
    for label, change in clicks:
        saved |= change
        with page.expect_response("**/api/settings") as reply:
            dialog(page).get_by_label(label).click()
        assert reply.value.json()["settings"] == saved
    expect(page.locator("body")).to_have_css("--bg", "#1b1113")
    button(page, "Done").click()
    expect(button(page, "Settings")).to_be_focused()

    with running_server(tmp_path) as restarted:
        page.goto(restarted.url)
        expect(page.locator("html")).to_have_attribute("data-theme", "ember")
        button(page, "Settings").click()
        for label, _ in clicks[:3]:
            expect(dialog(page).get_by_label(label)).to_be_checked()
        for label, _ in clicks[3:]:
            expect(dialog(page).get_by_label(label)).not_to_be_checked()


def test_the_theme_changes_before_it_is_saved(open_page):
    page = open_page()
    button(page, "Settings").click()
    with hold(page, "api/settings") as waiting:
        dialog(page).get_by_label("Daylight").click()
    expect(page.locator("body")).to_have_css("--bg", "#ffffff")
    let_go(page, waiting)


def test_the_last_of_many_quick_clicks_is_saved(open_page, server):
    page = open_page()
    button(page, "Settings").click()
    sent = []
    page.on("request", lambda request: sent.append(json.loads(request.post_data)["size"]))
    with hold(page, "api/settings") as waiting:
        for size in ["5", "15", "10", "5"]:
            dialog(page).get_by_label(size, exact=True).click()
    # The others wait for the first one. Otherwise the program could save them in another order.
    assert sent == [5]
    with page.expect_response(
        lambda reply: reply.request.post_data == json.dumps(
            {"kind": "mix", "size": 5, "practice": True, "reviews": True, "theme": "late-night"},
            separators=(",", ":"),
        ) and len(sent) == 4
    ):
        waiting[0].continue_()
    assert sent == [5, 15, 10, 5]
    assert read(server.data, "SELECT size FROM settings") == [(5,)]
    expect(dialog(page).get_by_label("5", exact=True)).to_be_checked()


def test_a_setting_that_cannot_be_saved_goes_back(open_page, server, expected_errors):
    with server.data.transaction() as connection:
        connection.execute(
            "CREATE TRIGGER full BEFORE UPDATE ON settings BEGIN SELECT RAISE(ABORT, 'full'); END"
        )
    page = open_page()
    button(page, "Settings").click()
    dialog(page).get_by_label("Daylight").click()
    expect(page.locator(".dialog-error")).to_contain_text("This could not be saved.")
    expect(dialog(page).get_by_label("Late night")).to_be_checked()
    expect(page.locator("body")).to_have_css("--bg", "#12141f")
    expected_errors.append("500")


def test_no_reply_at_all(open_page, expected_errors):
    page = open_page()
    page.route("**/api/notes/save", lambda route: route.abort())
    button(page, "Try it with sample notes").click()
    expect(page.locator("#toast")).to_have_text(
        "Study Coach does not answer. Close the window and open it again. Your answers are saved."
    )
    expect(button(page, "Try it with sample notes")).to_be_focused()
    expected_errors.append("net::ERR_FAILED")


def test_the_settings_show_a_picture_of_each_theme(open_page):
    page = open_page()
    button(page, "Settings").click()
    for tile in page.locator(".tile canvas").all():
        expect(tile).to_have_js_property("width", 160)
    expect(page.locator(".themes label")).to_have_text(
        ["Late night", "Ember", "Pure black", "Daylight", "Sakura", "Deep sea"]
    )


# Keyboard, focus and a screen reader


def press_tab_until(page, element):
    """Press Tab until the element has the focus. Every button must be reached in this way."""
    for _ in range(60):
        if element.evaluate("element => element === document.activeElement"):
            return
        page.keyboard.press("Tab")
    pytest.fail(f"The Tab key does not reach {element}.")


def test_everything_works_with_the_keyboard_alone(open_page, server, expected_errors):
    page = open_page()
    expect(title(page)).to_be_visible()
    press_tab_until(page, button(page, "Add my notes"))
    page.keyboard.press("Enter")
    expect(page.get_by_label("Choose a file")).to_be_focused()
    page.keyboard.press("Tab")
    page.keyboard.insert_text(make_notes(Cells=3, Plants=3))
    page.clock.run_for(500)
    expect(button(page, "Add this topic")).to_be_enabled()
    press_tab_until(page, button(page, "Add this topic"))
    page.keyboard.press("Enter")
    expect(button(page, "Start Cells")).to_be_focused()

    press_tab_until(page, button(page, "Add notes"))
    page.keyboard.press("Enter")
    page.keyboard.press("Tab")
    page.keyboard.insert_text(make_notes(Cells=3))
    page.clock.run_for(500)
    expect(button(page, "Add this topic")).to_be_enabled()
    press_tab_until(page, button(page, "Add this topic"))
    page.keyboard.press("Enter")
    expect(button(page, "Cancel")).to_be_focused()
    page.keyboard.press("Shift+Tab")
    page.keyboard.press("Enter")
    expect(page.locator(".part")).to_have_count(1)
    expect(button(page, "Start Cells")).to_be_focused()

    press_tab_until(page, button(page, "Settings"))
    page.keyboard.press("Enter")
    press_tab_until(page, dialog(page).get_by_label("Late night"))
    with page.expect_response("**/api/settings"):
        page.keyboard.press("ArrowRight")
    expect(dialog(page).get_by_label("Ember")).to_be_focused()
    page.keyboard.press("Escape")
    expect(button(page, "Settings")).to_be_focused()

    press_tab_until(page, button(page, "Delete this topic"))
    page.keyboard.press("Space")
    expect(button(page, "Keep it")).to_be_focused()
    page.keyboard.press("Shift+Tab")
    page.keyboard.press("Space")
    expect(button(page, "Add my notes")).to_be_focused()
    assert read(server.data, "SELECT theme FROM settings") == [("ember",)]
    expected_errors.append("409")


def test_a_key_that_is_held_down_counts_once(open_page, server):
    add_notes(server.data, Cells=3)
    page = open_page()
    button(page, "Delete this topic").focus()
    for _ in range(5):
        page.keyboard.down("Enter")
    page.keyboard.up("Enter")
    expect(button(page, "Keep it")).to_be_focused()
    page.keyboard.press("Shift+Tab")
    page.keyboard.down("Enter")
    expect(button(page, "Add my notes")).to_be_focused()
    for _ in range(5):
        page.keyboard.down("Enter")
    expect(dialog(page)).to_be_hidden()


def test_a_click_next_to_the_dialog_closes_it(open_page):
    page = open_page()
    button(page, "Settings").click()
    page.mouse.click(5, 400)
    expect(dialog(page)).to_be_hidden()
    expect(button(page, "Settings")).to_be_focused()


@pytest.mark.parametrize("is_empty", [True, False])
def test_headings_are_in_order_without_a_jump(open_page, server, is_empty):
    if not is_empty:
        add_five_states(server.data)
    page = open_page()
    for screen in ["Topics", "Question", "Progress"]:
        button(page, screen).click()
        expect(button(page, screen)).to_have_attribute("aria-current", "page")
        levels = page.locator("main :is(h1, h2, h3)").evaluate_all(
            "headings => headings.map(heading => Number(heading.tagName[1]))"
        )
        assert levels[0] == 1 and levels.count(1) == 1
        assert all(next_one <= level + 1 for level, next_one in zip(levels, levels[1:]))


# Names from the notes


NASTY = '<img src=x onerror="document.title=1">&amp;'


def test_html_in_notes_is_shown_as_text(open_page, server, expected_errors):
    page = open_page()
    text = f"# {NASTY}\n## {NASTY}\n- <b>One</b> fact about cells.\n## B\n- Two facts about cells."
    write_notes(page, text)
    expect(page.locator("#found h3")).to_have_text(NASTY)
    expect(page.locator("#found li").first).to_have_text(f"{NASTY}: 1 fact")
    button(page, "Add this topic").click()
    expect(page.locator("#topic-name")).to_have_text(NASTY)
    expect(page.locator("#toast")).to_have_text(f'"{NASTY}" is added.')
    expect(page.locator("#main-button")).to_have_text(f"Start {NASTY}")

    with server.data.transaction() as connection:
        connection.execute("UPDATE topics SET source = ?", (NASTY,))
        connection.execute("UPDATE parts SET last_right = 1, last_total = 10")
    page.reload()
    expect(page.locator(".card-head")).to_contain_text(NASTY)
    button(page, "Progress").click()
    expect(page.locator(".topic b").first).to_have_text(NASTY)
    expect(page.locator(".progress h2").first).to_have_text(NASTY)
    button(page, "Topics").click()

    write_notes(page, f"# {NASTY}\n## B\n- Two facts about cells.")
    button(page, "Add this topic").click()
    expect(page.locator("#dialog-title")).to_have_text(f'Replace the notes for "{NASTY}"?')
    expect(dialog(page)).to_contain_text(f"together with their progress: {NASTY}.")
    page.keyboard.press("Escape")
    button(page, "Delete this topic").click()
    expect(page.locator("#dialog-title")).to_have_text(f'Delete "{NASTY}"?')
    expect(page.locator("img")).to_have_count(0)
    expect(page).to_have_title("Study Coach")
    expected_errors.append("409")


def test_nothing_scrolls_sideways_at_380_pixels(open_page, server, expected_errors):
    long, arabic = "W" * 100, "التمثيل الضوئي " * 6
    facts = "".join(f"- This is fact number {number}.\n" for number in range(10))
    text = f"# {long}\n## {long}\n{facts}## {arabic}\n{facts}"
    save_notes(server.data, MODEL, DAY, text, "f" * 200 + ".md", replace=False)
    add_five_states(server.data)
    with server.data.transaction() as connection:
        connection.execute("UPDATE parts SET last_right = 3, last_total = 10 WHERE id = 1")
    page = open_page(width=380, height=700)
    expect(page.locator("h1")).to_be_visible()

    def assert_fits():
        too_wide = page.evaluate(
            """() => [document.documentElement, ...document.querySelectorAll("body *")]
                .filter((element) => !element.matches("#scene, #spoken, #toast, input, bdi"))
                .filter((element) => element.scrollWidth > element.clientWidth + 1)
                .filter((element) => getComputedStyle(element).display !== "inline")
                .map((element) => element.outerHTML.slice(0, 100))"""
        )
        assert too_wide == []

    page.locator("#topic-1").click()
    assert_fits()
    button(page, "Progress").click()
    assert_fits()
    button(page, "Topics").click()
    button(page, "Settings").click()
    assert_fits()
    page.keyboard.press("Escape")
    button(page, "Delete this topic").click()
    assert_fits()
    page.keyboard.press("Escape")
    write_notes(page, f"# {long}\n## {arabic}\n{facts}")
    expect(page.locator("#found li")).to_have_count(1)
    assert_fits()
    button(page, "Add this topic").click()
    expect(button(page, "Cancel")).to_be_focused()
    assert_fits()
    expected_errors.append("409")


def test_the_main_buttons_stay_in_view_below_long_lists(open_page, server):
    parts = {f"Part{number}": 3 for number in range(50)}
    add_notes(server.data, **parts)
    for number in range(40):
        text = f"# Topic {number}\n## One\n- One fact about this."
        save_notes(server.data, MODEL, DAY, text, None, replace=False)
    page = open_page()
    expect(button(page, "Start Part0")).to_be_in_viewport(ratio=1)
    expect(button(page, "Add notes")).to_be_in_viewport(ratio=1)

    # Something that gets the focus with the Tab key is not below such a button.
    page.locator(".part").first.focus()
    for number in range(1, 15):
        page.keyboard.press("Tab")
        part = page.locator(".part").nth(number)
        expect(part).to_be_focused()
        box, other = part.bounding_box(), page.locator("#main-button").bounding_box()
        assert box["y"] + box["height"] <= other["y"]
