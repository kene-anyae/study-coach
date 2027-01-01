"""What the other tests of the model and its worker would not notice. The numbers are the criteria
of #20.

Most of it is a student who does random things in every moment of the worker's work, and an Ollama
on a real port whose replies break off. Nothing here needs the real Ollama.
"""

import json
import random
import socket
import sqlite3
import threading
import time
from contextlib import suppress

import httpx
import pytest

from coach.errors import ModelError
from test_model import FakeOllama, chunk, installed, model_reply
from window.data import Data, RequestError
from window.local_model import LocalModel
from window.study import (
    answer_question,
    change_grade,
    get_study,
    next_question,
    open_part,
    start_run,
    undo_answer,
)
from window.topics import delete_topic, get_home, save_notes, save_settings
from window.worker import Worker, make_local_model
from window_fakes import DAY, MODEL, TYPED_RIGHT, FakeModel, add_notes, make_notes, read, reply_to

READY = {"state": "ready", "title": None, "text": None, "done": None, "total": None}


@pytest.fixture
def data(tmp_path):
    data = Data(tmp_path / "study.sqlite")
    yield data
    data.close()


@pytest.fixture
def log(tmp_path):
    return tmp_path / "errors.log"


@pytest.fixture
def make_worker(data, log, make_ollama):
    """Makes workers. At the end their threads are ended, also after a test that has failed.

    It needs `make_ollama` only for the order at the end: a worker that is closed still speaks to
    Ollama, and that must not be the real one on this computer.
    """
    workers = []

    def make(make_model):
        workers.append(Worker(data, make_model, log.parent))
        return workers[-1]

    yield make
    for worker in workers:
        with suppress(ModelError):
            worker.close()
    wait_for_the_end()


def wait_for_the_end():
    """Wait until the thread of the worker has ended."""
    for thread in threading.enumerate():
        if thread.name == "worker":
            thread.join(timeout=5)
            assert not thread.is_alive()


def run(worker, limit=100):
    """Do steps until the worker rests. Return for how many seconds it rests."""
    for _ in range(limit):
        pause = worker.step()
        if pause > 0:
            return pause
    raise AssertionError("The worker never rests.")


def change_settings(data, **changes):
    save_settings(data, MODEL, DAY, **(get_home(data, MODEL, DAY)["settings"] | changes))


def dump(data):
    """Return everything that the worker can change."""
    return [read(data, f"SELECT * FROM {table}") for table in ("questions", "facts", "rounds")]


# A student who does random things, criteria 2 and 3


class RandomStudent:
    """Does what the page can do, in any order. A refused request is part of the game."""

    def __init__(self, data, worker, seed):
        self.data = data
        self.worker = worker
        self.random = random.Random(seed)
        self.is_acting = threading.local()

    def act(self):
        """Do one thing. Mostly the one that comes next, so that runs also come to their end."""
        names = ["go_on"] * 40 + ["undo", "change_grade", "change_grade", "open", "start"]
        names += ["settings", "replace", "delete", "add", "try_again", "stop"]
        self.is_acting.value = True
        try:
            getattr(self, self.random.choice(names))()
        except RequestError as error:
            assert error.code in ("not_found", "not_now"), error.code
        finally:
            self.is_acting.value = False
        self.worker.wake()

    def part(self):
        """Return the id of a part. Sometimes it is not there any more."""
        ids = [part_id for (part_id,) in read(self.data, "SELECT id FROM parts")]
        return self.random.choice([*ids, *ids, 1])

    def question(self):
        run = get_study(self.data, MODEL)["run"]
        if run is None or run["question"] is None:
            raise RequestError("not_now")
        return run["question"]

    def go_on(self):
        """Download what is missing, start a run, answer, or go to the next question."""
        if self.worker.model_state()["state"] == "missing":
            self.worker.start_download()
            return
        run = get_study(self.data, MODEL)["run"]
        if run is None:
            self.start()
        elif run["question"] is not None:
            self.answer() if run["question"]["state"] == "open" else self.next()

    def open(self):
        open_part(self.data, MODEL, self.part())

    def start(self):
        type = self.random.choice(["practice", "round", "round"])
        start_run(self.data, MODEL, DAY, self.part(), type)

    def answer(self):
        question = self.question()
        reply = reply_to(question, right=self.random.random() < 0.7)
        if self.random.random() < 0.1:
            reply = {"dont_know": True}
        answer_question(self.data, MODEL, question["id"], **reply)

    def next(self):
        next_question(self.data, MODEL, DAY, self.question()["id"])

    def undo(self):
        undo_answer(self.data, MODEL, self.question()["id"])

    def change_grade(self):
        change_grade(self.data, MODEL, self.question()["id"], self.random.random() < 0.5)

    def settings(self):
        kind = self.random.choice(["mix", "choice", "typed"])
        change_settings(self.data, kind=kind, size=self.random.choice([5, 10, 15]))

    def replace(self):
        sizes = {name: self.random.randint(1, 15) for name in ("Cells", "Plants")}
        save_notes(self.data, MODEL, DAY, make_notes(**sizes), "biology.md", replace=True)

    def add(self):
        name = self.random.choice(["Rome", "Greece"])
        notes = f"# {name}\n\n## Kings\n- {name} had a first king.\n- {name} had a last king."
        save_notes(self.data, MODEL, DAY, notes, "history.md", replace=True)

    def delete(self):
        ids = [topic_id for (topic_id,) in read(self.data, "SELECT id FROM topics")]
        if len(ids) > 1:
            delete_topic(self.data, MODEL, DAY, self.random.choice(ids))

    def try_again(self):
        self.worker.check_again()

    def stop(self):
        self.worker.stop_download()


