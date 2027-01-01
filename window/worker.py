"""The one thread that talks to the model. It looks into the database for what to do next.

docs/window/design.md, "Writing questions ahead" and "The local model", has the rules.
"""

import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from coach.errors import ModelError
from window.data import Data
from window.server import log_error
from window.study import (
    allow_failed_facts,
    find_answer_to_grade,
    find_question_to_write,
    mark_failed,
    save_grade,
    save_question,
)

# Seconds until the worker looks again, if nothing wakes it before.
LOOK_PAUSE = 5  # when there is nothing to do, or Ollama is not ready
TROUBLE_PAUSE = 10  # after a request that has failed

MAX_FAILED_FACTS = 3  # in a row. Then the notes are the problem, and not one fact

# It is shown again with "What went wrong", where the grade cannot be changed any more.
COULD_NOT_GRADE = "The coach could not grade this answer. Compare it with your notes."

# The title and the text for each state of the model.
STATES = {
    "checking": (None, None),
    "ready": (None, None),
    "not_installed": (
        "Ollama is missing",
        "Study Coach uses a free program called Ollama to write and grade questions on this "
        "computer. Install it once. Study Coach then finds it by itself.",
    ),
    "not_running": (
        "Ollama is not running",
        "Open Ollama from the Start menu. Study Coach then finds it by itself.",
    ),
    "not_ollama": (
        "Another program is in the way",
        "It uses the place where Ollama should answer (port 11434). Close that program, or "
        "restart Ollama.",
    ),
    "missing": (
        "One download is left",
        "The coach needs a language model that runs on this computer. It has 3.3 GB and is "
        "downloaded once.",
    ),
    "downloading": (
        "Downloading the model",
        "You can add notes in the meantime. If you stop or close the window, it goes on from "
        "here next time.",
    ),
    "trouble": ("The coach has a problem", None),  # the text depends on the reason
}

# The text for each reason of a ModelError that has no state of its own.
REASONS = {
    "lost": "The connection to Ollama was lost.",
    "timeout": (
        "Ollama has not answered for 3 minutes. Close other large programs, because the model "
        "needs about 4 GB of memory."
    ),
    "unreadable": "Ollama's reply cannot be read. Update Ollama.",
    "cloud": (
        "This model would run on Ollama's servers, and your notes must stay here. Delete it in "
        "Ollama and download it again."
    ),
}

MAX_QUOTE_LENGTH = 300  # of Ollama's own words. Another program could send a whole page


def make_local_model() -> Any:
    """Return the real model, for the program. The tests have a FakeModel instead."""
    # Imported here and not at the top, because it takes 1 to 2 seconds. Only the worker's thread
    # waits for it, and not the window.
    from window.local_model import LocalModel

    return LocalModel()


