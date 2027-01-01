"""The page when something does not go as planned: impatient clicks, files that cannot be used, late
replies, a second window, high contrast, and a window with little room.
"""

import base64
import re

import pytest
from playwright.sync_api import expect
from window_fakes import (
    DAY,
    MODEL,
    THEMES,
    add_notes,
    button,
    dialog,
    finish_run,
    hold,
    let_go,
    let_the_page_work,
    make_notes,
    read,
    type_notes,
)

from window.topics import delete_topic, save_notes

NOTES = make_notes(Cells=3)


def field(page):
    return page.get_by_label("Or paste them here")


def found(page):
    return page.locator("#found")


def spoken(page):
    return page.locator("#spoken")


def toast(page):
    return page.locator("#toast")


def middle_of(box):
    return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2


def list_requests(page):
    """Return a list that gets the path of every request from now on."""
    sent = []
    page.on("request", lambda request: sent.append(request.url.removeprefix(page.url)))
    return sent


def count_colors(page, x, y, width, height):
    """Return how many colors can be seen in a piece of the window."""
    picture = page.screenshot(clip={"x": x, "y": y, "width": width, "height": height})
    return page.evaluate(
        """async (picture) => {
            const image = new Image();
            image.src = "data:image/png;base64," + picture;
            await image.decode();
            const drawing = new OffscreenCanvas(image.width, image.height).getContext("2d");
            drawing.drawImage(image, 0, 0);
            const pixels = drawing.getImageData(0, 0, image.width, image.height).data;
            return new Set(new Uint32Array(pixels.buffer)).size;
        }""",
        base64.b64encode(picture).decode(),
    )


# Impatient clicks. Playwright counts the clicks itself, so `click_count=2` is the second click of a
# double click, also if the first one has changed the page in the meantime.


def test_a_double_click_opens_a_dialog_and_it_stays_open(open_page, server):
    """The second click hits the place next to the new dialog."""
    add_notes(server.data, Cells=3)
    page = open_page()
    for name in ["Add notes", "Settings", "Delete this topic"]:
        button(page, name).dblclick()
        let_the_page_work(page)
        assert dialog(page).is_visible(), name
        page.keyboard.press("Escape")


@pytest.mark.parametrize("way", [0, 3, 15])
def test_a_double_click_does_not_delete_a_topic(open_page, server, way):
    """In a narrow window, the second click can hit "Delete this topic" in the new dialog.

    If the mouse moves 3 pixels in between, Edge counts two single clicks.
    """
    add_notes(server.data, Cells=3, Plants=3, Fungi=3)
    page = open_page(width=380, height=700)
    link = button(page, "Delete this topic")
    link.click()
    confirm = dialog(page).get_by_role("button", name="Delete this topic").bounding_box()
    page.keyboard.press("Escape")

    # Scroll until the link is where the button of the dialog will be.
    page.locator("main").evaluate(
        "(main, way) => { main.scrollTop += way; }", link.bounding_box()["y"] - confirm["y"]
    )
    x, y = middle_of(link.bounding_box())
    assert confirm["x"] < x < confirm["x"] + confirm["width"]
    assert confirm["y"] < y < confirm["y"] + confirm["height"]

    sent = list_requests(page)
    page.mouse.click(x, y)
    page.mouse.move(x + way, y)
    page.mouse.down(click_count=1 if way else 2)
    page.mouse.up(click_count=1 if way else 2)
    page.evaluate("async () => (await fetch('api/home')).text()")  # the earlier requests are seen
    assert "api/topics/delete" not in sent
    expect(button(page, "Keep it")).to_be_visible()


def test_a_moved_double_click_next_to_a_new_dialog_does_not_close_it(open_page):
    page = open_page()
    x, y = middle_of(button(page, "Settings").bounding_box())
    page.mouse.click(x, y)
    page.mouse.click(x + 3, y)
    let_the_page_work(page)
    expect(button(page, "Done")).to_be_visible()

    page.clock.run_for(500)  # now it is not a double click any more
    page.mouse.click(x + 3, y)
    expect(dialog(page)).to_be_hidden()


def test_a_late_close_event_does_not_empty_the_next_dialog(open_page):
    """The browser sends `close` with its next picture. By then, another dialog can be open."""
    page = open_page()
    button(page, "Settings").click()
    page.evaluate("document.querySelector('dialog').dispatchEvent(new Event('close'))")
    expect(button(page, "Done")).to_be_visible()