class RandomModel(FakeModel):
    """Fails at random, and calls `moment` before and after everything it does."""

    REASONS = ["lost", "timeout", "unreadable", "ollama_error", "cloud", "not_running"]

    def __init__(self, seed, moment):
        super().__init__()
        self.random = random.Random(seed)
        self.moment = moment
        self.is_healthy = False
        self.progress = [(0, 0), (1, 3), (2, 3), (3, 3)]

    def _begin(self, name):
        super()._begin(name)
        self.moment()
        if name == "check" and not self.is_healthy and self.random.random() < 0.1:
            self.problems["check"] = ModelError("", "missing")  # until it is downloaded
            raise self.problems["check"]
        if not self.is_healthy and self.random.random() < 0.06:
            raise ModelError("", self.random.choice(self.REASONS), "out of memory")

    def _fails(self):
        return not self.is_healthy and self.random.random() < 0.15

    def write(self, kind, part, facts, fact, asked, between):
        def watched_between():
            self.moment()
            between()
            self.moment()

        draft = super().write(kind, part, facts, fact, asked, watched_between)
        self.moment()
        return None if self._fails() else draft

    def grade(self, *arguments):
        grade = super().grade(*arguments)
        self.moment()
        return None if self._fails() else grade

    def download(self, go_on):
        def watched_go_on(done, total):
            self.moment()
            return go_on(done, total)

        super().download(watched_go_on)


def guard(data, student):
    """Let SQLite refuse every change that the worker must not make.

    It may only add questions, give a grade to an answer that has none, and mark facts. An error
    here gets into errors.log, and the tests look there.
    """
    connection = data._connection
    connection.create_function(
        "is_student", 0, lambda: getattr(student.is_acting, "value", False)
    )
    connection.executescript("""
        CREATE TEMP TRIGGER only_grades BEFORE UPDATE ON questions
        WHEN NOT is_student() AND NOT (
          OLD.given IS NOT NULL AND OLD.correct IS NULL AND OLD.kind = 'typed'
          AND NEW.correct IS NOT NULL AND NEW.feedback IS NOT NULL AND NEW.given = OLD.given
          AND NEW.question = OLD.question AND NEW.answer = OLD.answer
          AND NEW.round_id IS OLD.round_id AND NEW.position IS OLD.position)
        BEGIN SELECT RAISE(ABORT, 'the worker has changed a question'); END;
        CREATE TEMP TRIGGER no_answers BEFORE INSERT ON questions
        WHEN NEW.given IS NOT NULL OR NEW.correct IS NOT NULL
        BEGIN SELECT RAISE(ABORT, 'a new question has an answer'); END;
    """)
    for table in ("questions", "facts", "rounds", "parts", "topics"):
        connection.execute(f"""
            CREATE TEMP TRIGGER keep_{table} BEFORE DELETE ON {table} WHEN NOT is_student()
            BEGIN SELECT RAISE(ABORT, 'the worker has deleted something'); END
        """)
    for table in ("rounds", "parts", "topics", "settings"):
        connection.execute(f"""
            CREATE TEMP TRIGGER same_{table} BEFORE UPDATE ON {table} WHEN NOT is_student()
            BEGIN SELECT RAISE(ABORT, 'the worker has changed something'); END
        """)


