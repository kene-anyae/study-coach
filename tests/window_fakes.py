"""Helpers that several test files of the window share."""

import threading
from contextlib import closing, contextmanager
from datetime import date

from window.data import Data
from window.server import CoachServer
from window.study import (
    answer_question,
    find_answer_to_grade,
    find_question_to_write,
    get_study,
    next_question,
    save_grade,
    save_question,
    start_run,
)
from window.topics import save_notes
from window.worker import Worker

DAY = date(2026, 3, 1)
MODEL = {"state": "ready", "title": None, "text": None, "done": None, "total": None}
# The saved answer is "right". With exactly that, the program would not ask the model.
TYPED_RIGHT = "right, I think"

# The colors of each theme, from docs/window/design.md, "Colors":
# background, accent, --ink, --soft, --link and --onblue
THEMES = {
    "late-night": ["#12141f", "#6f86ff", "#ffffff", "#d0d0d2", "#a1b0ff", "#000000"],
    "ember": ["#1b1113", "#ff5a4f", "#ffffff", "#c8c6c6", "#ff8c84", "#000000"],
    "pure-black": ["#000000", "#f4f4f4", "#ffffff", "#cccccc", "#f4f4f4", "#111111"],
    "daylight": ["#ffffff", "#1f5eff", "#111111", "#4a4a4a", "#1c4fcf", "#ffffff"],
    "sakura": ["#ffeef2", "#c92a5f", "#111111", "#4a4647", "#9b244c", "#ffffff"],
    "deep-sea": ["#06222b", "#35d0ba", "#ffffff", "#c3cacc", "#35d0ba", "#111111"],
}


@contextmanager
def running_server(folder, theme=None, model=None):
    """A real server on a free port, with its data and a worker. All end with the `with` block.

    The worker has found its model already. It does the next thing with `server.worker.step()`, or
    everything by itself after `server.worker.start()`.
    """
    with (
        closing(Data(folder / "study.sqlite")) as data,
        closing(Worker(data, lambda: model or FakeModel(), folder)) as worker,
        CoachServer(folder, data, worker) as server,
    ):
        worker.step()
        if theme is not None:
            set_theme(data, theme)
        # The usual interval makes each test wait for half a second at its end.
        threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        yield server
        server.shutdown()


def make_notes(**parts):
    """Return notes about Biology. make_notes(Cells=5) has one part with 5 facts."""
    lines = ["# Biology"]
    for name, facts in parts.items():
        lines.append(f"\n## {name}")
        lines += [f"- {name} fact number {number}" for number in range(1, facts + 1)]
    return "\n".join(lines)


def add_notes(data, **parts):
    """Save make_notes(...) and return the ids of the parts."""
    home = save_notes(data, MODEL, DAY, make_notes(**parts), "biology.md", replace=True)
    return [part["id"] for part in home["topics"][-1]["parts"]]


def read(data, query, *values):
    """Return the rows of a query as tuples, to look at what is really saved."""
    with data.transaction() as connection:
        return [tuple(row) for row in connection.execute(query, values)]


def make_options(number):
    """Return 4 options. The right one is always "right", and not always in the same place."""
    options = [{"text": f"wrong {n}", "why": f"Reason {n}."} for n in (1, 2, 3)]
    options.insert(number % 4, {"text": "right", "why": None})
    return options


class FakeModel:
    """Stands in for LocalModel. It writes numbered questions, and only TYPED_RIGHT is right.

    What a test can change at any time:

        problems       the ModelError for a function, such as {"grade": ModelError("", "lost")}.
                       {"check": ModelError("", "missing")} is over after a download
        bad_questions  for so many of the next questions, 3 tries are not enough
        bad_grades     the same for grades
        while_writing  a function: what the student does while a question is being written
        progress       what the download tells, as pairs of bytes: (done, total)
        may_go_on      an event. After clear(), writing, grading and the download wait for set()

    `calls` has the name of each function that was called.
    """

    def __init__(self):
        self.calls = []
        self.problems = {}
        self.bad_questions = 0
        self.bad_grades = 0
        self.while_writing = lambda: None
        size = 3_324_162_340
        self.progress = [(0, 0), (1_200_000_000, size), (size, size)]
        self.may_go_on = threading.Event()
        self.may_go_on.set()

    def check(self):
        self._begin("check")

    def download(self, go_on):
        self._begin("download")
        for done, total in self.progress:
            if not go_on(done, total):
                return
            self._wait()
        self.problems.pop("check", None)

    def write(self, kind, part, facts, fact, asked, between):
        # Imported here, because it takes more than a second, and not every test needs it.
        from window.questions import Draft

        self._begin("write")
        self.while_writing()
        self._wait()
        if kind == "choice":
            between()
        if self.bad_questions > 0:
            self.bad_questions -= 1
            return None
        options = make_options(facts.index(fact)) if kind == "choice" else None
        return Draft(f"Question {len(asked) + 1} about {fact}?", "right", options)

    def grade(self, facts, fact, question, answer):
        from coach.model import Grade

        self._begin("grade")
        self._wait()
        if self.bad_grades > 0:
            self.bad_grades -= 1
            return None
        return Grade(explanation="Your notes say it like this.", correct=answer == TYPED_RIGHT)

    def free_memory(self):
        self._begin("free_memory")

    def _begin(self, name):
        self.calls.append(name)
        if name in self.problems:
            raise self.problems[name]

    def _wait(self):
        # Not for ever, so a broken test ends with an error.
        assert self.may_go_on.wait(timeout=30)