@pytest.mark.parametrize("old_parts, hits_the_button", [(1, False), (45, True)])
def test_a_double_click_does_not_replace_notes(
    open_page, server, expected_errors, old_parts, hits_the_button
):
    """If many parts are removed, "Replace the notes" is exactly where "Add this topic" was.

    With few parts, the second click hits the place below the new question.
    """
    add_notes(server.data, **{"Long" * 10 + str(number): 1 for number in range(old_parts)})
    page = open_page()
    button(page, "Add notes").click()
    type_notes(page, NOTES)
    expect(button(page, "Add this topic")).to_be_enabled()
    x, y = middle_of(button(page, "Add this topic").bounding_box())
    page.mouse.click(x, y)
    expect(button(page, "Cancel")).to_be_focused()
    hit = page.evaluate("([x, y]) => document.elementFromPoint(x, y).innerText", [x, y])
    assert (hit == "Replace the notes") == hits_the_button

    page.mouse.down(click_count=2)
    page.mouse.up(click_count=2)
    page.evaluate("async () => (await fetch('api/home')).text()")
    expect(button(page, "Cancel")).to_be_visible()
    assert read(server.data, "SELECT count(*) FROM parts") == [(old_parts,)]
    expected_errors.append("409")


def test_marking_text_beyond_the_edge_does_not_close_the_dialog(open_page):
    page = open_page()
    button(page, "Add my notes").click()
    field(page).fill(NOTES)
    box = field(page).bounding_box()
    page.mouse.move(box["x"] + 60, box["y"] + 30)
    page.mouse.down()
    page.mouse.move(10, 300, steps=3)
    page.mouse.up()
    let_the_page_work(page)
    assert dialog(page).is_visible()


# When notes can be saved


@pytest.mark.parametrize("content", [b"", b"  \r\n\r\n"], ids=["empty", "only spaces"])
def test_an_empty_file_says_so_and_the_text_stays(open_page, content, expected_errors):
    page = open_page()
    button(page, "Add my notes").click()
    type_notes(page, NOTES)
    expect(button(page, "Add this topic")).to_be_enabled()
    file = {"name": "New Text Document.txt", "mimeType": "text/plain", "buffer": content}
    page.get_by_label("Choose a file").set_input_files(file)
    expect(found(page)).to_have_text("This file is empty.")
    expect(field(page)).to_have_value(NOTES)

    # The box does not show what is in the field, so the notes cannot be saved until it does.
    expect(button(page, "Add this topic")).to_be_disabled()
    button(page, "Close").click()
    button(page, "Add my notes").click()
    expect(found(page)).to_contain_text("Cells: 3 facts")
    expect(button(page, "Add this topic")).to_be_enabled()
    expected_errors.append("400")


def test_notes_are_not_saved_before_the_dialog_has_shown_them(open_page):
    page = open_page()
    button(page, "Add my notes").click()
    type_notes(page, NOTES)
    expect(found(page)).to_contain_text("Biology")
    page.route("**/api/notes/check", lambda route: None)  # the program is slow with the next notes
    sent = list_requests(page)
    field(page).fill("# Chemistry\n## Atoms\n- Atoms have a small nucleus.")
    button(page, "Add this topic").click(force=True)  # does not wait until the button is on
    page.evaluate("async () => (await fetch('api/home')).text()")  # the earlier requests are seen
    assert "Chemistry" not in found(page).inner_text()
    assert "api/notes/save" not in sent


def test_a_check_of_the_text_before_the_last_key_does_not_count(open_page):
    page = open_page()
    button(page, "Add my notes").click()
    with hold(page, "api/notes/check") as waiting:
        type_notes(page, NOTES)
    field(page).press("x")
    let_go(page, waiting)
    expect(found(page)).to_have_text("The coach shows here what it found in your notes.")
    expect(button(page, "Add this topic")).to_be_disabled()


def test_notes_can_be_saved_if_only_the_check_has_failed(open_page, server, expected_errors):
    page = open_page()
    button(page, "Add my notes").click()
    page.route("**/api/notes/check", lambda route: route.abort(), times=1)
    type_notes(page, NOTES)
    expect(found(page)).to_contain_text("Study Coach does not answer.")
    button(page, "Add this topic").click()
    expect(button(page, "Start Cells")).to_be_focused()
    expected_errors.append("net::ERR_FAILED")