def check_that_nothing_is_missing(data, worker):
    """What has to be there when Ollama works and the worker rests."""
    assert worker.model_state() == READY
    assert read(data, """
        SELECT questions.id FROM questions JOIN rounds ON rounds.id = round_id
        WHERE given IS NOT NULL AND correct IS NULL
    """) == []
    [(part_id, kind)] = read(data, "SELECT current_part, kind FROM settings")
    if part_id is None:
        return
    for round_id, size in read(
        data, "SELECT id, size FROM rounds WHERE part_id = ? AND position < size", part_id
    ):
        places = read(data, "SELECT count(*) FROM questions WHERE round_id = ?", round_id)
        assert places == [(size,)]
    [(facts,)] = read(data, "SELECT count(*) FROM facts WHERE part_id = ? AND failed = 0", part_id)
    [(ahead,)] = read(
        data,
        """
        SELECT count(*) FROM questions JOIN facts ON facts.id = fact_id
        WHERE part_id = ? AND round_id IS NULL AND kind = ?
        """,
        part_id,
        "typed" if kind == "typed" else "choice",
    )
    assert ahead >= min(4, facts)


@pytest.mark.parametrize("seed", range(4))
def test_3_a_student_acts_in_every_moment_of_a_step(data, make_worker, log, seed):
    chance = random.Random(seed)
    model = RandomModel(seed, lambda: chance.random() < 0.5 and student.act())
    worker = make_worker(lambda: model)
    student = RandomStudent(data, worker, seed)
    guard(data, student)
    student.is_acting.value = True
    add_notes(data, Cells=chance.randint(1, 15), Plants=chance.randint(1, 5))
    student.is_acting.value = False

    idle_steps = 0  # in a row, that have changed nothing and want to go on at once
    for _ in range(60):
        before = dump(data)
        pause = worker.step()
        assert pause in (0, 5, 10)
        idle_steps = idle_steps + 1 if pause == 0 and dump(data) == before else 0
        # A download, a look for Ollama, and a question that was dropped or a second look.
        assert idle_steps <= 4, model.calls[-6:]
        if pause > 0:
            student.act()
    assert not log.exists(), log.read_text()

    # Then the student is quiet and Ollama works.
    model.is_healthy = True
    model.moment = lambda: None
    run(worker)
    worker.start_download()  # does nothing, unless the model is missing
    worker.check_again()
    run(worker)
    check_that_nothing_is_missing(data, worker)
    assert not log.exists(), log.read_text()


@pytest.mark.parametrize("seed", range(6))
def test_3_a_student_acts_while_the_thread_works(data, make_worker, log, seed):
    """The same with the real thread, so nobody knows who comes first."""
    model = RandomModel(seed, lambda: time.sleep(0))  # lets the other thread in
    worker = make_worker(lambda: model)
    student = RandomStudent(data, worker, seed)
    guard(data, student)
    student.is_acting.value = True
    add_notes(data, Cells=6, Plants=3)
    worker.start()
    for _ in range(80):
        student.act()
    model.is_healthy = True
    model.problems.clear()

    # The thread needs a moment. This ends as soon as nothing is missing any more. The last
    # question can still have failed, and then only "Try again" helps a part with one fact.
    student.is_acting.value = True
    end = time.monotonic() + 10
    while True:
        try:
            check_that_nothing_is_missing(data, worker)
            break
        except AssertionError:
            assert time.monotonic() < end, (worker.model_state(), worker.is_stuck())
            worker.start_download()
            worker.check_again()
            time.sleep(0.005)
    assert not log.exists(), log.read_text()
    close_quickly(worker)
    data.close()
    wait_for_the_end()
    assert not log.exists(), log.read_text()


def close_quickly(worker):
    started = time.perf_counter()
    worker.close()
    assert time.perf_counter() - started < 1


