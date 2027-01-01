"""Fixtures for the tests of the window's page."""

import os
import re

import pytest
from playwright.sync_api import sync_playwright
from window_fakes import DAY, running_server, set_theme

from window import server as server_module

# With SLOW_BROWSER=6, the browser has a sixth of its speed. A test that does not wait for what it
# needs fails then, and not only now and then on GitHub.
SLOW_BROWSER = int(os.environ.get("SLOW_BROWSER", 1))


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="msedge")
        yield browser
        browser.close()


@pytest.fixture(scope="module")
def context(browser):
    """The pages of a test file share it. They keep nothing that another page could see."""
    context = browser.new_context(reduced_motion="reduce")
    context.clock.install()  # so a test can skip a pause, see type_notes()
    context.new_page()  # stays open. The next ones then open in a third of the time
    yield context
    context.close()


class Calendar:
    """Stands in the place of `date` in server.py."""

    day = DAY

    def today(self):
        return self.day


@pytest.fixture
def calendar(monkeypatch):
    """The calendar of the server. A test can change its `day`."""
    calendar = Calendar()
    monkeypatch.setattr(server_module, "date", calendar)
    return calendar


@pytest.fixture
def server(tmp_path, calendar):
    with running_server(tmp_path) as server:
        yield server


@pytest.fixture
def expected_errors():
    """A test adds the status of each request that has to fail, such as "409"."""
    return []


@pytest.fixture
def open_page(browser, context, server, tmp_path, expected_errors):
    """Return a function that opens the page. At the end, only expected errors may have happened."""
    pages, errors, problems = [], [], []

    def read_console(message):
        # The browser writes every request that fails into its console.
        failed = re.search(r"^Failed to load resource: .*?(\d{3}|net::\w+)", message.text)
        if failed:
            errors.append(failed[1])
        else:
            problems.append(message.text)

    def open_page(theme=None, width=1100, height=800, real_time=False):
        if theme is not None:
            set_theme(server.data, theme)
        # The clock belongs to the context, so a page in real time gets another one.
        page = browser.new_page(reduced_motion="reduce") if real_time else context.new_page()
        pages.append(page)
        page.set_viewport_size({"width": width, "height": height})
        page.on("console", read_console)
        page.on("pageerror", lambda error: problems.append(str(error)))
        # Playwright looks at the requests only while there is a route. It begins a moment after the
        # first one is set, and a test that holds a request could miss it. So there is always one.
        page.route("**/there-is-no-such-request", lambda route: route.abort())
        if SLOW_BROWSER > 1:
            debug = page.context.new_cdp_session(page)
            debug.send("Emulation.setCPUThrottlingRate", {"rate": SLOW_BROWSER})
        page.goto(server.url)
        return page

    yield open_page
    for page in pages:
        page.close()
    assert problems == []
    assert errors == expected_errors
    assert not (tmp_path / "errors.log").exists()
