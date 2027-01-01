"""A whole round seen from outside: the criteria of the ticket, and what a student does in between.

The number in a name is the criterion of ticket #22 that the test is about.
"""

import json
import shutil
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import timedelta
from urllib.request import Request, urlopen

import pytest
from playwright.sync_api import expect
from test_window_page_study import (
    READING,
    WRITING,
    add_parts,
    ask_again,
    field,
    give_answer,
    go_to,
    listen,
    main,
    model,  # noqa: F401, a fixture
    notice,
    option,
    place,
    question,
    saved_answers,
    server,  # noqa: F401, a fixture
    set_problem,
    toast,
    wait_for,
)
from window_fakes import (
    DAY,
    MODEL,
    button,
    dialog,
    finish_run,
    hold,
    let_go,
    let_the_page_work,
    make_notes,
    read,
    running_server,
    write_all,
)

from window.study import open_part
from window.topics import delete_topic, save_notes


def heading(page, text):
    return page.get_by_role("heading", name=text, exact=True)


def last_button(page):
    """The button that leaves a question: "Next question", "Start the round", "See the result"."""
    return page.locator("#main-button")


def play(page, size, wrong=(), name="Question"):
    """Answer a whole run on the page. `wrong` has the numbers of the wrong answers, from 1."""
    for number in range(1, size + 1):
        expect(page.locator(".marks")).to_be_visible()
        expect(place(page)).to_contain_text(f"{name} {number} of {size}")
        give_answer(page, right=number not in wrong)
        yield number
        page.clock.run_for(500)  # otherwise, this can be the second click of a double click
        last_button(page).click()


def post(server, path, **body):
    """Send a request without a page. Return the reply."""
    origin = server.url.rsplit("/", 2)[0]
    request = Request(f"{server.url}{path}", json.dumps(body).encode(), {"Origin": origin})
    with urlopen(request, timeout=20) as reply:
        return json.load(reply)


# 1. A whole run


def test_criterion_1_8_of_10_is_not_enough_and_9_of_10_in_a_new_round_is(open_page, server):
    add_parts(server, kind="mix", size=10, Cells=11, Plants=2)
    server.worker.start()
    page = open_page()
    button(page, "Start Cells").click()
    button(page, "Start the round").click()
    for number in play(page, 10, wrong=[2, 7]):
        # Criterion 2: the sentence is the fact that the question is about.
        fact = question(page).inner_text().partition(" about ")[2].rstrip("?")
        expect(page.locator(".proof p")).to_have_text(fact)
        reasons = ["Reason 2."] if number == 2 else []
        expect(page.locator(".option small")).to_have_text(reasons)
    expect(page.locator(".big")).to_have_text("8 of 10")
    expect(heading(page, "Not yet")).to_be_visible()
    missed = ["Cells fact number 2", "Cells fact number 7"]
    expect(page.locator(".missed .soft")).to_have_text(missed)

    button(page, "Explain and try again").click()
    expect(page.locator(".missed .soft")).to_have_text(missed)
    button(page, "Start a fresh round").click()
    for _ in play(page, 10, wrong=[10]):
        pass
    expect(page.locator(".big")).to_have_text("9 of 10")
    expect(heading(page, "Mastered")).to_be_visible()
    button(page, "Progress").click()
    expect(page.locator("h1")).to_have_text("1 of 2 parts mastered")
    expect(main(page)).to_contain_text("9 of 10")

    # The second round begins with the fact that was not asked yet. No question comes twice.
    rows = read(server.data, "SELECT question FROM questions WHERE given IS NOT NULL ORDER BY id")
    texts = [text for [text] in rows]
    assert texts[10] == "Question 1 about Cells fact number 11?"
    assert len(set(texts)) == 20


def test_a_part_with_one_fact_has_a_round_of_one_question(open_page, server):
    add_parts(server, size=10, practice=True, Cells=1)
    server.worker.start()
    page = open_page()
    button(page, "Start Cells").click()
    expect(main(page)).to_contain_text("The round has 1 question. 1 right means mastered.")
    button(page, "Practice first").click()
    for _ in play(page, 4, name="Practice"):
        pass
    for _ in play(page, 1, wrong=[1]):
        expect(button(page, "See the result")).to_be_visible()
    expect(page.locator(".big")).to_have_text("0 of 1")
    expect(main(page)).to_contain_text("You need 1.")
    expect(heading(page, "Go over this one")).to_be_visible()