@pytest.mark.parametrize("call", ["check", "write", "grade", "download"])
def test_3_the_program_is_closed_during_each_request(data, make_worker, tmp_path, log, call):
    change_settings(data, kind="typed")
    start_run(data, MODEL, DAY, add_notes(data, Cells=2)[0], "round")
    model = FakeModel()
    worker = make_worker(lambda: model)
    if call == "grade":
        run(worker)
        question = get_study(data, MODEL)["run"]["question"]
        answer_question(data, MODEL, question["id"], text=TYPED_RIGHT)
    if call == "download":
        model.problems["check"] = ModelError("", "missing")
        worker.step()
        worker.start_download()
    before = dump(data)

    has_begun = threading.Event()
    function = getattr(model, call)

    def watched(*arguments, **more):
        has_begun.set()
        model._wait()
        return function(*arguments, **more)

    setattr(model, call, watched)
    model.may_go_on.clear()
    worker.start()
    assert has_begun.wait(timeout=5)
    close_quickly(worker)
    data.close()
    model.may_go_on.set()
    wait_for_the_end()
    assert not log.exists(), log.read_text()

    again = Data(tmp_path / "study.sqlite")
    assert dump(again) == before
    again.close()


@pytest.mark.parametrize("moment", ["question", "grade"])
def test_3_another_program_uses_the_file(data, make_worker, tmp_path, log, moment):
    change_settings(data, kind="typed")
    start_run(data, MODEL, DAY, add_notes(data, Cells=2)[0], "round")
    model = FakeModel()
    worker = make_worker(lambda: model)
    worker.step()
    worker.step()
    if moment == "grade":
        question = get_study(data, MODEL)["run"]["question"]
        answer_question(data, MODEL, question["id"], text=TYPED_RIGHT)
    before = dump(data)
    data._connection.execute("PRAGMA busy_timeout = 0")  # the test does not wait for a second

    other = sqlite3.connect(tmp_path / "study.sqlite", isolation_level=None)
    other.execute("BEGIN IMMEDIATE")
    assert [worker.step(), worker.step()] == [10, 10]  # no busy loop
    assert dump(data) == before
    assert log.read_text().count("RequestError") == 2
    other.execute("ROLLBACK")
    other.close()

    run(worker)
    check_that_nothing_is_missing(data, worker)


# Parts of every size, criterion 2


@pytest.mark.parametrize(
    "facts, type, size", [(1, "round", 1), (4, "round", 4), (15, "round", 15), (1, "practice", 4)]
)
def test_2_a_run_about_a_part_of_this_size(data, make_worker, log, facts, type, size):
    change_settings(data, size=15)
    [part_id] = add_notes(data, Cells=facts)
    worker = make_worker(FakeModel)
    study = start_run(data, MODEL, DAY, part_id, type)
    assert study["run"]["size"] == size
    run(worker)
    questions = read(data, """
        SELECT kind, fact_id, question FROM questions WHERE round_id = 1 ORDER BY position
    """)
    choices = (size + 1) // 2
    assert [kind for kind, _, _ in questions] == ["choice"] * choices + ["typed"] * (size - choices)
    assert len({fact_id for _, fact_id, _ in questions}) == facts
    assert len({text for _, _, text in questions}) == size  # a fact is asked in other words
    ahead = read(data, "SELECT kind FROM questions WHERE round_id IS NULL")
    assert ahead == [("choice",)] * min(4, facts)
    assert not log.exists()


# Ollama on a real port, criteria 1, 3 and 5


class BreakingOllama:
    """Listens on a free port and sends exactly these bytes for each path, then hangs up.

    With None it never answers. `bodies` has what was sent to it, as pairs of path and JSON.
    """

    def __init__(self, **replies):
        self.replies = {"tags": tags_reply(), "generate": http_reply("{}"), **replies}
        self.bodies = []
        self.is_over = threading.Event()
        self.server = socket.create_server(("127.0.0.1", 0))
        self.url = f"http://127.0.0.1:{self.server.getsockname()[1]}"
        threading.Thread(target=self._listen, daemon=True).start()

    def _listen(self):
        while True:
            try:
                connection, _ = self.server.accept()
            except OSError:
                return  # the test is over
            threading.Thread(target=self._answer, args=(connection,), daemon=True).start()

    def _answer(self, connection):
        with connection, connection.makefile("rb") as request:
            path = request.readline().split()[1].decode().removeprefix("/api/")
            length = 0
            while (header := request.readline().strip()) != b"":
                name, _, value = header.partition(b":")
                if name.lower() == b"content-length":
                    length = int(value)
            self.bodies.append((path, json.loads(request.read(length) or b"null")))
            reply = self.replies[path]
            if reply is None:
                self.is_over.wait(timeout=30)
            else:
                connection.sendall(reply)


