"""The Question screen in a real browser: a whole run, and everything about the model."""

import json
from datetime import timedelta

import pytest
from playwright.sync_api import expect
from test_window_qa_topics import contrast, count_colors, lay_over
from window_fakes import (
    DAY,
    MODEL,
    THEMES,
    TYPED_RIGHT,
    FakeModel,
    add_notes,
    button,
    dialog,
    finish_run,
    hold,
    let_go,
    let_the_page_work,
    make_notes,
    read,
    running_server,
    save_grade,
    start_run,
    take_step,
    write_all,
)

from coach.errors import ModelError
from window.study import answer_question, change_grade, next_question, open_part, undo_answer
from window.topics import delete_topic, save_notes, save_settings

SIZE = 3_324_162_340  # bytes of the model
WRITING = "The coach is writing your question. The first one can take a minute."
READING = "The coach is reading your answer."


@pytest.fixture
def model():
    return FakeModel()


@pytest.fixture
def server(tmp_path, calendar, model):
    """The worker does one thing with server.worker.step(), or everything after start()."""
    with running_server(tmp_path, model=model) as server:
        yield server


def add_parts(server, kind="choice", size=5, practice=False, **parts):
    """Choose the settings and add the notes. Return the ids of the parts."""
    save_settings(server.data, MODEL, DAY, kind, size, practice, True, "late-night")
    return add_notes(server.data, **(parts or {"Cells": size}))


def go_to(server, part_id, position, right=0, type="round", today=DAY):
    """Start a run and answer until this place. The first `right` answers are right."""
    study = start_run(server.data, MODEL, today, part_id, type)
    while study["run"]["position"] < position:
        study = take_step(server.data, study, today, right=study["run"]["position"] < right)
    write_all(server.data)


def main(page):
    return page.get_by_role("main")


def question(page):
    return page.locator("#question")


def option(page, text):
    """A button: "right", "wrong 1", "wrong 2" or "wrong 3". The letters are not always the same."""
    return page.locator("button.option", has_text=text)


def field(page):
    return page.get_by_label("Answer in your own words")


def place(page):
    """The text at the top right of the card, such as "Question 1 of 5"."""
    return page.locator(".card-head span")


def spoken(page):
    return page.locator("#spoken")


def toast(page):
    return page.locator("#toast")


def notice(page):
    return page.locator(".model-notice")


def ask_again(page, path="api/study", pause=500):
    """Skip the pause until the page asks the program again, and wait until it has the reply.

    The clock of the page also runs by itself. So on a busy computer the page has asked already, and
    if nothing is missing any more, it never asks again. Waiting for its next request would be wrong.
    """
    wait_for_replies(page, path)  # to what the page has asked by itself
    page.clock.run_for(pause)
    wait_for_replies(page, path)


def wait_for_replies(page, path="api/study"):
    """Send a request like the page does. It sends them in order, so ours gets the last reply."""
    page.evaluate(
        """async (path) => {
            const { sendInOrder } = await import(new URL("requests.js", location.href).href);
            await sendInOrder(path);
        }""",
        path,
    )
    let_the_page_work(page)


def wait_for(page, element):
    """Skip the pauses until the coach is done and the element is there."""
    for _ in range(200):
        if element.is_visible():
            return
        page.clock.run_for(500)
    expect(element).to_be_visible()


def give_answer(page, right=True):
    """Answer the question on the screen and wait for its grade."""
    text = "right" if right else "wrong 2"
    wait_for(page, question(page))
    if field(page).count():
        field(page).fill(text)
        button(page, "Check my answer").click()
    else:
        option(page, text).click()
    wait_for(page, page.locator("#change-grade, #misclick"))


def saved_answers(server):
    return read(server.data, "SELECT given, correct FROM questions WHERE given IS NOT NULL")


# A whole run


def test_from_the_first_start_to_a_mastered_part(open_page, server):
    server.worker.start()
    page = open_page()
    button(page, "Try it with sample notes").click()
    button(page, "Start Light reactions").click()
    expect(page.get_by_role("heading", name="Your notes")).to_be_visible()
    expect(page.locator(".points li")).to_have_count(11)
    expect(main(page)).to_contain_text("Practice is 4 questions and does not count. "
                                       "The round has 10 questions. 9 right means mastered.")

    button(page, "Practice first").click()
    for number in range(1, 5):
        expect(place(page)).to_have_text(f"Practice {number} of 4, does not count")
        give_answer(page, right=False)
        button(page, "Next question" if number < 4 else "Start the round").click()
    expect(toast(page)).to_have_text("Now it counts.")

    for number in range(1, 11):
        expect(place(page)).to_have_text(f"Question {number} of 10")
        assert field(page).count() == (number > 5), "first choices, then typed answers"
        give_answer(page, right=number != 3)
        button(page, "Next question" if number < 10 else "See the result").click()

    expect(page.locator(".big")).to_have_text("9 of 10")
    expect(page.get_by_role("heading", name="Mastered")).to_be_visible()
    expect(main(page)).to_contain_text("It comes back in 3 days, with 4 questions.")
    expect(main(page)).to_contain_text("One to remember")
    expect(page.locator(".missed li")).to_have_count(1)
    expect(button(page, "Next: Calvin cycle")).to_be_focused()
    button(page, "Back to topics").click()
    expect(page.locator(".part").first).to_contain_text("Mastered, back in 3 days")
    expect(button(page, "Start Calvin cycle")).to_be_focused()


def test_8_of_10_is_not_enough_and_the_next_round_starts_from_zero(open_page, server):
    [cells] = add_parts(server, size=10, practice=True)
    go_to(server, cells, position=9, right=8)
    page = open_page()
    button(page, "Continue with Cells").click()
    expect(page.get_by_role("img", name="Question 10 of 10, 8 right, 1 wrong")).to_be_visible()
    option(page, "wrong 1").click()
    button(page, "See the result").click()
    expect(page.locator(".big")).to_have_text("8 of 10")
    expect(page.get_by_role("heading", name="Not yet")).to_be_visible()
    expect(main(page)).to_contain_text("You need 9. The next round starts from zero and asks in "
                                       "other words, so this one does not hold you back.")
    expect(main(page)).to_contain_text("Go over these 2")

    # The result stays when the window gets the focus, although the program does not know it.
    with page.expect_response("**/api/study"):
        page.evaluate("window.dispatchEvent(new Event('focus'))")
    let_the_page_work(page)
    expect(page.locator(".big")).to_have_text("8 of 10")

    button(page, "Explain and try again").click()
    expect(page.locator("h2")).to_have_text(["What went wrong", "Your notes"])
    for missed, number, picked in zip(page.locator(".missed li").all(), [9, 10], [2, 1]):
        expect(missed.locator("p")).to_have_text([
            f"Question 1 about Cells fact number {number}?",
            f"Your answer: wrong {picked}",
            f"Reason {picked}.",
            "Right answer: right",
            f"Cells fact number {number}",
        ])
    expect(button(page, "Practice first")).to_have_count(0)  # although it is on
    button(page, "Start a fresh round").click()
    marks = page.get_by_role("img", name="Question 1 of 10, 0 right, 0 wrong")
    expect(marks).to_be_visible()