def write_question(data):
    """Write one question, as the worker does it. Return its fact, or None if nothing is missing."""
    job = find_question_to_write(data)
    if job is None:
        return None
    options = make_options(job["fact_id"]) if job["kind"] == "choice" else None
    question = f"Question {len(job['asked']) + 1} about {job['fact']}?"
    save_question(data, job["fact_id"], job["kind"], question, "right", options)
    return job["fact"]


def write_all(data):
    """Write until nothing is missing. Return the facts."""
    facts = []
    while (fact := write_question(data)) is not None:
        facts.append(fact)
    return facts


def grade_answer(data):
    """Grade one typed answer, as the worker does it. Only TYPED_RIGHT is right."""
    job = find_answer_to_grade(data)
    save_grade(data, job["question_id"], job["answer"] == TYPED_RIGHT, "Your notes say it like this.")


def reply_to(question, right=True):
    """Return what the page sends for a right or a wrong answer."""
    if question["kind"] == "typed":
        return {"text": TYPED_RIGHT if right else "wrong"}
    return {"option": question["options"].index("right" if right else "wrong 2")}


def take_step(data, study, today=DAY, right=True):
    """Do the one thing that comes next in a run: write, answer, grade or go on."""
    step = find_step(study)
    if step == "write":
        write_question(data)
    elif step == "grade":
        grade_answer(data)
    elif step == "answer":
        question = study["run"]["question"]
        return answer_question(data, MODEL, question["id"], **reply_to(question, right))
    else:
        return next_question(data, MODEL, today, study["run"]["question"]["id"])
    return get_study(data, MODEL)


def find_step(study):
    """Return the name of what comes next in a run."""
    if study["run"]["waiting"] is not None:
        return {"question": "write", "grade": "grade"}[study["run"]["waiting"]]
    return "answer" if study["run"]["question"]["state"] == "open" else "next"


def finish_run(data, part_id, type, right, today=DAY):
    """Start a run, answer the first `right` questions right and the others wrong.

    Return the result, or the first question of the round after a practice.
    """
    study = start_run(data, MODEL, today, part_id, type)
    while study["stage"] == "question" and study["run"]["type"] == type:
        study = take_step(data, study, today, right=study["run"]["position"] < right)
    return study


# For the tests in the browser. `page` is a page of Playwright.


def button(page, name):
    return page.get_by_role("button", name=name, exact=True)


def dialog(page):
    return page.get_by_role("dialog")


def type_notes(page, text):
    """Write notes into the field, and skip the pause before the page checks them."""
    page.get_by_label("Or paste them here").fill(text)
    page.clock.run_for(500)


@contextmanager
def hold(page, path):
    """Hold the request for this path that the `with` block sends. Its route is in the list."""
    waiting = []
    page.route(f"**/{path}", waiting.append, times=1)
    with page.expect_request(f"**/{path}"):
        yield waiting
    let_the_page_work(page)  # Playwright calls waiting.append() a moment later


def let_go(page, waiting):
    """Send the request that waits, and return when the page has worked with the reply."""
    [route] = waiting
    with page.expect_request_finished(lambda request: request == route.request):
        route.continue_()
    let_the_page_work(page)


def let_the_page_work(page):
    """Wait until the page has done everything that follows from the last click or reply."""
    page.evaluate("() => new Promise((done) => setTimeout(done))")


def set_theme(data, theme):
    with data.transaction() as connection:
        connection.execute("UPDATE settings SET theme = ?", (theme,))
