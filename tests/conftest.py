"""Fixtures for the tests of the window's page."""

import re

import pytest
from playwright.sync_api import sync_playwright
from window_fakes import DAY, running_server, set_theme

from window import server as server_module


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="msedge")
        yield browser
        browser.close()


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
def open_page(browser, server, tmp_path, expected_errors):
    """Return a function that opens the page. At the end, only expected errors may have happened."""
    context = browser.new_context(reduced_motion="reduce")
    errors, problems = [], []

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
        page = context.new_page()
        if not real_time:
            page.clock.install()  # so a test can skip a pause, see type_notes()
        page.set_viewport_size({"width": width, "height": height})
        page.on("console", read_console)
        page.on("pageerror", lambda error: problems.append(str(error)))
        page.goto(server.url)
        return page

    yield open_page
    context.close()
    assert problems == []
    assert errors == expected_errors
    assert not (tmp_path / "errors.log").exists()