def test_what_went_wrong_shows_each_answer_and_why_it_was_not_right(open_page, server):
    [cells] = add_parts(server, kind="mix", size=5)
    data = server.data
    start_run(data, MODEL, DAY, cells, "round")
    write_all(data)
    rows = read(data, "SELECT id FROM questions WHERE round_id = 1 ORDER BY position")
    ids = [id for [id] in rows]
    answer_question(data, MODEL, ids[0], option=2)
    next_question(data, MODEL, DAY, ids[0])
    answer_question(data, MODEL, ids[1], dont_know=True)
    next_question(data, MODEL, DAY, ids[1])
    answer_question(data, MODEL, ids[2], option=3)
    next_question(data, MODEL, DAY, ids[2])
    answer_question(data, MODEL, ids[3], text="one <b>line</b>\nand one more")
    save_grade(data, ids[3], False, "There is <b>no</b> second line.")
    next_question(data, MODEL, DAY, ids[3])
    answer_question(data, MODEL, ids[4], text=TYPED_RIGHT)
    save_grade(data, ids[4], True, "Your notes say it like this.")

    page = open_page()
    button(page, "Continue with Cells").click()
    button(page, "Count it as wrong").click()  # the coach has nothing to say against it
    expect(page.locator(".verdict")).to_contain_text("Not correct")
    button(page, "See the result").click()
    expect(page.locator(".big")).to_have_text("1 of 5")

    def question_about(number):
        return f"Question 1 about Cells fact number {number}?"

    def texts():
        return [one.locator("p").all_inner_texts() for one in page.locator(".missed li").all()]

    # The result has only what is right.
    assert texts() == [
        [question_about(number), "right", f"Cells fact number {number}"] for number in (1, 2, 4, 5)
    ]
    button(page, "Explain and try again").click()
    expect(page.locator("h2")).to_have_text(["What went wrong", "Your notes"])
    answer = "Right answer: right"
    assert texts() == [
        [question_about(1), "Your answer: wrong 2", "Reason 2.", answer, "Cells fact number 1"],
        [question_about(2), "right", "Cells fact number 2"],
        [question_about(4), "Your answer: one <b>line</b>\nand one more",
         "There is <b>no</b> second line.", answer, "Cells fact number 4"],
        [question_about(5), f"Your answer: {TYPED_RIGHT}", answer, "Cells fact number 5"],
    ]


def test_an_answer_that_is_the_sentence_from_the_notes_is_shown_once(open_page, server):
    """Case and punctuation do not matter. What the coach says about an answer always stays."""
    [cells] = add_parts(server, kind="mix", size=5, Cells=2)
    data = server.data
    start_run(data, MODEL, DAY, cells, "round")
    write_all(data)
    sentences = ["Most volcanoes form at the edges.", "Magma is molten rock."]
    with data.transaction() as connection:
        for position, sentence in enumerate(sentences):
            answer = sentence.lower().removesuffix(".")
            options = [{"text": "In the middle", "why": "Few do."}, {"text": answer, "why": None},
                       {"text": "In the sea", "why": "Some do."}, {"text": "No", "why": "Yes."}]
            connection.execute("UPDATE facts SET text = ? WHERE position = ?", (sentence, position))
            connection.execute(
                "UPDATE questions SET question = 'What is true?', answer = ? WHERE position = ?",
                (answer, position),
            )
            connection.execute(
                "UPDATE questions SET options = ? WHERE position = ? AND kind = 'choice'",
                (json.dumps(options), position),
            )

    def count(text):
        return main(page).inner_text().casefold().count(text.casefold().removesuffix("."))

    page = open_page()
    button(page, "Continue with Cells").click()
    for answer in ["In the middle", "I don't know", "most volcanoes"]:
        page.clock.run_for(500)  # otherwise, this can be the second click of a double click
        page.locator("button.option, #dont-know", has_text=answer).click()
        expect(page.locator(".option.right")).to_have_text(
            "✓ most volcanoes form at the edges From your notes", use_inner_text=True
        )
        assert count(sentences[0]) == 1, answer
        expect(page.locator(".option.wrong")).to_have_count(1 if answer == "In the middle" else 0)
        button(page, "That was a misclick").click()
        expect(page.locator(".option.right")).to_have_count(0)
    page.clock.run_for(500)
    option(page, "In the sea").click()
    button(page, "Next question").click()

    field(page).fill("wrong")
    button(page, "Check my answer").click()
    expect(page.locator(".waiting")).to_be_visible()
    [[typed]] = read(data, "SELECT id FROM questions WHERE kind = 'typed' AND round_id = 1")
    save_grade(data, typed, False, "No: magma is molten rock.")
    ask_again(page)
    expect(page.locator(".verdict")).to_have_text(
        "Not correct From your notes Magma is molten rock. No: magma is molten rock.",
        use_inner_text=True,
    )
    button(page, "See the result").click()
    missed = page.locator(".missed li")
    for place_, sentence in zip([0, 1], sentences):
        expect(missed.nth(place_).locator("p")).to_have_text(["What is true?", sentence])
    button(page, "Explain and try again").click()
    expect(missed.first.locator("p")).to_have_text([
        "What is true?", "Your answer: In the sea", "Some do.", f"Right answer: {sentences[0]}"
    ])
    expect(missed.last.locator("p")).to_have_text([
        "What is true?", "Your answer: wrong", "No: magma is molten rock.",
        f"Right answer: {sentences[1]}",
    ])


def test_reviews_with_every_result(open_page, server):
    parts = {"Cells": 4, "Plants": 4, "Fungi": 4}
    ids = add_parts(server, **parts)
    for part_id in ids:
        finish_run(server.data, part_id, "round", right=4, today=DAY - timedelta(days=3))
    server.worker.start()
    page = open_page()

    # The screen goes on with a review if nothing is open.
    button(page, "Question").click()
    expect(main(page)).to_contain_text("The coach would go on with Cells in Biology.")
    button(page, "Go on").click()
    for number in range(1, 5):
        expect(place(page)).to_have_text(f"Review {number} of 4")
        give_answer(page)
        button(page, "Next question" if number < 4 else "See the result").click()
    expect(page.locator(".score")).to_have_text(
        "4 of 4 You still know it It comes back in 7 days, with 4 questions.", use_inner_text=True
    )

    button(page, "Next: Plants").click()  # its review starts at once too
    expect(place(page)).to_have_text("Review 1 of 4")
    for part_id, name, right, words in [
        (ids[1], "Plants", 3, "3 of 4 You still know it It comes back in 3 days, with 4 questions."),
        (ids[2], "Fungi", 2, "2 of 4 Some of it is gone This part goes back to learning. One good "
                             "round, and it is mastered again."),
    ]:
        go_to(server, part_id, position=3, right=right, type="review")
        button(page, "Topics").click()
        button(page, f"Continue with {name}").click()
        give_answer(page, right=right > 3)
        button(page, "See the result").click()
        expect(page.locator(".score")).to_have_text(words, use_inner_text=True)
    button(page, "Explain and try again").click()
    expect(page.locator("h2")).to_have_text(["What went wrong", "Your notes"])


# One question