def test_a_program_that_does_not_answer_keeps_the_notes(open_page, expected_errors):
    page = open_page()
    button(page, "Add my notes").click()
    type_notes(page, NOTES)
    expect(button(page, "Add this topic")).to_be_enabled()
    page.route("**/api/**", lambda route: route.abort())
    button(page, "Add this topic").click()
    expect(page.locator(".dialog-error")).to_contain_text("Study Coach does not answer.")
    expect(field(page)).to_have_value(NOTES)
    page.unroute("**/api/**")
    button(page, "Add this topic").click()
    expect(button(page, "Start Cells")).to_be_focused()
    expected_errors.append("net::ERR_FAILED")


# Late replies. In the meantime, the student has gone on.


def test_a_late_reply_to_delete_does_not_close_the_next_dialog(open_page, server):
    add_notes(server.data, Cells=3)
    page = open_page()
    button(page, "Delete this topic").click()
    with hold(page, "api/topics/delete") as waiting:
        dialog(page).get_by_role("button", name="Delete this topic").click()
    page.keyboard.press("Escape")
    button(page, "Add notes").click()
    type_notes(page, NOTES)
    let_go(page, waiting)
    expect(toast(page)).to_have_text('"Biology" is deleted.')
    expect(field(page)).to_have_value(NOTES)
    expect(field(page)).to_be_focused()
    page.keyboard.press("Escape")
    expect(button(page, "Add my notes")).to_be_focused()  # "Add notes" is gone with the topic


def test_a_late_error_does_not_appear_in_another_dialog(open_page, server, expected_errors):
    add_notes(server.data, Cells=3)
    page = open_page()
    button(page, "Delete this topic").click()
    with hold(page, "api/topics/delete") as waiting:
        dialog(page).get_by_role("button", name="Delete this topic").click()
    page.keyboard.press("Escape")
    button(page, "Add notes").click()
    waiting[0].abort()
    expect(toast(page)).to_contain_text("Study Coach does not answer.")
    expect(toast(page)).to_be_visible()
    expect(page.locator(".dialog-error")).to_be_hidden()
    expected_errors.append("net::ERR_FAILED")


def test_the_question_about_replacing_does_not_come_into_the_settings(
    open_page, server, expected_errors
):
    add_notes(server.data, Cells=3)
    page = open_page()
    button(page, "Add notes").click()
    type_notes(page, NOTES)
    expect(button(page, "Add this topic")).to_be_enabled()
    with hold(page, "api/notes/check") as waiting:
        button(page, "Add this topic").click()
    page.keyboard.press("Escape")
    button(page, "Settings").click()
    let_go(page, waiting)
    expect(page.get_by_role("dialog", name="Settings")).to_be_visible()
    expected_errors.append("409")


def test_a_file_that_is_chosen_during_a_save_is_kept(open_page):
    page = open_page()
    button(page, "Add my notes").click()
    type_notes(page, NOTES)
    expect(button(page, "Add this topic")).to_be_enabled()
    waiting = []  # not hold(), which can hold only one request at a time
    page.route(re.compile("api/notes/(save|read)$"), waiting.append)
    with page.expect_request("**/api/notes/save"):
        button(page, "Add this topic").click()
    page.keyboard.press("Escape")
    button(page, "Add my notes").click()
    content = make_notes(Plants=3).encode()
    with page.expect_request("**/api/notes/read"):
        page.set_input_files("#file", {"name": "next.md", "mimeType": "", "buffer": content})
    let_the_page_work(page)
    saving, reading = waiting
    let_go(page, [saving])
    expect(toast(page)).to_have_text('"Biology" is added.')
    let_go(page, [reading])
    expect(field(page)).to_have_value(make_notes(Plants=3))
    expect(found(page)).to_contain_text("Plants")


def test_text_that_is_written_during_a_save_is_kept(open_page):
    page = open_page()
    button(page, "Add my notes").click()
    type_notes(page, NOTES)
    expect(button(page, "Add this topic")).to_be_enabled()
    with hold(page, "api/notes/save") as waiting:
        button(page, "Add this topic").click()
    # A check that is finished in the meantime does not switch the button on.
    type_notes(page, NOTES + "\n- Cells fact number 4")
    expect(found(page)).to_contain_text("Cells: 4 facts")
    expect(button(page, "Add this topic")).to_be_disabled()

    let_go(page, waiting)
    expect(button(page, "Start Cells")).to_be_focused()
    button(page, "Add notes").click()
    expect(field(page)).to_have_value(NOTES + "\n- Cells fact number 4")