def test_new_settings_count_from_the_next_run_on(open_page, server):
    add_parts(server, kind="choice", size=10, practice=True, Cells=6)
    server.worker.start()
    page = open_page()
    button(page, "Start Cells").click()
    button(page, "Practice first").click()
    wait_for(page, question(page))
    before = main(page).inner_text()
    button(page, "Settings").click()
    for choice in ["[value=typed]", "[value='5']", "[name=practice]", "[name=reviews]"]:
        with page.expect_response("**/api/study"):
            dialog(page).locator(choice).click()
    page.keyboard.press("Escape")
    expect(main(page)).to_have_text(before, use_inner_text=True)

    for _ in play(page, 4, name="Practice"):
        expect(button(page, "That was a misclick")).to_be_visible()  # still a choice
    for _ in play(page, 5):
        expect(button(page, "Count it as wrong")).to_be_visible()  # a typed answer
    expect(page.locator(".score")).to_have_text(
        "5 of 5 Mastered You will not be asked again, because reviews are off.", use_inner_text=True
    )


# 3. Reviews, and the day that changes


def test_criterion_3_a_review_over_two_midnights(open_page, server, calendar):
    [cells] = add_parts(server, kind="mix", Cells=1)
    finish_run(server.data, cells, "round", right=1)
    calendar.day = DAY + timedelta(days=2)
    page = open_page()
    part = page.locator(".part")
    expect(part).to_contain_text("Mastered, back tomorrow")
    part.click()
    expect(toast(page)).to_have_text("Cells is mastered and comes back tomorrow.")

    # Midnight. The page is still from yesterday.
    calendar.day += timedelta(days=1)
    expect(part).to_contain_text("Mastered, back tomorrow")
    page.clock.run_for(500)
    part.click()
    server.worker.start()
    texts = []
    for number in play(page, 4, wrong=[1], name="Review"):
        texts.append(question(page).inner_text())
        if number == 4:
            calendar.day += timedelta(days=1)  # midnight again, before "See the result"
    expect(page.locator(".score")).to_have_text(
        "3 of 4 You still know it It comes back in 3 days, with 4 questions.", use_inner_text=True
    )
    assert len(set(texts)) == 4, "one fact, and four different questions"
    day = calendar.day + timedelta(days=3)
    assert read(server.data, "SELECT step, due FROM parts") == [(0, day.isoformat())]

    # The result stays over the next midnight, also when the window gets the focus.
    calendar.day += timedelta(days=1)
    with page.expect_response("**/api/study"):
        page.evaluate("window.dispatchEvent(new Event('focus'))")
    let_the_page_work(page)
    expect(page.locator(".big")).to_have_text("3 of 4")
    page.clock.run_for(500)
    button(page, "Back to topics").click()
    expect(part).to_contain_text("Mastered, back in 2 days")


# 4. The program ends at any moment