def test_a_choice_with_a_wrong_answer_a_misclick_and_i_dont_know(open_page, server):
    [cells] = add_parts(server)
    go_to(server, cells, position=0)
    page = open_page()
    button(page, "Continue with Cells").click()
    expect(button(page, "A wrong 1")).to_be_visible()
    expect(page.locator(".option")).to_have_text(["Awrong 1", "Bright", "Cwrong 2", "Dwrong 3"])
    expect(main(page)).not_to_contain_text("From your notes")
    expect(question(page)).to_be_focused()

    option(page, "wrong 2").click()
    expect(page.locator(".option.right")).to_have_text("✓right")
    expect(page.locator(".option.wrong")).to_contain_text("wrong 2 (your answer)Reason 2.")
    expect(page.locator(".option small")).to_have_count(1)  # no reason for the others
    expect(page.locator(".proof")).to_contain_text("From your notes")
    expect(page.locator(".proof p")).to_have_text("Cells fact number 1")
    expect(page.locator(".marks .wrong")).to_have_count(1)
    expect(button(page, "Next question")).to_be_focused()

    button(page, "That was a misclick").click()
    expect(button(page, "C wrong 2")).to_be_enabled()
    expect(question(page)).to_be_focused()
    expect(toast(page)).to_have_text("Taken back. Answer again.")
    expect(page.locator(".marks .wrong")).to_have_count(0)
    assert saved_answers(server) == []

    button(page, "I don't know").click()
    expect(page.locator(".verdict h3").first).to_have_text("Here is the answer")
    expect(page.locator(".verdict p")).to_have_text(["right", "Cells fact number 1"])
    expect(page.locator(".option.right")).to_be_visible()
    expect(page.locator(".option.wrong")).to_have_count(0)
    button(page, "That was a misclick").click()
    option(page, "right").click()
    expect(page.locator(".marks .right")).to_have_count(1)
    assert saved_answers(server) == [("1", 1)]


def test_a_typed_answer_its_grade_and_changing_it(open_page, server, expected_errors):
    [cells] = add_parts(server, kind="typed")
    go_to(server, cells, position=0)
    page = open_page()
    button(page, "Continue with Cells").click()
    expect(field(page)).to_be_focused()

    for text, message in [("  ", 'Write something first, or choose "I don\'t know".'),
                          ("x" * 2001, "That is too long. Use at most 2,000 characters.")]:
        field(page).fill(text)
        page.clock.run_for(500)  # otherwise, this is the second click of a double click
        button(page, "Check my answer").click()
        expect(toast(page)).to_have_text(message)
        expect(field(page)).to_have_value(text)
        expect(field(page)).to_be_focused()
        expected_errors.append("400")

    field(page).fill("")
    field(page).press_sequentially("one")
    field(page).press("Shift+Enter")
    field(page).press_sequentially("two")
    field(page).press("Enter")
    expect(page.locator(".written")).to_have_text("one\ntwo", use_inner_text=True)
    expect(page.locator(".waiting")).to_have_text(READING)
    server.worker.step()
    ask_again(page)
    verdict = page.locator(".verdict")
    expect(verdict).to_have_text("Not correct right From your notes Cells fact number 1 "
                                 "Your notes say it like this.", use_inner_text=True)
    expect(button(page, "Next question")).to_be_focused()

    button(page, "I was right, change the grade").click()
    expect(verdict).to_have_text("Correct From your notes Cells fact number 1", use_inner_text=True)
    expect(page.locator(".marks .right")).to_have_count(1)
    expect(button(page, "Next question")).to_be_focused()
    button(page, "Count it as wrong").click()
    expect(page.locator(".marks .wrong")).to_have_count(1)
    assert saved_answers(server) == [("one\ntwo", 0)]

    button(page, "Next question").click()
    button(page, "I don't know").click()
    expect(verdict).to_contain_text("Here is the answer")
    expect(page.locator("#change-grade, #misclick")).to_have_count(0)


def test_every_start_goes_on_at_the_same_question(open_page, server, tmp_path, model):
    [cells] = add_parts(server, kind="mix")
    go_to(server, cells, position=2, right=1)
    page = open_page()

    def go_on_in(another_server):
        """Stop, and open the window again. It must show the same."""
        before = main(page).inner_text()
        button(page, "Stop").click()
        expect(toast(page)).to_have_text("Saved. The Question tab goes on right here.")
        expect(page.locator(".part")).to_contain_text("Question")
        button(page, "Question").click()
        expect(main(page)).to_have_text(before, use_inner_text=True)
        page.goto(another_server.url)
        button(page, "Continue with Cells").click()
        expect(main(page)).to_have_text(before, use_inner_text=True)

    button(page, "Continue with Cells").click()
    expect(question(page)).to_be_visible()
    with running_server(tmp_path) as second, running_server(tmp_path, model=model) as third:
        go_on_in(second)  # before the answer
        option(page, "right").click()
        expect(button(page, "Next question")).to_be_visible()
        go_on_in(third)  # with its grade
        button(page, "Next question").click()
        field(page).fill(TYPED_RIGHT)
        button(page, "Check my answer").click()
        expect(page.locator(".waiting")).to_have_text(READING)
        go_on_in(second)  # while the coach reads it
        third.worker.step()
        wait_for(page, page.locator(".verdict.right"))


# Impatient clicks and keys


def second_click(page, element):
    """The second click of a double click, on something that the first one has brought up."""
    box = element.bounding_box()
    page.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    page.mouse.down(click_count=2)
    page.mouse.up(click_count=2)
    page.evaluate("async () => (await fetch('api/home')).text()")  # earlier requests are done


def test_a_double_click_counts_once(open_page, server):
    [cells] = add_parts(server, size=5)
    open_part(server.data, MODEL, cells)
    write_all(server.data)
    page = open_page()
    button(page, "Start Cells").click()

    button(page, "Start the round").dblclick()
    expect(question(page)).to_be_visible()
    second_click(page, option(page, "right"))
    assert saved_answers(server) == []
    assert read(server.data, "SELECT type, position FROM rounds") == [("round", 0)]

    option(page, "wrong 1").dblclick()
    expect(button(page, "Next question")).to_be_visible()
    second_click(page, button(page, "Next question"))
    second_click(page, button(page, "That was a misclick"))
    assert saved_answers(server) == [("0", 0)]
    assert read(server.data, "SELECT position FROM rounds") == [(0,)]

    button(page, "Next question").dblclick()
    expect(place(page)).to_have_text("Question 2 of 5")
    second_click(page, page.locator(".option").first)
    assert saved_answers(server) == [("0", 0)]
    assert read(server.data, "SELECT position FROM rounds") == [(1,)]


def test_a_key_that_is_held_down_counts_once(open_page, server):
    [cells] = add_parts(server, kind="mix", size=5)
    open_part(server.data, MODEL, cells)
    write_all(server.data)
    page = open_page()

    def hold_down(key):
        for _ in range(6):
            page.keyboard.down(key)
            let_the_page_work(page)
        page.evaluate("async () => (await fetch('api/home')).text()")
        page.keyboard.up(key)

    button(page, "Start Cells").click()
    button(page, "Start the round").focus()
    hold_down("Enter")
    expect(question(page)).to_be_focused()
    assert saved_answers(server) == []
    hold_down("a")
    expect(button(page, "Next question")).to_be_focused()
    assert saved_answers(server) == [("0", 0)]
    hold_down("Enter")
    expect(place(page)).to_have_text("Question 2 of 5")
    assert saved_answers(server) == [("0", 0)]

    go_to(server, cells, position=3)  # the first typed question
    page.reload()
    button(page, "Continue with Cells").focus()
    hold_down("Enter")
    expect(field(page)).to_have_value("")
    field(page).fill(TYPED_RIGHT)
    hold_down("Enter")
    expect(page.locator(".waiting")).to_have_text(READING)
    page.keyboard.down("Enter")
    server.worker.step()
    ask_again(page)
    for _ in range(5):
        page.keyboard.down("Enter")
    expect(page.locator(".verdict")).to_contain_text("Correct")
    assert read(server.data, "SELECT position FROM rounds") == [(3,)]


# The keyboard, the focus and a screen reader


def listen(page):
    """Return a function that returns what a screen reader has read since the last call."""
    page.evaluate(
        """() => {
            window.heard = [];
            const spoken = document.getElementById("spoken");
            new MutationObserver(() => heard.push(spoken.textContent))
                .observe(spoken, { childList: true });
        }"""
    )

    def heard():
        page.clock.run_for(100)  # the pause of speak()
        return page.evaluate("() => heard.splice(0)")

    return heard


