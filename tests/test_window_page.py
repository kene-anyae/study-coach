"""The page in a real browser: the Edge of Windows, controlled by Playwright."""

import itertools

import pytest
from playwright.sync_api import expect, sync_playwright
from window_fakes import THEMES, running_server

COLOR_NAMES = ["--bg", "--blue", "--ink", "--soft", "--link", "--onblue"]


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="msedge")
        yield browser
        browser.close()


@pytest.fixture
def open_page(browser, tmp_path):
    """Return a function that opens the page. At the end, no error may be in its console."""
    context = browser.new_context(reduced_motion="reduce")
    problems = []

    with running_server(tmp_path) as server:

        def open_page(theme="late-night", width=1100, height=800):
            server.theme = theme
            page = context.new_page()
            page.set_viewport_size({"width": width, "height": height})
            page.on("console", lambda message: problems.append(message.text))
            page.on("pageerror", lambda error: problems.append(str(error)))
            page.goto(server.url)
            return page

        yield open_page
        context.close()
    assert problems == []
    assert not (tmp_path / "errors.log").exists()


def expect_picture(page, width, height):
    """Wait until the picture is drawn. Each of its points covers 2 x 2 pixels."""
    picture = page.locator("#scene")
    expect(picture).to_have_js_property("width", width // 2)
    expect(picture).to_have_js_property("height", height // 2)
    count_colors = """canvas => {
        const copy = new OffscreenCanvas(canvas.width, canvas.height);
        const drawing = copy.getContext("2d", {willReadFrequently: true});
        drawing.drawImage(canvas, 0, 0);
        const pixels = drawing.getImageData(0, 0, copy.width, copy.height).data;
        return new Set(new Uint32Array(pixels.buffer)).size;
    }"""
    assert picture.evaluate(count_colors) > 3


@pytest.mark.parametrize("theme", THEMES)
def test_colors_and_picture_of_each_theme(open_page, theme):
    page = open_page(theme, width=380, height=700)
    colors = page.evaluate(
        "names => names.map(name => getComputedStyle(document.body).getPropertyValue(name))",
        COLOR_NAMES,
    )
    assert colors == THEMES[theme]
    expect_picture(page, 380, 700)


def test_the_page_loads_only_our_own_files(open_page):
    page = open_page()
    replies = []
    page.on("response", lambda response: replies.append((response.url, response.status)))
    page.reload()
    # The browser loads a font when it is needed for the first time, and refuses a broken one.
    for font in ["400 17px Atkinson Hyperlegible", "700 17px Atkinson Hyperlegible", "17px Gabarito"]:
        assert page.evaluate("async font => (await document.fonts.load(font)).length", font) == 1

    files = [url.removeprefix(page.url) for url, _ in replies]
    assert {"", "style.css", "app.js", "theme.js"} <= set(files)
    assert len([file for file in files if file.startswith("fonts/")]) == 3
    assert not any("://" in file for file in files)
    assert {status for _, status in replies} == {200}


def test_the_navigation_with_the_keyboard(open_page):
    page = open_page()
    current = page.locator("nav [aria-current=page]")
    expect(page).to_have_title("Study Coach")
    expect(current).to_have_text("Topics")
    expect(page.locator("h1")).to_have_text("What do you want to study?")

    page.keyboard.press("Tab")
    expect(page.get_by_role("button", name="Topics")).to_be_focused()
    page.keyboard.press("Tab")
    page.keyboard.press("Enter")
    expect(page.get_by_role("button", name="Question")).to_be_focused()
    expect(current).to_have_text("Question")
    expect(page.locator("h1")).to_have_text("No question open")


@pytest.mark.parametrize("width, height", [(1100, 800), (380, 480)])
def test_the_page_fits_into_the_window(open_page, width, height):
    page = open_page(width=width, height=height)
    size = page.evaluate(
        "() => [document.documentElement.scrollWidth, document.documentElement.scrollHeight]"
    )
    assert size == [width, height]


def test_a_new_size_of_the_window_gets_a_new_picture(open_page):
    page = open_page(width=600, height=500)
    expect_picture(page, 600, 500)
    page.set_viewport_size({"width": 800, "height": 600})
    expect_picture(page, 800, 600)


@pytest.mark.parametrize("event", ["dragover", "drop"])
def test_a_dropped_file_does_not_replace_the_page(open_page, event):
    page = open_page()
    is_allowed = page.evaluate(
        "name => document.body.dispatchEvent("
        "new DragEvent(name, {bubbles: true, cancelable: true}))",
        event,
    )
    assert not is_allowed


def test_the_page_gets_the_reply_to_a_body_that_is_too_large(browser, tmp_path):
    """A browser shows no reply at all if the server closes the connection too early."""
    # Not with open_page(), because the browser writes each error status to its console.
    with running_server(tmp_path) as server, browser.new_page() as page:
        page.goto(server.url)
        status = page.evaluate(
            "async () =>"
            " (await fetch('api/x', {method: 'POST', body: 'x'.repeat(4000001)})).status"
        )
    assert status == 413


@pytest.mark.parametrize("width", [182, 320])
def test_the_navigation_stays_readable_in_a_very_narrow_page(open_page, width):
    """The smallest window has 364 pixels. With text at 200 %, 182 of them are left."""
    page = open_page(width=width, height=480)
    boxes = [button.bounding_box() for button in page.locator("nav button").all()]
    for button in page.locator("nav button").all():
        assert button.evaluate("button => button.scrollWidth <= button.clientWidth")
    for box, other in itertools.combinations(boxes, 2):
        is_beside = box["x"] + box["width"] <= other["x"]
        is_above = box["y"] + box["height"] <= other["y"]
        assert is_beside or is_above
    assert page.evaluate("document.documentElement.scrollWidth") <= width


def test_high_contrast_still_shows_the_current_screen(open_page):
    page = open_page()
    page.emulate_media(forced_colors="active")
    borders = [
        button.evaluate("button => parseFloat(getComputedStyle(button).borderBottomWidth)")
        for button in page.locator("nav button").all()
    ]
    assert borders[0] >= 2
    assert borders[1:] == [0, 0]