def test_criterion_4_what_a_killed_program_leaves_goes_on_at_the_same_place(
    open_page, server, tmp_path
):
    """A copy of the files is exactly what is there after the program was killed at this moment.

    With keys, because a click waits for the next picture, and one page is behind the other.
    """
    add_parts(server, kind="mix", Cells=2)
    page, other_page = open_page(), open_page()

    @contextmanager
    def killed_and_started_again(moment):
        folder = tmp_path / moment
        folder.mkdir()
        for name in ["study.sqlite", "study.sqlite-wal"]:
            shutil.copy(tmp_path / name, folder)
        with running_server(folder) as next_start:
            other_page.goto(next_start.url)
            yield
            other_page.goto("about:blank")  # so it does not ask a server that has ended
        assert not (folder / "errors.log").exists()

    def assert_the_next_start_shows_the_same(moment):
        with killed_and_started_again(moment):
            button(other_page, "Continue with Cells").press("Enter")
            expect(other_page.locator(".marks")).to_be_visible()
            assert main(other_page).inner_text() == main(page).inner_text(), moment

    button(page, "Start Cells").press("Enter")
    button(page, "Start the round").press("Enter")
    expect(page.locator(".waiting")).to_have_text(WRITING)
    assert_the_next_start_shows_the_same("waiting for a question")
    server.worker.step()
    ask_again(page)
    expect(question(page)).to_be_visible()
    assert_the_next_start_shows_the_same("question")
    option(page, "wrong 1").press("Enter")
    expect(button(page, "Next question")).to_be_visible()
    assert_the_next_start_shows_the_same("wrong choice")
    server.worker.step()
    button(page, "Next question").press("Enter")
    field(page).fill("wrong")
    button(page, "Check my answer").press("Enter")
    expect(page.locator(".waiting")).to_have_text(READING)
    assert_the_next_start_shows_the_same("waiting for a grade")
    server.worker.step()
    ask_again(page)
    expect(page.locator(".verdict")).to_contain_text("Not correct")
    assert_the_next_start_shows_the_same("grade")
    button(page, "I was right, change the grade").press("Enter")
    expect(page.locator(".verdict.right")).to_be_visible()
    assert_the_next_start_shows_the_same("other grade")
    button(page, "See the result").press("Enter")
    expect(page.locator(".big")).to_have_text("1 of 2")
    with killed_and_started_again("result"):
        expect(other_page.locator(".part")).to_contain_text("1 of 2 last time")


# 5. What counts once


def test_criterion_5_many_fast_clicks_with_a_moving_mouse_count_once(open_page, server):
    """Where the button was, the next screen has an option. So each click that counts is seen."""
    cells, plants = add_parts(server, size=5, Cells=30, Plants=5)
    go_to(server, plants, position=0)
    page = open_page(height=480)
    button(page, "Continue with Plants").click()
    expect(question(page)).to_be_visible()
    boxes = [one.bounding_box() for one in page.locator(".option").all()]
    button(page, "Topics").click()
    open_part(server.data, MODEL, cells)
    write_all(server.data)
    page.locator(".part", has_text="Cells").click()

    def click_like_mad(name, box):
        """Six clicks. The mouse moves 3 pixels each time, so Edge takes them for single clicks."""
        x, y = box["x"] + 80, box["y"] + 15
        what_is_there = "([x, y]) => document.elementFromPoint(x, y).closest('button').innerText"
        target = button(page, name)
        target.scroll_into_view_if_needed()
        way = target.bounding_box()["y"] + 25 - y
        main(page).evaluate("(main, way) => { main.scrollTop += way; }", way)
        assert page.evaluate(what_is_there, [x, y]) == name
        page.clock.run_for(500)
        for number in range(6):
            page.mouse.click(x + 3 * (number % 2), y)
            page.evaluate("async () => (await fetch('api/home')).text()")  # the reply is there
        assert "wrong" in page.evaluate(what_is_there, [x, y])

    answers = "SELECT count(*) FROM questions WHERE given IS NOT NULL"
    run = "SELECT type, position FROM rounds WHERE part_id = ?"
    click_like_mad("Start the round", boxes[0])
    expect(place(page)).to_have_text("Question 1 of 5")
    assert (read(server.data, run, cells), read(server.data, answers)) == ([("round", 0)], [(0,)])
    page.keyboard.press("1")
    click_like_mad("Next question", boxes[1])
    expect(place(page)).to_have_text("Question 2 of 5")
    assert (read(server.data, run, cells), read(server.data, answers)) == ([("round", 1)], [(1,)])