def test_a_round_with_the_keyboard_alone_and_what_is_read_out(open_page, server):
    add_parts(server, kind="mix", size=5, practice=True, Cells=2)
    page = open_page()
    heard = listen(page)
    button(page, "Start Cells").focus()
    page.keyboard.press("Enter")
    expect(button(page, "Practice first")).to_be_focused()
    page.keyboard.press("Tab")
    page.keyboard.press("Enter")

    # Nothing is written yet. This is said once, however often the page asks.
    expect(page.locator(".waiting")).to_have_text(WRITING)
    expect(main(page)).to_be_focused()
    for _ in range(3):
        ask_again(page)
    assert heard() == [WRITING]
    server.worker.step()
    ask_again(page)
    expect(question(page)).to_be_focused()
    assert heard() == ["The question is ready."]

    page.keyboard.press("2")
    expect(button(page, "Next question")).to_be_focused()
    assert heard() == ["Not correct. The right answer is: right"]
    page.keyboard.press("Tab")
    page.keyboard.press("Enter")
    expect(question(page)).to_be_focused()
    assert heard() == ["Taken back. Answer again."]
    page.keyboard.press("A")
    expect(button(page, "Next question")).to_be_focused()
    assert heard() == ["Correct."]

    server.worker.step()
    page.keyboard.press("Enter")
    expect(field(page)).to_be_focused()
    expect(field(page)).to_have_accessible_description("Question 1 about Cells fact number 2?")
    assert heard() == []  # the field is read, with the question
    page.keyboard.type("1 wrong answer")  # here "1" and "a" are letters
    page.keyboard.press("Enter")
    expect(page.locator(".waiting")).to_have_text(READING)
    assert heard() == [READING]
    server.worker.step()
    ask_again(page)
    expect(button(page, "See the result")).to_be_focused()
    assert heard() == ["Not correct. The right answer is: right"]
    page.keyboard.press("Tab")
    page.keyboard.press("Enter")
    expect(button(page, "See the result")).to_be_focused()
    assert heard() == ["Correct."]

    page.keyboard.press("Enter")
    expect(button(page, "Back to topics")).to_be_focused()
    assert heard() == ["2 of 2. Mastered. It comes back in 3 days, with 4 questions."]


def shows_its_focus(page):
    """Say if the element with the focus looks different because of it."""
    return page.evaluate(
        """() => {
            const one = document.activeElement;
            // The radio button of a theme cannot be seen. The picture next to it has the frame.
            const shown = one.matches(".themes input") ? one.nextElementSibling : one;
            const { outlineStyle, outlineWidth, boxShadow } = getComputedStyle(shown);
            const isMarked = one.matches("textarea") && boxShadow !== "none";
            return isMarked || (outlineStyle !== "none" && outlineWidth !== "0px");
        }"""
    )


def test_an_answer_that_was_learned_by_heart_is_right_at_once(open_page, server):
    [cells] = add_parts(server, kind="typed")
    go_to(server, cells, position=0)
    page = open_page()
    heard = listen(page)
    button(page, "Continue with Cells").click()
    expect(field(page)).to_be_focused()
    heard()
    page.keyboard.type("cells fact number 1.")
    page.keyboard.press("Enter")  # the worker stands still, so nobody else gives a grade
    expect(page.locator(".verdict")).to_have_text("Correct From your notes Cells fact number 1",
                                                  use_inner_text=True)
    expect(button(page, "Next question")).to_be_focused()
    assert heard() == ["Correct."]


def test_only_what_can_be_clicked_or_typed_into_shows_its_focus(open_page, server):
    """The program puts the focus on the question and on the page. There, a frame only irritates."""
    [cells] = add_parts(server, kind="mix", size=5, Cells=2)
    page = open_page()

    def press_tab_through_everything():
        """Once around, from what has the focus. Each has to show it. Return the names."""
        names, without = [], []
        for _ in range(40):
            page.keyboard.press("Tab")
            name = page.evaluate(
                "() => { const one = document.activeElement; return one === document.body ? ''"
                " : one.id || one.value || one.innerText; }"
            )
            if name == "":  # past the last element, the focus leaves the page for a moment
                continue
            if name in names:
                break
            names.append(name)
            if not shows_its_focus(page):
                without.append(name)
        assert without == []
        return names

    button(page, "Start Cells").focus()
    page.keyboard.press("Enter")
    expect(button(page, "Start the round")).to_be_focused()
    assert shows_its_focus(page)
    page.keyboard.press("Enter")
    expect(page.locator(".waiting")).to_be_visible()
    expect(main(page)).to_be_focused()
    assert not shows_its_focus(page)
    write_all(server.data)
    ask_again(page)
    expect(question(page)).to_be_focused()
    assert not shows_its_focus(page)
    names = press_tab_through_everything()
    assert names[:5] == ["option-0", "option-1", "option-2", "option-3", "dont-know"]

    option(page, "right").press("Enter")
    expect(button(page, "Next question")).to_be_focused()
    assert shows_its_focus(page)
    page.keyboard.press("Enter")
    expect(field(page)).to_be_focused()
    assert shows_its_focus(page)
    assert press_tab_through_everything()[:2] == ["main-button", "dont-know"]

    button(page, "Settings").press("Enter")
    expect(button(page, "Done")).to_be_focused()
    assert {"late-night", "mix", "5"} <= set(press_tab_through_everything())
    page.keyboard.press("Escape")
    button(page, "Topics").press("Enter")
    button(page, "Add notes").press("Enter")
    expect(page.get_by_label("Choose a file")).to_be_focused()
    assert shows_its_focus(page)
    assert "notes" in press_tab_through_everything()


def test_a_short_message_does_not_come_along_to_the_next_question(open_page, server):
    """But one that belongs to the new place stays."""
    add_parts(server, size=5, practice=True, Cells=5)
    server.worker.start()
    page = open_page()
    button(page, "Start Cells").click()
    button(page, "Practice first").click()
    for number in range(1, 5):
        expect(place(page)).to_have_text(f"Practice {number} of 4, does not count")
        give_answer(page)
        last = number == 4
        page.clock.run_for(10_000)
        expect(toast(page)).to_be_hidden()
        button(page, "Start the round" if last else "Next question").click()
    wait_for(page, question(page))
    expect(toast(page)).to_have_text("Now it counts.")
    assert toast(page).is_visible()

    give_answer(page)
    button(page, "That was a misclick").click()
    expect(toast(page)).to_have_text("Taken back. Answer again.")
    assert toast(page).is_visible()
    option(page, "right").click()
    expect(button(page, "Next question")).to_be_visible()
    button(page, "Next question").click()
    expect(place(page)).to_have_text("Question 2 of 5")
    # Not expect(...).to_be_hidden(), because it waits until the message goes away by itself.
    assert toast(page).is_hidden()

    button(page, "Stop").click()
    expect(page.locator("h1")).to_have_text("What do you want to study?")
    expect(toast(page)).to_have_text("Saved. The Question tab goes on right here.")
    assert toast(page).is_visible()
    button(page, "Question").click()
    assert toast(page).is_hidden()


def test_waiting_is_read_out_once_while_the_program_still_looks_for_the_model(open_page, server):
    add_parts(server)
    server.worker._show("checking")
    page = open_page()
    button(page, "Start Cells").click()
    heard = listen(page)
    button(page, "Start the round").click()
    expect(page.locator(".waiting")).to_have_text(WRITING)
    words = heard()
    server.worker._show("ready")
    for _ in range(2):
        ask_again(page)
        words += heard()
    assert words == [WRITING]


