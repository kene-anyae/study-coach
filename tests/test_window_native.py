"""The named event that lets only one window open."""

import threading

import pytest

from window import native


@pytest.fixture
def name(tmp_path):
    """A name that no other test and no open window has."""
    return r"Local\StudyCoach " + str(tmp_path).replace("\\", "/")


def test_only_the_first_one_gets_the_event(name):
    event = native.claim(name)
    assert event
    assert native.claim(name) is None
    assert native.claim(name + "x")  # another folder is another program


def test_each_later_start_wakes_the_first_one(name):
    event = native.claim(name)
    for _ in range(2):
        waiting = threading.Thread(target=native.wait_for, args=(event,), daemon=True)
        waiting.start()
        waiting.join(0.05)
        assert waiting.is_alive()
        native.claim(name)
        waiting.join(5)
        assert not waiting.is_alive()


def test_a_name_that_windows_refuses():
    with pytest.raises(OSError):
        native.claim(r"Local\a\b")