def test_criterion_5_only_the_first_of_several_keys_counts(open_page, server):
    [cells] = add_parts(server, size=5)
    go_to(server, cells, position=0)
    page = open_page()
    button(page, "Continue with Cells").click()
    expect(question(page)).to_be_focused()
    with hold(page, "api/answer") as waiting:
        page.keyboard.press("3")
    for key in ["1", "B", "4", "Enter", "Space"]:  # while the first one is on its way
        page.keyboard.press(key)
    let_go(page, waiting)
    expect(page.locator(".option.wrong")).to_contain_text("wrong 2")
    page.evaluate("async () => (await fetch('api/home')).text()")
    assert saved_answers(server) == [("2", 0)]

    for _ in range(6):
        page.keyboard.down("Space")
    page.keyboard.up("Space")
    expect(place(page)).to_have_text("Question 2 of 5")
    assert read(server.data, "SELECT position FROM rounds") == [(1,)]


def test_criterion_5_the_same_request_eight_times_at_once(server):
    [cells] = add_parts(server, size=5)
    write_all(server.data)

    def post_at_once(path, bodies):
        with ThreadPoolExecutor(len(bodies)) as pool:
            return list(pool.map(lambda body: post(server, path, **body), bodies))

    types = ["round", "practice"] * 4
    post_at_once("api/start", [{"part_id": cells, "type": type} for type in types])
    assert read(server.data, "SELECT count(*) FROM rounds") == [(1,)]
    write_all(server.data)
    [(size, first)] = read(
        server.data,
        "SELECT size, questions.id FROM rounds JOIN questions ON round_id = rounds.id"
        " WHERE questions.position = 0",
    )
    answers = [{"question_id": first, "option": number % 4} for number in range(8)]
    replies = post_at_once("api/answer", answers)
    assert len({json.dumps(reply) for reply in replies}) == 1, "all of them show the first answer"
    assert len(saved_answers(server)) == 1
    replies = post_at_once("api/next", [{"question_id": first}] * 8)
    assert {reply["run"]["position"] for reply in replies} == {1}
    assert read(server.data, "SELECT size, position FROM rounds") == [(size, 1)]


def test_a_reply_that_is_lost_and_a_second_click_count_once(open_page, server, expected_errors):
    """The program has done it, but the page does not know. So the student clicks again."""
    add_parts(server, kind="mix", Cells=2)
    server.worker.start()
    page = open_page()

    def lose_reply(route):
        route.fetch()
        route.abort()

    def click_twice(path, name, then):
        page.clock.run_for(500)
        page.route(f"**/{path}", lose_reply, times=1)
        button(page, name).click()
        expect(toast(page)).to_contain_text("Study Coach does not answer.")
        expected_errors.append("net::ERR_FAILED")
        page.clock.run_for(500)
        button(page, name).click()
        wait_for(page, then)

    click_twice("api/open", "Start Cells", button(page, "Start the round"))
    click_twice("api/start", "Start the round", question(page))
    click_twice("api/answer", "I don't know", button(page, "Next question"))
    click_twice("api/undo", "That was a misclick", button(page, "I don't know"))
    give_answer(page)
    click_twice("api/next", "Next question", field(page))
    field(page).fill("wrong")
    click_twice("api/answer", "Check my answer", page.locator(".verdict"))
    click_twice("api/grade", "I was right, change the grade", page.locator(".verdict.right"))
    click_twice("api/next", "See the result", page.locator(".score"))
    expect(page.locator(".big")).to_have_text("2 of 2")
    assert read(server.data, "SELECT type, size, position FROM rounds") == [("round", 2, 2)]


def test_what_cannot_be_saved_says_so_and_works_the_next_time(open_page, server, expected_errors):
    add_parts(server, kind="mix", Cells=2)
    server.worker.start()
    page = open_page()
    message = "This could not be saved. Your disk may be full. Make some room and try again."
    error = json.dumps({"error": {"code": "not_saved", "message": message}})

    def fail_once(path, name, then):
        page.clock.run_for(500)
        page.route(f"**/{path}", lambda route: route.fulfill(status=500, body=error), times=1)
        before = main(page).inner_text()
        button(page, name).click()
        expect(toast(page)).to_be_visible()  # a hidden one still has the text of the last time
        expect(toast(page)).to_have_text(message)
        expect(main(page)).to_have_text(before, use_inner_text=True)
        expected_errors.append("500")
        page.clock.run_for(10_000)
        expect(toast(page)).to_be_hidden()
        button(page, name).click()
        wait_for(page, then)

    fail_once("api/open", "Start Cells", button(page, "Start the round"))
    fail_once("api/start", "Start the round", question(page))
    fail_once("api/answer", "I don't know", button(page, "Next question"))
    fail_once("api/undo", "That was a misclick", button(page, "I don't know"))
    give_answer(page)
    fail_once("api/next", "Next question", field(page))
    field(page).fill("wrong")
    fail_once("api/answer", "Check my answer", page.locator(".verdict"))
    fail_once("api/grade", "I was right, change the grade", page.locator(".verdict.right"))
    fail_once("api/next", "See the result", page.locator(".score"))