def test_stop_is_read_out_together_with_what_is_new_about_ollama(open_page, server, model):
    """With a question on the screen, the page does not ask for the model. It learns it after Stop."""
    [cells] = add_parts(server)
    go_to(server, cells, position=0)
    page = open_page()
    button(page, "Continue with Cells").click()
    expect(question(page)).to_be_visible()
    heard = listen(page)
    set_problem(server, model, "not_running")
    button(page, "Stop").click()
    expect(notice(page)).to_contain_text("Ollama is not running")
    words = " ".join(heard())
    assert words.startswith("Saved. The Question tab goes on right here. Ollama is not running.")


def test_the_focus_stays_outside_of_the_question(open_page, server):
    """A question that is ready does not take the focus away from the navigation or a dialog.

    But an answer with a key does, so Enter goes on.
    """
    add_parts(server, size=5)
    page = open_page()
    button(page, "Start Cells").click()
    button(page, "Start the round").click()
    button(page, "Question").click()
    server.worker.step()
    ask_again(page)
    expect(question(page)).to_be_visible()
    expect(button(page, "Question")).to_be_focused()

    page.keyboard.press("1")
    expect(button(page, "Next question")).to_be_focused()
    page.keyboard.press("Enter")
    expect(page.locator(".waiting")).to_be_visible()
    button(page, "Settings").click()
    server.worker.step()
    ask_again(page)
    page.keyboard.press("1")  # for the dialog, and not for the question behind it
    page.keyboard.press("Escape")
    expect(button(page, "Settings")).to_be_focused()
    expect(option(page, "right")).to_be_visible()


# The model


def set_problem(server, model, reason, detail=None):
    """Nothing of the model works from now on. The worker has noticed it."""
    error = ModelError("", reason, detail)
    model.problems = {"check": error, "write": error, "grade": error}
    for _ in range(2):  # if there is nothing to write, it looks for Ollama only in the next step
        server.worker.step()


STATES = [
    ("not_installed", "Ollama is missing", ["Get Ollama", "Check again"]),
    ("not_running", "Ollama is not running", ["Check again"]),
    ("not_ollama", "Another program is in the way", ["Check again"]),
    ("missing", "One download is left", ["Download 3.3 GB"]),
    ("timeout", "The coach has a problem", ["Try again"]),
]


def test_what_is_wrong_with_the_model_is_on_topics_and_goes_away(open_page, server, model):
    add_parts(server)
    set_problem(server, model, "lost")
    page = open_page()
    heard = listen(page)
    expect(notice(page)).to_contain_text(
        "The connection to Ollama was lost. Your answers are saved."
    )
    heard()
    for reason, title, names in STATES:
        set_problem(server, model, reason)
        ask_again(page, "api/model", 1000)
        expect(notice(page).locator(".big")).to_have_text(title)
        expect(notice(page).locator("a, button")).to_have_text(names)
        ask_again(page, "api/model", 1000)
        assert [text.partition(".")[0] for text in heard()] == [title], "said once"
    link = "https://ollama.com/download"
    set_problem(server, model, "not_installed")
    ask_again(page, "api/model", 1000)
    expect(page.get_by_role("link", name="Get Ollama")).to_have_attribute("href", link)
    heard()

    # "Check again" wakes the worker, and the page notices by itself what it has found.
    button(page, "Check again").click()
    expect(toast(page)).to_have_text("Trying again.")
    expect(button(page, "Check again")).to_be_focused()
    model.problems = {}
    sent = []
    page.on("request", lambda request: sent.append(request.url.removeprefix(page.url)))
    server.worker.step()
    ask_again(page, "api/model", 1000)
    expect(notice(page)).to_have_count(0)
    wait_for_replies(page)
    assert "api/home" in sent
    expect(button(page, "Start Cells")).to_be_focused()
    assert heard()[-1] == "The coach is ready."


def test_a_number_that_changes_in_a_problem_is_not_read_again(open_page, server, model):
    [cells] = add_parts(server)
    start_run(server.data, MODEL, DAY, cells, "round")  # no question is written yet

    def set_free_memory(gigabytes):
        text = f"It needs more memory than is free ({gigabytes} GB)."
        set_problem(server, model, "ollama_error", text)
        return text

    set_free_memory("3.1")
    page = open_page()
    heard = listen(page)
    for screen, path, pause in [("Topics", "api/model", 1000), ("Question", "api/study", 500)]:
        button(page, screen).click()
        ask_again(page, path, pause)
        heard()
        for gigabytes in ["2.9", "3.0", "3.1"]:
            text = set_free_memory(gigabytes)
            ask_again(page, path, pause)
            expect(notice(page)).to_contain_text(text)
        assert heard() == [], screen


def test_ollama_disappears_in_the_middle_of_a_round(open_page, server, model):
    [cells] = add_parts(server, kind="mix", size=5)
    go_to(server, cells, position=2, right=2)
    page = open_page()
    button(page, "Continue with Cells").click()
    set_problem(server, model, "not_running")

    # What was written ahead still works, and says nothing about Ollama.
    give_answer(page)
    button(page, "Next question").click()
    expect(notice(page)).to_have_count(0)
    field(page).fill(TYPED_RIGHT)
    page.clock.run_for(500)  # otherwise, this can be the second click of a double click
    button(page, "Check my answer").click()
    ask_again(page)
    expect(notice(page)).to_contain_text("Ollama is not running")
    expect(notice(page)).to_contain_text("Open Ollama from the Start menu.")
    expect(page.locator(".written")).to_have_text(TYPED_RIGHT)
    expect(page.locator(".waiting")).to_have_count(0)

    model.problems = {}
    server.worker.step()
    ask_again(page)
    expect(page.locator(".waiting")).to_have_text(READING)
    server.worker.step()
    ask_again(page)
    expect(page.locator(".verdict")).to_contain_text("Correct")


def test_the_download_with_progress_and_stop(open_page, server, model):
    add_parts(server)
    set_problem(server, model, "missing")
    model.may_go_on.clear()
    server.worker.start()
    page = open_page()
    button(page, "Start Cells").click()
    button(page, "Start the round").click()

    # In the place of the question. Nothing is downloaded before the click.
    expect(notice(page)).to_contain_text("It has 3.3 GB and is downloaded once.")
    assert "download" not in model.calls
    model.progress = [(1_200_000_000, SIZE)]  # then it waits, see FakeModel
    button(page, "Download 3.3 GB").focus()
    page.keyboard.press("Enter")
    expect(button(page, "Stop the download")).to_be_focused()
    expect(notice(page)).to_contain_text("1.2 of 3.3 GB. You can add notes in the meantime.")
    bar = page.get_by_role("progressbar", name="Downloading the model")
    assert bar.evaluate("bar => bar.value.toFixed(2)") == "0.36"

    # Only the numbers change, and not the whole screen. Otherwise a click would be lost if this
    # happened between pressing the mouse button and letting it go.
    button(page, "Stop").hover()
    page.mouse.down()
    server.worker._show_progress(2_000_000_000, SIZE)
    wait_for(page, page.get_by_text("2.0 of 3.3 GB."))
    page.mouse.up()
    expect(page.locator("h1")).to_have_text("What do you want to study?")

    # Now it is at the top of Topics.
    button(page, "Stop the download").click()
    expect(notice(page).locator(".big")).to_have_text("One download is left")
    expect(button(page, "Go on with the download")).to_be_focused()
    button(page, "Question").click()

    model.problems.pop("write")
    model.progress = [(SIZE, SIZE)]
    button(page, "Go on with the download").click()
    model.may_go_on.set()
    wait_for(page, question(page))
    expect(notice(page)).to_have_count(0)