def test_notes_that_are_saved_disappear_from_a_dialog_that_was_opened_again(open_page):
    page = open_page()
    button(page, "Add my notes").click()
    type_notes(page, NOTES)
    expect(button(page, "Add this topic")).to_be_enabled()
    with hold(page, "api/notes/save") as waiting:
        button(page, "Add this topic").click()
    page.keyboard.press("Escape")
    button(page, "Add my notes").click()
    expect(field(page)).to_have_value(NOTES)
    let_go(page, waiting)
    expect(toast(page)).to_have_text('"Biology" is added.')
    expect(field(page)).to_have_value("")
    expect(button(page, "Add this topic")).to_be_disabled()


def test_a_dialog_that_is_closed_says_nothing_more(open_page):
    page = open_page()
    button(page, "Add my notes").click()
    with hold(page, "api/notes/check") as waiting:
        type_notes(page, NOTES)
    page.keyboard.press("Escape")
    let_go(page, waiting)
    page.clock.run_for(1000)  # a screen reader gets a text a moment later, see speak()
    expect(spoken(page)).to_have_text("")


def test_a_screen_without_a_change_is_not_drawn_again(open_page, server):
    """Otherwise a click would be lost: the button would be another one when the mouse lets go."""
    add_notes(server.data, Cells=3)
    page = open_page()
    button(page, "Add notes").hover()
    page.mouse.down()
    with page.expect_request_finished(lambda request: request.url.endswith("api/home")):
        page.evaluate("window.dispatchEvent(new Event('focus'))")
    let_the_page_work(page)
    page.mouse.up()
    expect(page.get_by_role("dialog", name="Add notes")).to_be_visible()


# Settings that are on their way to the program


def test_a_new_setting_counts_before_it_is_saved(open_page, server):
    page = open_page()
    button(page, "Settings").click()
    with hold(page, "api/settings") as waiting:
        dialog(page).get_by_label("Daylight").click()
    button(page, "Done").click()
    button(page, "Settings").click()
    expect(dialog(page).get_by_label("Daylight")).to_be_checked()
    expect(page.locator("body")).to_have_css("--bg", "#ffffff")

    dialog(page).get_by_label("15", exact=True).click()
    button(page, "Done").click()
    button(page, "Add my notes").click()
    type_notes(page, make_notes(Cells=12))
    expect(found(page)).to_contain_text("Parts with fewer than 15 facts get shorter rounds")
    page.keyboard.press("Escape")

    with page.expect_request_finished(lambda request: '"size":15' in (request.post_data or "")):
        waiting[0].continue_()
    let_the_page_work(page)
    assert read(server.data, "SELECT theme, size FROM settings") == [("daylight", 15)]
    button(page, "Settings").click()
    expect(dialog(page).get_by_label("Daylight")).to_be_checked()
    expect(dialog(page).get_by_label("15", exact=True)).to_be_checked()


@pytest.mark.parametrize("is_open_again", [True, False])
def test_a_setting_that_cannot_be_saved_goes_back_later(
    open_page, expected_errors, is_open_again
):
    page = open_page()
    button(page, "Settings").click()
    with hold(page, "api/settings") as waiting:
        dialog(page).get_by_label("Daylight").click()
    button(page, "Done").click()
    if is_open_again:
        button(page, "Settings").click()
    waiting[0].abort()
    message = page.locator(".dialog-error") if is_open_again else toast(page)
    expect(message).to_contain_text("Study Coach does not answer.")
    expect(page.locator("body")).to_have_css("--bg", "#12141f")
    if not is_open_again:
        button(page, "Settings").click()
    expect(dialog(page).get_by_label("Late night")).to_be_checked()
    expected_errors.append("net::ERR_FAILED")


def test_an_error_about_an_older_setting_does_not_matter(open_page, server, expected_errors):
    page = open_page()
    button(page, "Settings").click()
    with hold(page, "api/settings") as waiting:
        dialog(page).get_by_label("Daylight").click()
    dialog(page).get_by_label("Sakura").click()
    with page.expect_response("**/api/settings"):
        waiting[0].abort()
    let_the_page_work(page)
    expect(page.locator(".dialog-error")).to_be_hidden()
    expect(dialog(page).get_by_label("Sakura")).to_be_checked()
    expect(page.locator("body")).to_have_css("--bg", "#ffeef2")
    assert read(server.data, "SELECT theme FROM settings") == [("sakura",)]
    expected_errors.append("net::ERR_FAILED")