# 6. Ollama

LOOKS_AGAIN = "Study Coach then finds it by itself."
SAVED = "Your answers are saved."
PROBLEMS = [  # the reason, Ollama's own words, and what the design says: title, text, buttons
    ("not_installed", None, "Ollama is missing",
     "Study Coach uses a free program called Ollama to write and grade questions on this computer. "
     f"Install it once. {LOOKS_AGAIN}", ["Get Ollama", "Check again"]),
    ("not_running", None, "Ollama is not running",
     f"Open Ollama from the Start menu. {LOOKS_AGAIN}", ["Check again"]),
    ("not_ollama", None, "Another program is in the way",
     "It uses the place where Ollama should answer (port 11434). Close that program, or restart "
     "Ollama.", ["Check again"]),
    ("missing", None, "One download is left",
     "The coach needs a language model that runs on this computer. It has 3.3 GB and is downloaded "
     "once.", ["Download 3.3 GB"]),
    ("lost", None, "The coach has a problem",
     f"The connection to Ollama was lost. {SAVED}", ["Try again"]),
    ("timeout", None, "The coach has a problem",
     "Ollama has not answered for 3 minutes. Close other large programs, because the model needs "
     f"about 4 GB of memory. {SAVED}", ["Try again"]),
    ("ollama_error", "out of memory", "The coach has a problem",
     f"Ollama says: out of memory. {SAVED}", ["Try again"]),
    ("unreadable", None, "The coach has a problem",
     f"Ollama's reply cannot be read. Update Ollama. {SAVED}", ["Try again"]),
]


@pytest.mark.parametrize("waits_for", ["question", "grade"])
def test_criterion_6_each_problem_in_the_place_of_what_is_missing(
    open_page, server, model, waits_for
):
    """Nobody clicks here, so the page goes on by itself."""
    [cells] = add_parts(server, kind="typed", Cells=2)
    if waits_for == "grade":
        go_to(server, cells, position=0)
    page = open_page()
    heard = listen(page)
    if waits_for == "grade":
        button(page, "Continue with Cells").click()
        field(page).fill("right")
        button(page, "Check my answer").click()
        expect(page.locator(".waiting")).to_have_text(READING)
    else:
        button(page, "Start Cells").click()
        button(page, "Start the round").click()
        expect(page.locator(".waiting")).to_have_text(WRITING)
    heard()
    for reason, detail, title, text, names in PROBLEMS:
        set_problem(server, model, reason, detail)
        ask_again(page)
        expect(notice(page).locator("p")).to_have_text([title, text])
        expect(notice(page).locator("a, button")).to_have_text(names)
        expect(page.locator(".waiting")).to_have_count(0)
    heard()

    model.problems = {}
    while server.worker.step() == 0:
        pass
    ask_again(page)
    expect(notice(page)).to_have_count(0)
    if waits_for == "grade":
        expect(page.locator(".verdict")).to_contain_text("Correct")
        assert heard() == ["Correct."]
    else:
        expect(field(page)).to_be_focused()
        assert heard() == ["The question is ready."]


def test_criterion_6_every_reply_says_that_there_is_no_good_question(server, model):
    """Otherwise the page says "The coach is writing your question" first, and reads it out."""
    [cells] = add_parts(server)
    post(server, "api/start", part_id=cells, type="round")
    model.bad_questions = 3
    for _ in range(3):
        server.worker.step()
    with urlopen(f"{server.url}api/study") as reply:
        now = json.load(reply)
    assert now["run"]["stuck"]
    assert post(server, "api/open", part_id=cells) == now
    assert post(server, "api/start", part_id=cells, type="round") == now