def test_no_good_question_and_try_again(open_page, server, model):
    add_parts(server)
    page = open_page()
    button(page, "Start Cells").click()
    button(page, "Start the round").click()
    model.bad_questions = 3
    for _ in range(3):
        server.worker.step()
    ask_again(page)
    expect(notice(page)).to_contain_text("The coach found no good question")
    expect(notice(page)).to_contain_text("Short, complete sentences in the notes help.")
    button(page, "Try again").click()
    expect(page.locator(".waiting")).to_have_text(WRITING)
    server.worker.step()
    ask_again(page)
    expect(question(page)).to_be_visible()


def test_a_slow_program_is_asked_only_once_at_a_time(open_page, server, expected_errors):
    add_parts(server)
    page = open_page()
    button(page, "Start Cells").click()
    button(page, "Start the round").click()
    expect(page.locator(".waiting")).to_be_visible()
    with hold(page, "api/study") as waiting:
        page.clock.run_for(5000)
    sent = []
    page.on("request", lambda request: sent.append(request.url.removeprefix(page.url)))
    page.clock.run_for(5000)
    assert sent == []
    let_go(page, waiting)

    # Without a reply, it says so once and goes on asking.
    heard, words = listen(page), []

    def lose_reply(route):
        expected_errors.append("net::ERR_FAILED")
        route.abort()

    page.route("**/api/study", lose_reply)
    for _ in range(50):
        if len(expected_errors) >= 3:
            break
        page.clock.run_for(500)
        let_the_page_work(page)
        words += heard()
    page.unroute("**/api/study")
    message = "Study Coach does not answer. Close the window and open it again. "
    assert words == [message + "Your answers are saved."]
    server.worker.step()
    ask_again(page)
    expect(question(page)).to_be_visible()


# Late replies, and a page that is older than the data


def test_a_late_reply_does_not_change_another_screen(open_page, server):
    [cells] = add_parts(server, size=5)
    write_all(server.data)
    page = open_page()
    with hold(page, "api/open") as waiting:
        button(page, "Start Cells").click()
    button(page, "Progress").click()
    let_go(page, waiting)
    expect(page.locator("h1")).to_have_text("0 of 1 parts mastered")
    expect(button(page, "Progress")).to_be_focused()

    go_to(server, cells, position=4, right=4)
    button(page, "Question").click()
    heard = listen(page)
    with hold(page, "api/answer") as waiting:
        option(page, "wrong 1").click()
    button(page, "Topics").click()
    let_go(page, waiting)
    expect(page.locator(".part")).to_contain_text("Question 5 of 5")
    assert heard() == []
    button(page, "Question").click()
    expect(page.locator(".option.wrong")).to_be_visible()
    assert heard() == ["Not correct. The right answer is: right"]

    # The result has come while the student was away, so it is still to be seen.
    with hold(page, "api/next") as waiting:
        button(page, "See the result").click()
    button(page, "Topics").click()
    let_go(page, waiting)
    button(page, "Question").click()
    expect(page.locator(".big")).to_have_text("4 of 5")
    button(page, "Topics").click()
    button(page, "Question").click()
    expect(page.locator("h2")).to_have_text(["What went wrong", "Your notes"])


def test_an_old_reply_that_comes_late_does_not_replace_a_newer_one(open_page, server):
    [cells] = add_parts(server, size=5)
    go_to(server, cells, position=0)
    page = open_page()
    button(page, "Continue with Cells").click()
    expect(question(page)).to_be_visible()

    # The program has answered this one before the click, but the reply is still on its way.
    late = []
    page.route("**/api/study", lambda route: late.append((route, route.fetch())), times=1)
    with page.expect_request("**/api/study"):
        page.evaluate("window.dispatchEvent(new Event('focus'))")
    option(page, "right").click()
    page.evaluate("async () => (await fetch('api/home')).text()")
    [(route, response)] = late
    route.fulfill(response=response)
    wait_for_replies(page)
    expect(page.locator(".option.right")).to_be_visible()
    expect(button(page, "Next question")).to_be_focused()


def test_a_button_is_off_while_its_request_runs(open_page, server):
    add_parts(server)
    page = open_page()
    button(page, "Start Cells").click()
    start = button(page, "Start the round")
    with hold(page, "api/start") as waiting:
        start.click()
    expect(start).to_be_disabled()
    expect(start).to_be_focused()
    let_go(page, waiting)
    expect(page.locator(".waiting")).to_be_visible()


def test_the_typed_text_survives_everything(open_page, server, expected_errors):
    cells, plants = add_parts(server, kind="typed", Cells=5, Plants=5)
    go_to(server, cells, position=0)
    page = open_page()
    button(page, "Continue with Cells").click()
    field(page).fill("half an")

    page.route("**/api/answer", lambda route: route.abort(), times=1)
    button(page, "Check my answer").click()
    expect(toast(page)).to_contain_text("Study Coach does not answer.")
    expect(field(page)).to_have_value("half an")
    button(page, "Settings").click()
    with page.expect_response("**/api/settings"):
        dialog(page).get_by_label("Daylight").click()
    page.keyboard.press("Escape")
    button(page, "Topics").click()
    page.locator(".part", has_text="Plants").click()
    expect(page.locator("#part-name")).to_have_text("Plants")
    button(page, "Topics").click()
    page.locator(".part", has_text="Cells").click()
    expect(field(page)).to_have_value("half an")
    expect(field(page)).to_be_focused()

    # Something else on the screen changes, so it is drawn again.
    with server.data.transaction() as connection:
        connection.execute("UPDATE parts SET name = 'Living cells' WHERE id = ?", (cells,))
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    expect(page.locator("#part-name")).to_have_text("Living cells")
    expect(field(page)).to_be_focused()
    page.keyboard.type(" answer")
    expect(field(page)).to_have_value("half an answer")
    button(page, "Check my answer").click()
    expect(page.locator(".written")).to_have_text("half an answer")
    expected_errors.append("net::ERR_FAILED")


def test_a_page_that_is_older_than_the_data_shows_what_is_there_now(
    open_page, server, expected_errors
):
    cells, plants = add_parts(server, size=5, Cells=5, Plants=5)
    go_to(server, cells, position=0)
    page = open_page()
    button(page, "Continue with Cells").click()
    expect(question(page)).to_be_visible()

    # Another window has answered and gone on.
    go_to(server, cells, position=2)
    option(page, "right").click()
    expect(place(page)).to_have_text("Question 3 of 5")
    expect(toast(page)).to_be_hidden()

    # The notes were replaced, so the run and its questions are gone.
    new_notes = make_notes(Cells=4, Plants=5)
    save_notes(server.data, MODEL, DAY, new_notes, "biology.md", replace=True)
    button(page, "I don't know").click()
    expect(page.get_by_role("heading", name="Your notes")).to_be_visible()

    # The part was mastered meanwhile, so no round can start.
    finish_run(server.data, cells, "round", right=4)
    button(page, "Start the round").click()
    expect(page.locator("h1")).to_have_text("No question open")
    expect(main(page)).to_contain_text("The coach would go on with Plants in Biology.")

    # The topic is gone.
    delete_topic(server.data, MODEL, DAY, 1)
    button(page, "Go on").click()
    expect(main(page)).to_contain_text("Add notes first, or pick a topic.")
    button(page, "To your topics").click()
    expect(page.locator("h1")).to_have_text("Study from your own notes")
    expect(toast(page)).to_be_hidden()
    expected_errors += ["404", "409"]


