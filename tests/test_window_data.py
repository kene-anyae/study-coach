import os
import sqlite3
import stat
import threading
from datetime import datetime
from pathlib import Path

import pytest

from window.data import Data, DataFileError, RequestError, put_aside


@pytest.fixture
def path(tmp_path):
    return tmp_path / "study.sqlite"


@pytest.fixture
def data(path):
    data = Data(path)
    yield data
    data.close()


def add_topic(connection, name):
    connection.execute(
        "INSERT INTO topics (name, name_key, source, notes) VALUES (?, ?, '', '')", (name, name)
    )


def count_topics(data):
    with data.transaction() as connection:
        return connection.execute("SELECT count(*) FROM topics").fetchone()[0]


def problem_with(path):
    """Open a file that cannot be used. Return the problem and the message for the student."""
    with pytest.raises(DataFileError) as caught:
        Data(path)
    return caught.value.problem, str(caught.value)


# Opening


def test_a_new_file_gets_the_tables_and_is_found_again(path):
    data = Data(path)
    with data.transaction() as connection:
        add_topic(connection, "Biology")
        assert dict(connection.execute("SELECT * FROM settings").fetchone()) == {
            "id": 1,
            "kind": "mix",
            "size": 10,
            "practice": 1,
            "reviews": 1,
            "theme": "late-night",
            "current_part": None,
        }
    data.close()

    data = Data(path)
    assert count_topics(data) == 1
    data.close()


def test_a_finished_save_survives_a_power_cut(data):
    with data.transaction() as connection:
        settings = {
            name: connection.execute(f"PRAGMA {name}").fetchone()[0]
            for name in ("foreign_keys", "journal_mode", "synchronous", "user_version")
        }
    assert settings == {
        "foreign_keys": 1, "journal_mode": "wal", "synchronous": 2, "user_version": 1
    }


def test_an_empty_file_is_a_new_one(path):
    path.touch()
    data = Data(path)
    assert count_topics(data) == 0
    data.close()


# A file that cannot be used


def fill(path):
    """Create a file with many topics, and return its bytes."""
    data = Data(path)
    with data.transaction() as connection:
        for number in range(2000):
            add_topic(connection, f"Topic number {number}")
    data.close()
    return path.read_bytes()


def not_a_database(content):
    return b"These are my notes, not a database. " * 100