def test_an_answer_that_the_coach_cannot_grade(open_page, server, model):
    [cells] = add_parts(server, kind="typed", size=5)
    go_to(server, cells, position=0)
    page = open_page()
    button(page, "Continue with Cells").click()
    field(page).fill("right")
    button(page, "Check my answer").click()
    expect(page.locator(".waiting")).to_be_visible()
    model.bad_grades = 1
    server.worker.step()
    ask_again(page)
    expect(page.locator(".verdict")).to_contain_text(
        "The coach could not grade this answer. Compare it with your notes, and change the grade "
        "if you were right."
    )
    button(page, "I was right, change the grade").click()
    expect(page.locator(".verdict")).not_to_contain_text("could not grade")
    assert saved_answers(server) == [("right", 1)]


# 7. What a screen reader says


def test_criterion_7_nothing_is_said_twice_after_a_look_at_another_screen(open_page, server):
    add_parts(server, kind="typed", Cells=2)
    page = open_page()
    button(page, "Start Cells").click()
    button(page, "Start the round").click()
    expect(page.locator(".waiting")).to_be_visible()
    heard = listen(page)
    assert heard() == [WRITING]

    sent = []
    page.on("request", lambda request: sent.append(request.url.removeprefix(page.url)))

    def look_at_topics(while_away=lambda: None):
        button(page, "Topics").click()
        expect(heading(page, "What do you want to study?")).to_be_visible()
        let_the_page_work(page)
        while_away()
        sent.clear()
        page.clock.run_for(5000)
        let_the_page_work(page)
        assert sent == [], "Topics does not ask for the question"
        with page.expect_response("**/api/study"):
            button(page, "Question").click()
        let_the_page_work(page)

    look_at_topics()
    expect(page.locator(".waiting")).to_have_text(WRITING)
    assert heard() == []
    look_at_topics(while_away=server.worker.step)
    expect(field(page)).to_be_visible()
    assert heard() == ["The question is ready."]
    field(page).fill("wrong")
    button(page, "Check my answer").click()
    expect(page.locator(".waiting")).to_have_text(READING)
    assert heard() == [READING]
    look_at_topics()
    assert heard() == []
    look_at_topics(while_away=server.worker.step)
    expect(page.locator(".verdict")).to_contain_text("Not correct")
    assert heard() == ["Not correct. The right answer is: right"]
    look_at_topics()
    assert heard() == []


def test_criterion_7_each_problem_in_a_run_is_read_out_once(open_page, server, model):
    """Also if "The coach has a problem" is the title of both, because the text says what to do."""
    add_parts(server)
    page = open_page()
    button(page, "Start Cells").click()
    button(page, "Start the round").click()
    expect(page.locator(".waiting")).to_have_text(WRITING)
    heard = listen(page)
    assert heard() == [WRITING]
    for reason, detail, title, text, _ in PROBLEMS:
        set_problem(server, model, reason, detail)
        words = []
        for _ in range(2):
            ask_again(page)
            words += heard()
        expect(notice(page)).to_contain_text(text)
        assert words == [f"{title}. {text}"]


def test_criterion_7_stop_does_not_hide_what_is_wrong_with_ollama(open_page, server, model):
    """Two messages come at once: "Saved. ..." and the one at the top of Topics."""
    [cells] = add_parts(server, size=5)
    go_to(server, cells, position=0)
    page = open_page()
    button(page, "Continue with Cells").click()
    expect(question(page)).to_be_visible()
    heard = listen(page)
    set_problem(server, model, "not_running")
    option(page, "right").click()
    expect(button(page, "Next question")).to_be_visible()
    assert heard() == ["Correct."]

    button(page, "Stop").click()
    expect(notice(page)).to_contain_text("Ollama is not running")
    words = heard()
    for _ in range(3):
        ask_again(page, "api/model", 1000)
        words += heard()
    words = " ".join(words)
    assert words.count("Saved. The Question tab goes on right here.") == 1
    assert words.count("Ollama is not running.") == 1, words