def test_the_notes_before_a_round_and_the_settings(open_page, server):
    text = """# Code
## Loops
First comes a sentence. Then comes another one.
### A smaller heading
- `break` ends a loop.
- `continue` goes on.

| Word | Use |
|---|---|
| break | ends the loop |

```python
while True:
    break  # <b>
```
"""
    save_notes(server.data, MODEL, DAY, text, "code.md", replace=False)
    page = open_page()
    button(page, "Start Loops").click()
    notes = main(page)
    expect(notes.locator(".points li")).to_have_text(
        ["`break` ends a loop.", "`continue` goes on."]
    )
    expect(notes.locator("p").first).to_have_text("First comes a sentence. Then comes another one.")
    expect(notes.get_by_role("heading", level=3)).to_have_text("A smaller heading")
    expect(notes.locator("pre").first).to_contain_text("| break | ends the loop |")
    expect(notes.locator("pre").last).to_have_text("while True:\n    break  # <b>")
    expect(notes).to_contain_text("The round has 5 questions. 5 right means mastered.")
    expect(button(page, "Practice first")).to_be_visible()

    button(page, "Settings").click()
    dialog(page).get_by_label("Practice before a round").click()
    button(page, "Done").click()
    expect(button(page, "Practice first")).to_have_count(0)
    expect(button(page, "Start the round")).to_be_visible()


def test_an_error_after_a_new_setting_is_shown(open_page, server, expected_errors):
    """The setting is saved, but the notes behind the dialog still have the old number."""
    add_parts(server, size=10)
    page = open_page()
    button(page, "Start Cells").click()
    expect(main(page)).to_contain_text("The round has 10 questions.")
    button(page, "Settings").click()
    page.route("**/api/study", lambda route: route.abort(), times=1)
    dialog(page).locator("[value='5']").click()
    expect(page.locator(".dialog-error")).to_contain_text("Study Coach does not answer.")
    expect(dialog(page).locator("[value='5']")).to_be_checked()
    dialog(page).locator("[value='15']").click()
    expect(page.locator(".dialog-error")).to_be_hidden()
    expect(main(page)).to_contain_text("The round has 10 questions.")
    expected_errors.append("net::ERR_FAILED")


# Text, contrast, and a window with little room

NASTY = '<img src=x onerror="document.title=1">&amp;'


def write_everywhere(server, text):
    """Put this text in every place where the notes or the model have written something."""
    options = json.dumps([{"text": f"{text} {n}", "why": text if n else None} for n in range(4)])
    with server.data.transaction() as connection:
        # The right option has the number 0. As the same text as the fact, it would be shown once.
        answer = f"{text} 0"
        connection.execute("UPDATE questions SET question = ?, answer = ?", (text, answer))
        connection.execute("UPDATE questions SET options = ? WHERE kind = 'choice'", (options,))
        connection.execute("UPDATE questions SET feedback = ? WHERE correct IS NOT NULL", (text,))
        connection.execute("UPDATE facts SET text = ?", (text,))
        connection.execute("UPDATE topics SET name = ?", (text,))
        notes = f"- {text}\n\n{text}\n\n### {text}\n\n```\n{text}\n```"
        connection.execute("UPDATE parts SET name = ?, notes = ?", (text, notes))


def each_stage(page, server, model, text):
    """Bring the Question screen to each of its stages, with this text in all places."""
    data = server.data
    [part] = add_parts(server, kind="mix", practice=True, Cells=2)  # a choice and a typed question

    def show():
        write_everywhere(server, text)
        with page.expect_response("**/api/study"):
            button(page, "Question").press("Enter")  # the next click there would be a double click
        let_the_page_work(page)

    open_part(data, MODEL, part)
    show()
    yield "notes"
    start_run(data, MODEL, DAY, part, "round")
    show()
    yield "waiting for a question"
    write_all(data)
    [choice, typed] = read(data, "SELECT id FROM questions WHERE round_id = 1 ORDER BY position")
    show()
    yield "choice"
    answer_question(data, MODEL, *choice, option=1)
    show()
    yield "wrong choice"
    undo_answer(data, MODEL, *choice)
    answer_question(data, MODEL, *choice, dont_know=True)
    show()
    yield "I don't know"
    undo_answer(data, MODEL, *choice)
    answer_question(data, MODEL, *choice, option=1)
    next_question(data, MODEL, DAY, *choice)
    show()
    yield "typed"
    answer_question(data, MODEL, *typed, text=f"{text} 1")  # the fact itself would be right
    show()
    yield "waiting for a grade"
    save_grade(data, *typed, False, text)
    show()
    yield "wrong text"
    change_grade(data, MODEL, *typed, True)
    show()
    yield "right text"
    button(page, "See the result").click()
    expect(page.locator(".big")).to_have_text("1 of 2")
    yield "result"
    button(page, "Explain and try again").click()
    expect(page.locator("h2").first).to_have_text("What went wrong")
    yield "what went wrong"
    set_problem(server, model, "ollama_error", text)
    with data.transaction() as connection:
        connection.execute("DELETE FROM questions WHERE round_id IS NULL")
    button(page, "Start a fresh round").click()
    ask_again(page)
    expect(notice(page)).to_contain_text("The coach has a problem")
    yield "problem"


def test_each_stage_is_safe_and_readable_and_fits(open_page, server, model):
    page = open_page()
    text = f"{NASTY} {'Wor' * 30} and some more words"
    for stage in each_stage(page, server, model, text):
        assert main(page).inner_text().count(NASTY) >= MENTIONS.get(stage, 1), stage
        assert page.locator("main img").count() == 0, stage
        assert_headings_are_in_order(page, stage)
        assert_every_text_can_be_read(page, stage)
        assert_everything_can_be_reached(page, stage)
        assert page.evaluate("document.getAnimations().length") == 0, stage  # reduced motion
    expect(page).to_have_title("Study Coach")


# How often the text has to be there at least. Once for all other stages.
MENTIONS = {
    "notes": 6, "choice": 6, "wrong choice": 8, "typed": 2, "wrong text": 6, "result": 4,
    "what went wrong": 11, "problem": 2,
}


def assert_headings_are_in_order(page, stage):
    levels = page.locator("main :is(h1, h2, h3)").evaluate_all(
        "headings => headings.map(heading => Number(heading.tagName[1]))"
    )
    assert levels[0] == 1 and levels.count(1) == 1, stage
    assert all(below <= level + 1 for level, below in zip(levels, levels[1:])), stage


def assert_every_text_can_be_read(page, stage):
    """In every theme. What lies behind the cards here is the background of the theme."""
    for theme, texts in page.evaluate(
        """async (themes) => {
            const { applyTheme } = await import(new URL("theme.js", location.href).href);
            const hasText = (element) => [...element.childNodes]
                .some((node) => node.nodeType === 3 && node.textContent.trim());
            const layersOf = (element) => element === document.documentElement ? []
                : [getComputedStyle(element).backgroundColor, ...layersOf(element.parentElement)];
            const found = themes.map((theme) => {
                document.documentElement.dataset.theme = theme;
                applyTheme();
                return [theme, [...document.querySelectorAll(".study *")]
                    .filter((element) => hasText(element) && !element.closest(".button"))
                    .map((element) => [getComputedStyle(element).color, layersOf(element),
                        element.outerHTML.slice(0, 80)])];
            });
            document.documentElement.dataset.theme = themes[0];
            applyTheme();
            return found;
        }""",
        list(THEMES),
    ):
        background = THEMES[theme][0]
        for color, layers, html in texts:
            behind = [int(background[place:place + 2], 16) for place in (1, 3, 5)]
            for layer in reversed(layers):
                behind = lay_over(layer, behind)
            assert contrast(lay_over(color, behind), behind) >= 4.5, (theme, stage, html)