def cut_in_half(content):
    return content[: len(content) // 2]


def zeros_in_the_middle(content):
    return content[:8192] + bytes(20_000) + content[28_192:]


def broken_list_of_tables(content):
    return content[:100] + b"\xff" * 2000 + content[2100:]


@pytest.mark.parametrize(
    "damage", [not_a_database, cut_in_half, zeros_in_the_middle, broken_list_of_tables]
)
def test_a_damaged_file_is_reported_and_stays_as_it_is(path, damage):
    damaged = damage(fill(path))
    path.write_bytes(damaged)
    problem, message = problem_with(path)
    assert problem == "damaged"
    assert message == (
        "Study Coach cannot read its saved data. Start again without topics and progress? "
        "The old file is kept in the same folder."
    )
    assert path.read_bytes() == damaged


def test_a_file_of_another_program_counts_as_damaged(path):
    with sqlite3.connect(path) as connection:
        connection.execute("CREATE TABLE answers (id)")
    connection.close()
    assert problem_with(path)[0] == "damaged"


def test_a_damaged_file_is_kept_under_its_new_name(path):
    path.write_bytes(b"not a database")
    Path(f"{path}-wal").write_bytes(b"newest changes")
    Path(f"{path}-shm").write_bytes(b"more")

    put_aside(path, datetime(2026, 12, 31, 21, 40, 7))

    new_name = "study-damaged-2026-12-31-214007.sqlite"
    assert {file.name: file.read_bytes() for file in path.parent.iterdir()} == {
        new_name: b"not a database",
        f"{new_name}-wal": b"newest changes",
        f"{new_name}-shm": b"more",
    }
    data = Data(path)
    assert count_topics(data) == 0
    data.close()


def test_a_damaged_file_that_is_in_use_cannot_be_renamed(path):
    path.write_bytes(b"not a database")
    with path.open("rb"), pytest.raises(DataFileError) as caught:
        put_aside(path, datetime(2026, 12, 31, 21, 40, 7))
    assert caught.value.problem == "locked"
    assert path.exists()


def test_a_newer_file_is_reported_and_stays_as_it_is(path):
    fill(path)
    connection = sqlite3.connect(path)
    connection.execute("PRAGMA user_version = 2")
    connection.close()
    content = path.read_bytes()
    assert problem_with(path) == (
        "newer", "These data were saved by a newer Study Coach. Please open that one."
    )
    assert path.read_bytes() == content


def test_the_newest_changes_of_a_newer_file_stay_where_they_are(path):
    """After a crash they are in the -wal file. Closing must not move them."""
    fill(path)
    newer = sqlite3.connect(path)
    newer.execute("PRAGMA user_version = 2")
    copies = {ending: Path(f"{path}{ending}").read_bytes() for ending in ("", "-wal")}
    newer.close()
    for ending, content in copies.items():
        Path(f"{path}{ending}").write_bytes(content)

    assert problem_with(path)[0] == "newer"
    assert {ending: Path(f"{path}{ending}").read_bytes() for ending in copies} == copies


def test_a_locked_file_is_reported(path, monkeypatch):
    monkeypatch.setattr("window.data.MAX_WAIT", 0)
    fill(path)
    other = sqlite3.connect(path, isolation_level=None)
    other.execute("BEGIN IMMEDIATE")
    problem, message = problem_with(path)
    other.close()
    assert problem == "locked"
    assert message == (
        "Study Coach cannot open its saved data. Another program is using them, or the folder "
        "cannot be written. Restart the computer and try again."
    )


def test_a_file_that_cannot_be_opened_or_written_counts_as_locked(path):
    assert problem_with(path.parent)[0] == "locked"  # this is a folder
    assert problem_with(path.parent / "missing" / "study.sqlite")[0] == "locked"

    fill(path)
    os.chmod(path, stat.S_IREAD)
    assert problem_with(path)[0] == "locked"
    os.chmod(path, stat.S_IWRITE)


# Transactions


def test_an_error_inside_saves_nothing_and_frees_the_lock(data):
    with pytest.raises(KeyError):
        with data.transaction() as connection:
            add_topic(connection, "Biology")
            raise KeyError
    assert count_topics(data) == 0


def test_a_refused_request_saves_nothing(data):
    with pytest.raises(RequestError) as caught:
        with data.transaction() as connection:
            add_topic(connection, "Biology")
            raise RequestError("not_now")
    assert (caught.value.code, str(caught.value)) == ("not_now", "This question has moved on.")
    assert count_topics(data) == 0


def test_a_full_disk_is_not_saved_and_later_it_works_again(data):
    with data.transaction() as connection:
        [pages] = connection.execute("PRAGMA page_count").fetchone()
        connection.execute(f"PRAGMA max_page_count = {pages}")
    with pytest.raises(RequestError) as caught:
        with data.transaction() as connection:
            add_topic(connection, "Chemistry")
            add_topic(connection, "x" * 100_000)
    assert caught.value.code == "not_saved"
    assert str(caught.value) == (
        "This could not be saved. Your disk may be full. Make some room and try again."
    )

    with data.transaction() as connection:
        connection.execute("PRAGMA max_page_count = 1000000")
        add_topic(connection, "Biology")
    assert count_topics(data) == 1


def test_threads_take_turns(data):
    """Each thread reads a number, and saves the next one. Without turns, numbers would be lost."""
    errors = []

    def count_up():
        try:
            for _ in range(20):
                with data.transaction() as connection:
                    [number] = connection.execute("SELECT count(*) FROM topics").fetchone()
                    add_topic(connection, f"Topic {number}")  # a name can only be there once
                try:
                    with data.transaction() as connection:
                        add_topic(connection, "never saved")
                        raise KeyError
                except KeyError:
                    pass
        except Exception as error:
            errors.append(error)

    threads = [threading.Thread(target=count_up) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    assert errors == []
    assert count_topics(data) == 160


def test_close_waits_for_a_save_that_is_under_way(path):
    data = Data(path)
    has_begun, may_go_on = threading.Event(), threading.Event()

    def save():
        with data.transaction() as connection:
            add_topic(connection, "Biology")
            has_begun.set()
            may_go_on.wait(timeout=30)

    saving = threading.Thread(target=save)
    saving.start()
    has_begun.wait(timeout=30)
    closing = threading.Thread(target=data.close)
    closing.start()
    closing.join(timeout=0.1)
    assert closing.is_alive()

    may_go_on.set()
    saving.join(timeout=30)
    closing.join(timeout=30)
    data = Data(path)
    assert count_topics(data) == 1
    data.close()


def test_after_close_nothing_can_be_saved(path):
    data = Data(path)
    data.close()
    with pytest.raises(RequestError) as caught:
        count_topics(data)
    assert caught.value.code == "not_saved"