def test_criterion_7_the_line_moves_only_if_the_student_wants_it(open_page, server):
    add_parts(server)
    page = open_page()
    button(page, "Start Cells").click()
    button(page, "Start the round").click()
    line = page.locator(".waiting i")
    expect(line).to_be_visible()
    for wish, moving in [("no-preference", 1), ("reduce", 0)]:
        page.emulate_media(reduced_motion=wish)
        assert line.evaluate("line => line.getAnimations().length") == moving


# Two windows, and notes that change in the middle


def test_every_button_of_an_old_page_shows_what_is_there_now(open_page, server, expected_errors):
    """With keys, because a click waits for the next picture, and one page is behind the other."""
    [cells] = add_parts(server, kind="mix", size=5)
    go_to(server, cells, position=0)
    old, new = open_page(), open_page()
    for page in (old, new):
        button(page, "Continue with Cells").press("Enter")
        expect(question(page)).to_be_visible()

    def go_on_in_the_new_page():
        wait_for(new, last_button(new))
        last_button(new).press("Enter")
        let_the_page_work(new)

    option(new, "right").press("Enter")
    option(old, "wrong 1").press("Enter")  # the first answer stays, and the old page shows it
    expect(old.locator(".option.right")).to_contain_text("right")
    expect(old.locator(".option.wrong")).to_have_count(0)
    go_on_in_the_new_page()
    expect(place(new)).to_have_text("Question 2 of 5")
    button(old, "That was a misclick").press("Enter")  # too late
    expect(place(old)).to_have_text("Question 2 of 5")
    assert saved_answers(server) == [("1", 1)]
    expected_errors.append("409")

    button(new, "I don't know").press("Enter")
    button(old, "I don't know").press("Enter")
    expect(button(old, "Next question")).to_be_visible()
    go_on_in_the_new_page()
    expect(place(new)).to_have_text("Question 3 of 5")
    button(old, "Next question").press("Enter")  # left already, so nothing is skipped
    expect(place(old)).to_have_text("Question 3 of 5")
    assert read(server.data, "SELECT position FROM rounds") == [(2,)]


@pytest.mark.parametrize("waits_for", ["question", "grade"])
def test_notes_that_are_replaced_or_deleted_while_the_coach_works(
    open_page, server, model, waits_for
):
    [cells] = add_parts(server, kind="typed", size=5)
    page = open_page()
    button(page, "Start Cells").click()
    button(page, "Start the round").click()
    expect(page.locator(".waiting")).to_have_text(WRITING)
    if waits_for == "grade":
        server.worker.step()
        ask_again(page)
        field(page).fill("right")
        button(page, "Check my answer").click()
        expect(page.locator(".waiting")).to_have_text(READING)
    save_notes(server.data, MODEL, DAY, make_notes(Cells=3), "new.md", replace=True)
    ask_again(page)
    expect(page.locator(".points li")).to_have_count(3)
    expect(main(page)).to_contain_text("The round has 3 questions.")

    # The topic is deleted while the model writes the first question.
    button(page, "Start the round").click()
    expect(page.locator(".waiting")).to_have_text(WRITING)
    model.while_writing = lambda: delete_topic(server.data, MODEL, DAY, 1)
    server.worker.step()
    ask_again(page)
    expect(heading(page, "No question open")).to_be_visible()
    assert read(server.data, "SELECT * FROM questions") == []


@pytest.mark.parametrize("name", ["Explain and try again", "Next: Plants"])
def test_a_topic_that_is_deleted_while_its_result_is_on_the_screen(
    open_page, server, expected_errors, name
):
    cells, _ = add_parts(server, size=5, Cells=5, Plants=5)
    right = 5 if name.startswith("Next") else 0
    go_to(server, cells, position=4, right=right)
    page = open_page()
    button(page, "Continue with Cells").click()
    give_answer(page, right=right == 5)
    button(page, "See the result").click()
    expect(page.locator(".big")).to_have_text(f"{right} of 5")
    delete_topic(server.data, MODEL, DAY, 1)
    button(page, name).click()
    title = "Study from your own notes" if name == "Later" else "No question open"
    expect(page.locator("h1")).to_have_text(title)
    expect(toast(page)).to_be_hidden()
    if name.startswith("Explain"):
        expected_errors.append("404")