def http_reply(text, length=None):
    """Return a whole reply. With a larger length, it breaks off at the end of the text."""
    body = text.encode()
    length = len(body) if length is None else length
    return b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\nConnection: close\r\n\r\n" % length + body


def tags_reply():
    return http_reply('{"models": [{"name": "qwen3.5:4b"}]}')


@pytest.fixture
def make_ollama(monkeypatch):
    """Starts one that listens on a free port, in the place of the real one."""
    started = []

    def make(**replies):
        ollama = BreakingOllama(**replies)
        monkeypatch.setattr("coach.model.OLLAMA_URL", ollama.url)
        monkeypatch.setattr("window.local_model.OLLAMA_URL", ollama.url)
        started.append(ollama)
        return ollama

    yield make
    for ollama in started:
        ollama.is_over.set()
        ollama.server.close()


DRAFT = json.dumps({"question": "How many?", "right_answer": "It has five."})
LOST = "The connection to Ollama was lost. Your answers are saved."
UNREADABLE = "Ollama's reply cannot be read. Update Ollama. Your answers are saved."
BROKEN_REPLIES = {
    "nothing": (b"", LOST),
    "the first words": (http_reply(chunk(DRAFT[:20]), 5000), LOST),
    "half a line": (http_reply(chunk(DRAFT)[:60], 5000), LOST),
    "half a line as if it were all": (http_reply(chunk(DRAFT)[:60]), UNREADABLE),
    "a web page": (http_reply("<html><body>Hello</body></html>"), UNREADABLE),
}


@pytest.mark.parametrize("reply, text", BROKEN_REPLIES.values(), ids=BROKEN_REPLIES)
def test_3_ollama_breaks_off_and_comes_back(data, make_worker, log, make_ollama, reply, text):
    change_settings(data, kind="typed")
    start_run(data, MODEL, DAY, add_notes(data, Cells=1)[0], "round")
    ollama = make_ollama(chat=reply)
    worker = make_worker(make_local_model)
    assert [run(worker), run(worker)] == [10, 10]
    assert worker.model_state()["text"] == text
    assert [path for path, _ in ollama.bodies] == ["tags", "chat"] * 2
    assert dump(data)[0] == []
    assert read(data, "SELECT count(*) FROM facts WHERE failed = 1") == [(0,)]

    ollama.replies["chat"] = http_reply(chunk(DRAFT) + chunk("", done=True))
    run(worker)
    check_that_nothing_is_missing(data, worker)
    assert not log.exists()


def test_5_a_download_breaks_off_in_the_middle_of_a_line(data, make_worker, log, make_ollama):
    line = json.dumps({"status": "pulling", "digest": "sha256:a", "total": 9, "completed": 5})
    broken = http_reply(f'{line}\n{{"status": "pul', 5000)
    ollama = make_ollama(tags=http_reply('{"models": []}'), pull=broken)
    worker = make_worker(make_local_model)
    run(worker)
    worker.start_download()
    run(worker)
    state = worker.model_state()
    assert (state["state"], state["text"]) == (
        "missing", "The download has stopped. The connection to Ollama was lost."
    )
    assert ollama.bodies[1] == ("pull", {"model": "qwen3.5:4b"})
    ollama.replies.update(pull=http_reply('{"status": "success"}\n'), tags=tags_reply())
    worker.start_download()
    run(worker)
    assert worker.model_state() == READY
    assert not log.exists()


def test_3_closing_does_not_wait_for_an_ollama_that_is_silent(data, make_worker, log, make_ollama):
    start_run(data, MODEL, DAY, add_notes(data, Cells=1)[0], "round")
    ollama = make_ollama(chat=None, generate=None)
    worker = make_worker(make_local_model)
    worker.start()
    end = time.monotonic() + 10
    while "chat" not in [path for path, _ in ollama.bodies]:
        assert time.monotonic() < end
        time.sleep(0.005)
    close_quickly(worker)
    assert ollama.bodies[-1] == ("generate", {"model": "qwen3.5:4b", "keep_alive": 0})
    ollama.is_over.set()
    wait_for_the_end()