# A second window, which has deleted the topic


def test_replacing_a_topic_that_is_gone_adds_it(open_page, server, expected_errors):
    add_notes(server.data, Cells=3)
    page = open_page()
    button(page, "Add notes").click()
    type_notes(page, make_notes(Cells=4))
    button(page, "Add this topic").click()
    expect(button(page, "Cancel")).to_be_focused()

    other = open_page()
    button(other, "Delete this topic").click()
    dialog(other).get_by_role("button", name="Delete this topic").click()
    expect(other.locator("h1")).to_have_text("Study from your own notes")

    button(page, "Replace the notes").click()
    expect(dialog(page)).to_be_hidden()
    expect(button(page, "Start Cells")).to_be_focused()
    expect(toast(page)).to_have_text('"Biology" is added.')
    expected_errors.append("409")


def test_a_topic_that_is_deleted_before_the_question_is_added_at_once(
    open_page, server, expected_errors
):
    add_notes(server.data, Cells=3)
    page = open_page()
    button(page, "Add notes").click()
    type_notes(page, make_notes(Cells=4))
    expect(button(page, "Add this topic")).to_be_enabled()
    with hold(page, "api/notes/check") as waiting:
        button(page, "Add this topic").click()
    delete_topic(server.data, MODEL, DAY, 1)
    let_go(page, waiting)
    expect(button(page, "Start Cells")).to_be_focused()
    assert read(server.data, "SELECT count(*) FROM facts") == [(4,)]
    expected_errors.append("409")


def test_deleting_a_topic_that_is_gone(open_page, server):
    add_notes(server.data, Cells=3)
    page, other = open_page(), open_page()
    for one in (page, other):
        button(one, "Delete this topic").click()
    dialog(other).get_by_role("button", name="Delete this topic").click()
    expect(other.locator("h1")).to_have_text("Study from your own notes")

    # The window gets the focus, so the page asks for the topics again.
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    expect(page.locator("h1")).to_have_text("Study from your own notes")
    dialog(page).get_by_role("button", name="Delete this topic").click()
    expect(dialog(page)).to_be_hidden()
    expect(button(page, "Add my notes")).to_be_focused()


# The focus after "Try again"


@pytest.mark.parametrize("has_a_main_button", [True, False])
def test_the_focus_after_try_again(open_page, server, expected_errors, has_a_main_button):
    [cells] = add_notes(server.data, Cells=10)
    if not has_a_main_button:
        finish_run(server.data, cells, "round", right=10)  # all parts are mastered
    with server.data.transaction() as connection:
        connection.execute("ALTER TABLE topics RENAME TO hidden")
    page = open_page()
    button(page, "Try again").focus()
    with page.expect_response("**/api/home"):
        page.keyboard.press("Enter")
    let_the_page_work(page)
    expect(button(page, "Try again")).to_be_focused()  # it has failed again

    with server.data.transaction() as connection:
        connection.execute("ALTER TABLE hidden RENAME TO topics")
    page.keyboard.press("Enter")
    expect(page.locator("#topic-name")).to_have_text("Biology")
    place = button(page, "Start Cells") if has_a_main_button else page.get_by_role("main")
    expect(place).to_be_focused()
    expected_errors += ["500", "500"]


# Contrast