class Worker:
    """Writes questions and grades answers, in a thread of its own.

    The server may call these from any thread. None of them waits for the model:

        start()            once, at the start of the program
        wake()             something has changed: an answer, a start, an opened part, new notes
        model_state()      the object `model` of api.md
        is_stuck()         whether it found no good question for the part that is open
        check_again()      "Check again" and "Try again"
        start_download()   does something only if the state is `missing`
        stop_download()    does something only if the state is `downloading`
        close()            at the end, before the database is closed. Takes at most 1 second

    `make_model` is called in the thread. `folder` gets errors.log.
    """

    def __init__(self, data: Data, make_model: Callable[[], Any], folder: Path) -> None:
        self._data = data
        self._make_model = make_model
        self._folder = folder
        self._model = None  # a LocalModel

        self._wake = threading.Event()
        self._is_closed = False
        self._is_checked = False  # Ollama was there when we looked, and nothing has failed since
        self._has_used_model = False
        self._has_noticed_stop = False  # during the download that is running
        # Other threads read this, so it is always replaced and never changed.
        self._failed_facts = frozenset()  # since the last question that was good

        # The download belongs to two threads: one reads it, and another one stops it for the
        # student. Each of them changes the next three only while it has the lock.
        self._lock = threading.Lock()
        self._state = describe("checking")
        self._missing = describe("missing")  # with the end of the last download, if there was one
        self._wants_download = False

    # For the server

    def start(self) -> None:
        threading.Thread(target=self._run, name="worker", daemon=True).start()

    def wake(self) -> None:
        self._wake.set()

    def model_state(self) -> dict:
        return self._state

    def is_stuck(self) -> bool:
        """Say whether 3 facts in a row gave no question, all of them in the part that is open.

        It ends by itself when the student opens another part, adds new notes or tries again,
        because then the part that is open does not have these failed facts.
        """
        with self._data.transaction() as connection:
            rows = connection.execute(
                """
                SELECT id FROM facts
                WHERE failed = 1 AND part_id = (SELECT current_part FROM settings)
                """
            )
            failed_here = {row["id"] for row in rows}
        return len(failed_here & self._failed_facts) >= MAX_FAILED_FACTS

    def check_again(self) -> None:
        allow_failed_facts(self._data)
        self.wake()

    def start_download(self) -> None:
        with self._lock:
            if self._state["state"] == "missing":
                self._wants_download = True
                self._state = describe("downloading", done=0)
        self.wake()

    def stop_download(self) -> None:
        """Show at once that it has stopped. The thread notices it at Ollama's next line.

        If the student goes on with the download before that, it has never stopped.
        """
        with self._lock:
            if self._wants_download:
                self._wants_download = False
                self._missing = describe(
                    "missing", done=self._state["done"], total=self._state["total"]
                )
                self._state = self._missing

    def close(self) -> None:
        self._is_closed = True
        self.wake()
        if self._has_used_model:
            self._model.free_memory()

    # The thread

    def _run(self) -> None:
        while True:
            # Before the step and not after it. If something changes during the step, the worker
            # has to look again.
            self._wake.clear()
            if self._is_closed:
                return
            self._wake.wait(self.step())

    def step(self) -> float:
        """Do the next thing. Return for how many seconds the worker can rest then."""
        try:
            return self._do_next()
        except Exception as error:
            # An error in our own code must not end the thread, because nobody would notice it.
            # At the end it is no error: then the database is closed during the last step.
            if not self._is_closed:
                log_error(self._folder, error)
            return TROUBLE_PAUSE

    def _do_next(self) -> float:
        if self._model is None:
            self._model = self._make_model()
        try:
            if self._wants_download:
                self._download()
                return 0
            if not self._is_checked:
                self._check()
                return 0
            has_worked = self._grade_answer() or self._write_question()
        except ModelError as error:
            self._is_checked = False
            return self._show_problem(error)

        self._show("ready")  # a problem is over with the first request that works
        if has_worked:
            return 0
        self._is_checked = False  # look after each pause whether Ollama is still there
        return LOOK_PAUSE

    def _check(self) -> None:
        self._model.check()
        self._is_checked = True
        with self._lock:
            self._missing = describe("missing")  # if there was a download, it is complete
        if self._state["state"] != "trouble":
            self._show("ready")

    def _grade_answer(self) -> bool:
        """Grade the answer that a student is waiting for. Return False if there is none."""
        job = find_answer_to_grade(self._data)
        if job is None:
            return False
        self._has_used_model = True
        grade = self._model.grade(job["facts"], job["fact"], job["question"], job["answer"])
        if grade is None:
            save_grade(self._data, job["question_id"], False, COULD_NOT_GRADE)
        else:
            save_grade(self._data, job["question_id"], grade.correct, grade.explanation)
        return True

    def _write_question(self) -> bool:
        """Write the next question that is missing. Return False if there is none to write."""
        if self.is_stuck():
            return False
        job = find_question_to_write(self._data)
        if job is None:
            return False
        self._has_used_model = True
        draft = self._model.write(
            job["kind"],
            job["part"],
            job["facts"],
            job["fact"],
            job["asked"],
            between=self._between_requests,
        )
        if draft is None:
            mark_failed(self._data, job["fact_id"])
            self._failed_facts |= {job["fact_id"]}
        else:
            save_question(
                self._data, job["fact_id"], job["kind"], draft.question, draft.answer, draft.options
            )
            self._failed_facts = frozenset()
        return True

    def _between_requests(self) -> None:
        """Do what cannot wait for a whole question. One of its requests has just worked."""
        self._show("ready")
        self._grade_answer()

    def _download(self) -> None:
        """Download the model until it ends or the student stops it. The next step checks it."""
        self._is_checked = False
        self._has_noticed_stop = False
        reason = REASONS["lost"]  # also if it ends without an error and without the model
        try:
            self._model.download(self._show_progress)
        except ModelError as error:
            if error.reason == "ollama_error":
                reason = quote(error)
        with self._lock:
            # If the student goes on right after a stop, the next step starts the download again.
            if self._wants_download and not self._has_noticed_stop:
                self._wants_download = False
                self._missing = describe(
                    "missing",
                    f"The download has stopped. {reason}",
                    self._state["done"],
                    self._state["total"],
                )

    def _show_progress(self, done: int, total: int) -> bool:
        """Show how far the download is. Return False if the student has stopped it."""
        with self._lock:
            if self._wants_download:
                self._state = describe("downloading", done=done, total=total or None)
            else:
                self._has_noticed_stop = True
            return self._wants_download

    def _show_problem(self, error: ModelError) -> float:
        """Show why the model does not work. Return the seconds until the next try."""
        if error.reason in STATES:
            self._show(error.reason)
            return LOOK_PAUSE
        text = quote(error) if error.reason == "ollama_error" else REASONS[error.reason]
        self._show("trouble", f"{text} Your answers are saved.")
        return TROUBLE_PAUSE

    def _show(self, state: str, text: str | None = None) -> None:
        with self._lock:
            # While the student waits for a download, only its progress matters.
            if not self._wants_download:
                self._state = self._missing if state == "missing" else describe(state, text)


def describe(
    state: str, text: str | None = None, done: int | None = None, total: int | None = None
) -> dict:
    """Return the object `model` of api.md. Without a text it has the usual one of this state."""
    title, usual_text = STATES[state]
    return {
        "state": state,
        "title": title,
        "text": text or usual_text,
        "done": done,
        "total": total,
    }


def quote(error: ModelError) -> str:
    """Return Ollama's own words as a sentence."""
    words = error.detail.strip()[:MAX_QUOTE_LENGTH].rstrip(".")
    return f"Ollama says: {words}."