def assert_everything_can_be_reached(page, stage):
    """380 x 480 is the smallest window, and 182 x 221 is the same one with text at 200 %."""
    for width, height in [(380, 480), (182, 221)]:
        page.set_viewport_size({"width": width, "height": height})
        problems = page.evaluate(
            """() => {
                const all = [...document.querySelectorAll("main, main *")];
                const tooWide = all.filter((element) => !element.matches("pre")
                    && getComputedStyle(element).display !== "inline"
                    && element.scrollWidth > element.clientWidth + 1);
                const floating = all.filter((element) =>
                    ["fixed", "sticky"].includes(getComputedStyle(element).position)
                    && !(element.matches(".stays") && innerHeight > 400));
                const covered = all.filter((element) => element.matches("button, a, textarea"))
                    .filter((element) => ["start", "end"].some((block) => {
                        element.scrollIntoView({ block });
                        const { x, y, width, height } = element.getBoundingClientRect();
                        const down = block === "start" ? 4 : height - 4;
                        const hit = document.elementFromPoint(x + width / 2, y + down);
                        return !element.contains(hit);
                    }));
                return [tooWide, floating, covered]
                    .map((list) => list.map((element) => element.outerHTML.slice(0, 80)));
            }"""
        )
        assert problems == [[], [], []], (stage, width)
    page.set_viewport_size({"width": 1100, "height": 800})


def test_the_next_button_comes_into_view_in_a_small_window(open_page, server):
    [cells] = add_parts(server, kind="mix", size=5)
    go_to(server, cells, position=0)
    page = open_page(width=380, height=480)
    button(page, "Continue with Cells").click()
    expect(question(page)).to_be_focused()
    assert main(page).evaluate("main => main.scrollTop") == 0
    option(page, "wrong 1").click()
    expect(button(page, "Next question")).to_be_in_viewport(ratio=1)
    button(page, "Next question").click()
    expect(place(page)).to_have_text("Question 2 of 5")
    expect(question(page)).to_be_in_viewport(ratio=1)
    assert main(page).evaluate("main => main.scrollTop") == 0  # a new question begins at the top


def test_the_buttons_of_the_result_stay_in_view(open_page, server):
    [cells] = add_parts(server, size=5)
    go_to(server, cells, position=4, right=2)
    page = open_page()
    button(page, "Continue with Cells").click()
    option(page, "wrong 1").click()
    button(page, "See the result").click()
    expect(main(page)).to_contain_text("Go over these 3")
    strip, last = page.locator(".stays"), page.locator(".missed li").last
    for width, height in [(1100, 800), (1100, 560), (400, 700), (380, 480)]:
        page.set_viewport_size({"width": width, "height": height})
        main(page).evaluate("main => { main.scrollTop = 0; }")
        expect(button(page, "Explain and try again")).to_be_in_viewport(ratio=1)
        assert strip.bounding_box()["height"] < height / 3, height
        main(page).evaluate("main => { main.scrollTop = main.scrollHeight; }")
        text = last.bounding_box()
        assert text["y"] + text["height"] <= strip.bounding_box()["y"], height
    page.set_viewport_size({"width": 550, "height": 380})
    assert strip.evaluate("strip => getComputedStyle(strip).position") == "static"


ARABIC = "يحتوي الجزيء على خمس ذرات كربون."


def assert_arabic_is_written_from_right_to_left(page, place):
    directions = page.evaluate(
        """(text) => {
            const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
            const found = [];
            while (walker.nextNode()) {
                const element = walker.currentNode.parentElement;
                // What Ollama says stands in the middle of an English sentence, and #spoken is
                // hidden text for a screen reader that wraps the answer in English words.
                if (!walker.currentNode.data.includes(text)
                    || element.closest(".model-notice, #spoken")) {
                    continue;
                }
                found.push([getComputedStyle(element).direction, element.outerHTML]);
            }
            return found;
        }""",
        ARABIC,
    )
    assert directions, place
    assert [html for direction, html in directions if direction != "rtl"] == [], place


def right_edge(element):
    box = element.bounding_box()
    return round(box["x"] + box["width"])


def test_arabic_text_has_its_full_stop_on_the_left(open_page, server, model):
    page = open_page()
    for stage in each_stage(page, server, model, ARABIC):
        assert_arabic_is_written_from_right_to_left(page, stage)
        if stage == "notes":  # the bullets are on the right, and they need room there
            points, point = page.locator(".points"), page.locator(".points li").first
            assert right_edge(points) - right_edge(point) >= 20
        if stage == "wrong choice":  # the option stays on its side when "(your answer)" is added
            picked = page.locator(".option.wrong")
            assert right_edge(picked.locator("b")) == right_edge(picked.locator("small"))
        if stage == "typed":
            field(page).fill(ARABIC)
            assert field(page).evaluate("field => getComputedStyle(field).direction") == "rtl"
    for name in ["Topics", "Progress"]:
        button(page, name).click()
        expect(button(page, name)).to_have_attribute("aria-current", "page")
        assert_arabic_is_written_from_right_to_left(page, name)
    button(page, "Topics").click()
    button(page, "Delete this topic").click()
    expect(dialog(page)).to_be_visible()
    assert_arabic_is_written_from_right_to_left(page, "dialog")


def in_high_contrast(page):
    """Use each of these two looks of Windows for one round of a loop."""
    for colors in ("light", "dark"):
        page.emulate_media(forced_colors="active", color_scheme=colors, reduced_motion="reduce")
        yield colors


def test_high_contrast_shows_the_line_while_the_coach_works(open_page, server):
    add_parts(server)
    page = open_page()
    button(page, "Start Cells").click()
    button(page, "Start the round").click()
    line = page.locator(".waiting i")
    expect(line).to_be_visible()
    for colors in in_high_contrast(page):
        box = line.bounding_box()
        assert count_colors(page, box["x"] - 4, box["y"] + 2, 12, 4) > 1, colors


def test_high_contrast_shows_options_results_and_the_grade(open_page, server):
    """Windows removes backgrounds and shadows. Borders and shapes have to say the same."""
    [cells] = add_parts(server, kind="mix", size=5)
    go_to(server, cells, position=2, right=1)
    page = open_page()
    button(page, "Continue with Cells").click()

    def in_light_and_dark():
        return in_high_contrast(page)

    def has_edge(element):
        box = element.bounding_box()
        return count_colors(page, box["x"] + 60, box["y"] - 2, 1, 8) > 1

    expect(question(page)).to_be_visible()
    for _ in in_light_and_dark():
        marks = [mark.bounding_box() for mark in page.locator(".marks i").all()]
        pictures = [
            page.screenshot(clip={"x": box["x"] + 30, "y": marks[0]["y"], "width": 20, "height": 12})
            for box in marks[:4]
        ]
        right, wrong, _, empty = pictures
        assert len({right, wrong, empty}) == 3
        assert all(has_edge(one) for one in page.locator(".option").all())
    now = page.locator(".marks .now")
    assert now.evaluate("mark => getComputedStyle(mark).outlineStyle") == "solid"

    option(page, "wrong 1").click()
    expect(page.locator(".option.wrong")).to_be_visible()
    widths = page.locator(".option").evaluate_all(
        "options => options.map(option => getComputedStyle(option).borderTopWidth)"
    )
    assert sorted(widths) == ["1px", "1px", "3px", "3px"]
    button(page, "Next question").click()
    button(page, "I don't know").click()
    expect(page.locator(".verdict")).to_be_visible()
    for _ in in_light_and_dark():
        assert has_edge(page.locator(".verdict"))