@pytest.mark.parametrize("colors", ["light", "dark"])
def test_high_contrast_shows_buttons_bars_and_dialogs(open_page, server, colors):
    """Windows removes backgrounds and shadows. Without a border, only the text would be left."""
    cells, _ = add_notes(server.data, Cells=10, Plants=10)
    finish_run(server.data, cells, "round", right=9)
    page = open_page()
    page.emulate_media(forced_colors="active", color_scheme=colors, reduced_motion="reduce")

    main = page.locator("#main-button").bounding_box()
    _, y = middle_of(main)
    assert count_colors(page, main["x"] - 6, y, 16, 4) > 1, "The main button has no edge."

    full, empty = [bar.bounding_box() for bar in page.locator(".part .bar").all()]
    for bar in (full, empty):
        x, y = bar["x"] + bar["width"] * 0.9, bar["y"] - 3  # the line begins above the bar
        assert count_colors(page, x - 6, y, 12, 1) > 1, "There is no line at 90 %."
        assert count_colors(page, bar["x"] + 50, bar["y"] - 2, 1, 14) > 1, "The bar has no edge."
    inside = [page.screenshot(clip={"x": bar["x"] + 50, "y": bar["y"] + 3, "width": 4, "height": 4})
              for bar in (full, empty)]
    assert inside[0] != inside[1], "A full bar looks like an empty one."

    button(page, "Settings").click()
    chosen, other = [tile.bounding_box() for tile in page.locator(".tile").all()[:2]]
    for tile, is_chosen in ((chosen, True), (other, False)):
        _, y = middle_of(tile)
        has_a_frame = count_colors(page, tile["x"] - 6, y, 6, 1) > 1
        assert has_a_frame == is_chosen, "The chosen theme cannot be told from the others."
    button(page, "Done").click()

    button(page, "Delete this topic").click()
    box = dialog(page).bounding_box()
    _, y = middle_of(box)
    edge = page.screenshot(clip={"x": box["x"], "y": y, "width": 1, "height": 1})
    inner = page.screenshot(clip={"x": box["x"] + 5, "y": y, "width": 1, "height": 1})
    assert edge != inner, "The dialog has no edge."


def test_the_example_in_the_field_can_be_read_in_every_theme(open_page):
    """Against what is behind it: the field on the dialog, and white or black behind the dialog."""
    page = open_page()
    button(page, "Add my notes").click()
    colors = page.evaluate(
        """async (themes) => {
            const { applyTheme } = await import(new URL("theme.js", location.href).href);
            const field = document.getElementById("notes");
            return themes.map((theme) => {
                document.documentElement.dataset.theme = theme;
                applyTheme();
                return [
                    getComputedStyle(field, "::placeholder").color,
                    getComputedStyle(field).backgroundColor,
                    getComputedStyle(document.querySelector("dialog")).backgroundColor,
                ];
            });
        }""",
        list(THEMES),
    )
    for theme, (text, *layers) in zip(THEMES, colors):
        for behind in ([255, 255, 255], [0, 0, 0]):
            for layer in reversed(layers):
                behind = lay_over(layer, behind)
            assert contrast(lay_over(text, behind), behind) >= 4.5, theme


def lay_over(color, behind):
    """`color` is like "rgb(18, 20, 31)" or "rgba(18, 20, 31, 0.5)"."""
    *color, share = [float(number) for number in re.findall(r"[\d.]+", color)] + [1.0]
    if len(color) == 4:
        *color, share = color
    return [top * share + below * (1 - share) for top, below in zip(color, behind)]


def contrast(one, two):
    """The formula of WCAG, from 1 to 21."""
    def luminance(color):
        red, green, blue = [
            value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4
            for value in (channel / 255 for channel in color)
        ]
        return 0.2126 * red + 0.7152 * green + 0.0722 * blue

    darker, brighter = sorted([luminance(one), luminance(two)])
    return (brighter + 0.05) / (darker + 0.05)


# What stays in view


def test_add_notes_has_its_own_place_if_there_is_one_column(open_page, server):
    add_notes(server.data, **{f"Part{number}": 3 for number in range(3)})
    page = open_page()
    for width in (380, 800):
        page.set_viewport_size({"width": width, "height": 700})
        topic, add = page.locator(".topic").bounding_box(), button(page, "Add notes").bounding_box()
        assert topic["y"] + topic["height"] <= add["y"], width


@pytest.mark.parametrize("width, height", [(380, 700), (1100, 800)])
def test_nothing_is_cut_in_half_by_the_main_button(open_page, server, width, height):
    """Behind it is a strip in one color, as wide as the card and down to the end of `main`."""
    add_notes(server.data, **{f"Part{number}": 3 for number in range(30)})
    page = open_page(width=width, height=height)
    page.emulate_media(contrast="more", reduced_motion="reduce")  # one plain color, no picture
    page.locator("main").evaluate("main => { main.scrollTop = 200; }")
    strip = page.locator("#main-button").locator("..").bounding_box()
    card, main = page.locator(".card").bounding_box(), page.locator("main").bounding_box()
    assert (strip["x"], strip["width"]) == (card["x"], card["width"])
    assert strip["y"] + strip["height"] == main["y"] + main["height"]

    start = page.locator("#main-button").bounding_box()
    right = start["x"] + start["width"] + 30  # without the shadow of the button
    width_of_the_rest = strip["x"] + strip["width"] - right - 30
    assert count_colors(page, right, strip["y"], width_of_the_rest, strip["height"]) == 1