# Words that are difficult


def test_difficult_answers_are_shown_as_they_were_written(open_page, server, expected_errors):
    [cells] = add_parts(server, kind="typed", size=5)
    go_to(server, cells, position=0)
    page = open_page(width=380, height=480)
    button(page, "Continue with Cells").click()
    expect(field(page)).to_be_visible()
    for number, text in enumerate([
        "\U0001f331" * 2000,  # each one is 1 character for the student, and 2 for JavaScript
        "التمثيل الضوئي يحدث في البلاستيدات <b>&amp;</b>",
        "</textarea><script>document.title = 1</script>",
        "m * a\n\n  \"F\" \\ 'f' \U0001f468\u200d\U0001f469\u200d\U0001f467",
    ], start=1):
        expect(place(page)).to_have_text(f"Question {number} of 5")
        if number == 1:
            field(page).fill(text + "!")
            button(page, "Check my answer").click()
            expect(toast(page)).to_have_text("That is too long. Use at most 2,000 characters.")
            expected_errors.append("400")
        field(page).fill(f"  {text}\n")
        field(page).press("Enter")
        expect(page.locator(".written")).to_be_visible()
        assert page.locator(".written").evaluate("element => element.textContent") == text
        server.worker.step()
        ask_again(page)
        expect(button(page, "Next question")).to_be_in_viewport(ratio=1)
        assert main(page).evaluate("main => main.scrollWidth - main.clientWidth") == 0
        last_button(page).press("Enter")
    expect(page).to_have_title("Study Coach")


def test_two_equal_questions_and_two_equal_options(open_page, server):
    """The program looks at the place of an option and at the number of a question, not at words."""
    [cells] = add_parts(server, size=5)
    go_to(server, cells, position=0)
    options = [{"text": "the same", "why": why} for why in ("Reason A.", None, "Reason C.", "No.")]
    with server.data.transaction() as connection:
        connection.execute("UPDATE questions SET question = 'What?', options = ?",
                           (json.dumps(options),))
    page = open_page()
    button(page, "Continue with Cells").click()
    expect(question(page)).to_be_focused()
    page.keyboard.press("3")
    expect(page.locator(".option").nth(2)).to_contain_text("Reason C.")
    expect(page.locator(".option").nth(1)).to_have_text("✓the same")
    page.keyboard.press("Enter")
    expect(place(page)).to_have_text("Question 2 of 5")
    expect(question(page)).to_be_focused()
    page.keyboard.press("2")
    expect(page.get_by_role("img", name="Question 2 of 5, 1 right, 1 wrong")).to_be_visible()


# Little room


@pytest.mark.parametrize("height", [480, 380], ids=["only main scrolls", "the whole page scrolls"])
def test_each_new_place_begins_at_its_top(open_page, server, height):
    """With a height of 380, this is the usual window of 1100 x 800 with everything at 200 %."""
    [cells] = add_parts(server, size=5, Cells=20)
    go_to(server, cells, position=3)
    page = open_page(width=542, height=height)
    button(page, "Continue with Cells").click()
    out_of_view = []

    def go_to_a_new_place(name, first_words):
        """Click on the button. The first words of the new place must be in view then."""
        page.clock.run_for(500)
        button(page, name).click()
        expect(first_words).to_be_visible()  # only says that they are there
        let_the_page_work(page)
        top = first_words.bounding_box()["y"]
        if not 0 <= top < height:
            out_of_view.append((name, top))

    option(page, "wrong 1").click()
    go_to_a_new_place("Next question", page.get_by_text("Question 5 of 5"))
    option(page, "wrong 1").click()
    go_to_a_new_place("See the result", page.locator(".big"))
    go_to_a_new_place("Explain and try again", heading(page, "What went wrong"))
    write_all(server.data)
    go_to_a_new_place("Start a fresh round", page.get_by_text("Question 1 of 5"))
    assert out_of_view == []