# Notes with difficult text, criterion 1


ODD_FACTS = [
    'It prints "Hello, {name}!" and {"question": "no"} and {0} and %s and a \\n.',
    "The smiley \U0001f600 is not the family \U0001f468\u200d\U0001f469\u200d\U0001f467 here.",
    "\u0639\u0627\u0635\u0645\u0629 \u0645\u0635\u0631 \u0647\u064a "
    "\u0627\u0644\u0642\u0627\u0647\u0631\u0629.",
    "One word has many letters: " + "a" * 470,
]


def test_1_difficult_text_arrives_as_it_is(data, make_worker, log):
    change_settings(data, kind="choice")
    notes = "# Odd\n\n## Part {0}\n" + "\n".join(f"- {fact}" for fact in ODD_FACTS)
    home = save_notes(data, MODEL, DAY, notes, "odd.md", replace=True)
    part_id = home["topics"][0]["parts"][0]["id"]
    draft = {
        "question": 'What is {"x"} \U0001f600?',
        "right_answer": "{five} \u0627\u0644",
        "wrong_answers": [{"text": f'"{n}" \\', "why_wrong": f"\u2067{n}%s\u2069"} for n in "123"],
    }
    asked = []

    def answer(request):
        if request.url.path != "/api/chat":
            return installed({"name": "qwen3.5:4b"})
        body = json.loads(request.content)
        fields = json.loads(body["messages"][1]["content"])
        asked.append(fields)
        if "options" not in fields:
            return model_reply(json.dumps(draft))
        return model_reply(json.dumps({
            letter: {"reason": "So.", "is_right": text == draft["right_answer"]}
            for letter, text in fields["options"].items()
        }))

    worker = make_worker(lambda: LocalModel(httpx.MockTransport(answer)))
    start_run(data, MODEL, DAY, part_id, "round")
    run(worker)
    writing = [fields for fields in asked if "fact" in fields]
    assert [fields["fact"] for fields in writing[:4]] == ODD_FACTS
    assert writing[0]["category"] == "Part {0}"
    assert writing[0]["notes"] == "\n".join(f"- {fact}" for fact in ODD_FACTS)

    question = get_study(data, MODEL)["run"]["question"]
    assert question["text"] == draft["question"]
    right = question["options"].index(draft["right_answer"])
    wrong = (right + 1) % 4
    shown = answer_question(data, MODEL, question["id"], option=wrong)["run"]["question"]
    assert (shown["right_option"], shown["sentence"]) == (right, ODD_FACTS[0])
    assert {"text": shown["options"][wrong], "why_wrong": shown["reason"]} in draft["wrong_answers"]
    assert not log.exists()


# Clicks and answers that come while the thread is busy, criteria 2 and 5


def test_5_going_on_while_the_stopped_download_ends(data, make_worker, log):
    """The student goes on when the thread has noticed the stop, but not ended the download yet."""
    model = FakeModel()
    model.problems["check"] = ModelError("", "missing")
    worker = make_worker(lambda: model)
    worker.step()
    download = model.download

    def stopped_download(go_on):
        model.download = download
        worker.stop_download()
        assert not go_on(1, 3)
        worker.start_download()  # before the connection is closed
        assert worker.model_state()["state"] == "downloading"

    model.download = stopped_download
    worker.start_download()
    run(worker)
    assert worker.model_state() == READY


def test_2_a_grade_does_not_wait_for_a_second_draft():
    """ "A grade never waits for a whole question" in the design."""
    bad = {"question": "Is five right?", "right_answer": "five", "wrong_answers": []}
    fake = FakeOllama(model_reply(json.dumps(bad)))
    requests_before_grade = []
    LocalModel(fake.transport).write(
        "choice", "Cells", ["A fact."], "A fact.", [],
        between=lambda: requests_before_grade.append(len(fake.requests)),
    )
    assert {1, 2} <= set(requests_before_grade)  # after each draft that was thrown away