def test_everything_can_be_reached_in_a_very_low_window(open_page, server):
    """The smallest window with text at 200 %. There is no room for anything that stays in view."""
    add_notes(server.data, **{f"Part{number}": 3 for number in range(5)})
    page = open_page(width=182, height=221)
    expect(page.locator("h1")).to_be_attached()
    assert page.evaluate("scrollY") == 0

    def assert_each_button_can_be_seen(place):
        """Scroll to it. Then nothing else is where its middle is."""
        for one in place.get_by_role("button").all():
            one.evaluate("button => button.scrollIntoView({ block: 'center' })")
            assert one.evaluate(
                """button => {
                    const { x, y, width, height } = button.getBoundingClientRect();
                    const hit = document.elementFromPoint(x + width / 2, y + height / 2);
                    return button.contains(hit);
                }"""
            ), one.inner_text()

    assert_each_button_can_be_seen(page.locator("#app"))
    # The whole page scrolls. Otherwise `main` would have only the room that the others leave.
    assert page.get_by_role("main").evaluate("main => main.scrollHeight === main.clientHeight")
    button(page, "Add notes").click()
    assert_each_button_can_be_seen(dialog(page))
    positions = page.locator("nav, main, main *, dialog *").evaluate_all(
        "elements => elements.map(element => getComputedStyle(element).position)"
    )
    assert not {"sticky", "fixed"} & set(positions)


def test_the_buttons_of_the_dialog_stay_in_view(open_page):
    page = open_page()
    button(page, "Add my notes").click()
    type_notes(page, make_notes(**{f"Part{number}": 3 for number in range(20)}))
    expect(button(page, "Add this topic")).to_be_enabled()
    for width, height in [(1100, 800), (380, 700), (364, 441)]:
        page.set_viewport_size({"width": width, "height": height})
        assert_the_buttons_of_the_dialog_are_in_view(page)


def test_done_stays_in_view_in_the_settings(open_page):
    page = open_page()
    button(page, "Settings").click()
    expect(button(page, "Done")).to_be_focused()
    expect(page.locator("#dialog-title")).to_be_in_viewport(ratio=1)
    for width, height in [(1100, 800), (380, 700), (364, 441)]:
        page.set_viewport_size({"width": width, "height": height})
        for place in (0, 200, 10_000):
            page.locator(".dialog-body").evaluate("(body, top) => { body.scrollTop = top; }", place)
            expect(button(page, "Done")).to_be_in_viewport(ratio=1)


def test_add_notes_hides_the_topics_behind_it(open_page, server):
    for number in range(15):
        notes = make_notes(Cells=1).replace("Biology", f"Topic {number}")
        save_notes(server.data, MODEL, DAY, notes, None, False)
    page = open_page()
    page.emulate_media(contrast="more", reduced_motion="reduce")  # one plain color, no picture
    for place in (0, 200):
        page.locator("main").evaluate("(main, top) => { main.scrollTop = top; }", place)
        expect(button(page, "Add notes")).to_be_in_viewport(ratio=1)
        add, main = button(page, "Add notes").bounding_box(), page.locator("main").bounding_box()
        below, end = add["y"] + add["height"] + 1, main["y"] + main["height"]
        assert count_colors(page, add["x"], below, add["width"], end - below) == 1


def assert_the_buttons_of_the_dialog_are_in_view(page):
    add = button(page, "Add this topic")
    expect(add).to_be_in_viewport(ratio=1)
    expect(button(page, "Close")).to_be_in_viewport(ratio=1)

    # Nothing of what scrolls shines through beside them, and the field for the text is not smaller.
    strip = page.locator(".dialog-buttons").bounding_box()
    last = button(page, "Close").bounding_box()
    right = last["x"] + last["width"] + 2
    rest = strip["x"] + strip["width"] - right - 2
    assert count_colors(page, right, last["y"], rest, last["height"]) == 1
    assert field(page).bounding_box()["height"] > 180
    # The ring of the focus is 6 pixels wide, and the dialog does not cut it off.
    frame, box = dialog(page).bounding_box(), add.bounding_box()
    assert box["x"] - 6 >= frame["x"]
    assert box["y"] + box["height"] + 6 <= frame["y"] + frame["height"]
