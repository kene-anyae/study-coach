"""What the other tests of the window's data would not notice. The numbers are the criteria of #19.

The last test is a student who does random things. What has to come out is calculated here again,
only from docs/window/design.md and api.md.
"""

import random
from dataclasses import dataclass, field
from datetime import date, timedelta

import pytest

from window.data import Data, RequestError
from window.study import (
    answer_question,
    change_grade,
    find_question_to_write,
    get_study,
    mark_failed,
    next_question,
    open_part,
    save_question,
    start_run,
    undo_answer,
)
from window.topics import check_notes, delete_topic, get_home, save_notes, save_settings
from window_fakes import (
    DAY,
    MODEL,
    add_notes,
    finish_run,
    grade_answer,
    make_notes,
    read,
    reply_to,
    write_all,
    write_question,
)

OPTIONS = [{"text": "right", "why": None}]
OPTIONS += [{"text": f"wrong {n}", "why": "No."} for n in (1, 2, 3)]


@pytest.fixture
def data(tmp_path):
    data = Data(tmp_path / "study.sqlite")
    yield data
    data.close()


def change_settings(data, kind="mix", size=10):
    save_settings(data, MODEL, DAY, kind, size, True, True, "late-night")


def dump(data):
    """Return everything that is saved, to see that a request has changed nothing."""
    tables = ("topics", "parts", "facts", "rounds", "questions", "settings")
    return {table: read(data, f"SELECT * FROM {table}") for table in tables}


def error_from(function, *arguments, **fields):
    """Return the code of the error, or None if the request is not refused."""
    try:
        function(*arguments, **fields)
    except RequestError as error:
        return error.code
    return None


@pytest.mark.parametrize(
    "old, new",
    [(("Maße", "Straße"), ("MASSE", "STRASSE")), (("MASSE", "STRASSE"), ("Maße", "Straße"))],
)
def test_criterion_3_sharp_s_and_ss_are_the_same_name(data, old, new):
    """casefold() of design.md says so. With lower(), these would be two topics."""
    save_notes(data, MODEL, DAY, f"# {old[0]}\n## {old[1]}\n- A street is long.", None, False)
    finish_run(data, 1, "round", right=1)

    text = f"# {new[0]}\n## {new[1]}\n- A street is very long."
    assert check_notes(data, text, None)["replaces"]["removed"] == []
    assert error_from(save_notes, data, MODEL, DAY, text, None, False) == "topic_exists"
    [topic] = save_notes(data, MODEL, DAY, text, None, True)["topics"]
    [part] = topic["parts"]
    assert (topic["name"], part["id"], part["name"]) == (new[0], 1, new[1])
    assert (part["last_right"], part["mastered"]) == (1, True)


def test_criterion_4_a_question_that_was_being_written_does_not_ask_twice_about_a_fact(data):
    """Two questions in a round are about two different facts, if the part has enough of them."""
    [part_id] = add_notes(data, Cells=5)
    change_settings(data, kind="typed", size=5)
    open_part(data, MODEL, part_id)
    write_all(data)  # typed questions about the facts 1 to 4
    change_settings(data, kind="mix", size=5)
    write_question(data)  # a choice about fact 5
    job = find_question_to_write(data)
    assert (job["fact"], job["kind"]) == ("Cells fact number 1", "choice")

    # The student starts while the model writes this one. The round takes the typed question 1.
    start_run(data, MODEL, DAY, part_id, "round")
    save_question(data, job["fact_id"], job["kind"], "Which?", "right", OPTIONS)
    write_all(data)
    facts = read(data, "SELECT fact_id FROM questions WHERE round_id = 1")
    assert sorted(facts) == [(1,), (2,), (3,), (4,), (5,)]


def test_criterion_4_a_failed_fact_does_not_make_the_round_shorter(data):
    """The size comes from all facts. One of the others is asked about twice instead."""
    [part_id] = add_notes(data, Cells=5)
    open_part(data, MODEL, part_id)
    mark_failed(data, 1)
    assert get_study(data, MODEL)["notes"]["size"] == 5
    assert start_run(data, MODEL, DAY, part_id, "round")["run"]["size"] == 5


def test_criterion_5_a_late_next_does_not_show_the_old_result_during_a_new_round(data):
    [part_id] = add_notes(data, Cells=5)
    finish_run(data, part_id, "round", right=0)
    [[last_question]] = read(data, "SELECT id FROM questions WHERE round_id = 1 AND position = 4")
    study = start_run(data, MODEL, DAY, part_id, "round")
    before = dump(data)
    assert next_question(data, MODEL, DAY, last_question) == study
    assert dump(data) == before


def test_criterion_5_a_late_answer_does_not_hit_a_new_question(data):
    """Numbers of questions are never used twice, also if the newest ones were deleted."""
    [part_id] = add_notes(data, Cells=5)
    change_settings(data, kind="choice")
    start_run(data, MODEL, DAY, part_id, "round")
    write_all(data)
    old = [question_id for [question_id] in read(data, "SELECT id FROM questions")]

    add_notes(data, Cells=6)
    start_run(data, MODEL, DAY, part_id, "round")
    write_all(data)
    for question_id in old:
        assert error_from(answer_question, data, MODEL, question_id, option=0) == "not_found"
    assert get_study(data, MODEL)["run"]["question"]["state"] == "open"


def test_criterion_5_deleting_twice_does_not_hit_a_new_topic(data):
    add_notes(data, Cells=5)
    delete_topic(data, MODEL, DAY, 1)
    add_notes(data, Cells=5)
    assert len(delete_topic(data, MODEL, DAY, 1)["topics"]) == 1


# A student who does random things


@dataclass
class Run:
    type: str
    size: int
    marks: list  # "right", "wrong" or None
    position: int = 0


@dataclass
class Part:
    """What the documents say about a part."""

    facts: int
    last: tuple = (None, None)
    step: int | None = None
    due: date | None = None
    run: Run | None = None
    left: list = field(default_factory=list)  # the questions that the student has left

    def start(self, type):
        size = min(10, self.facts) if type == "round" else 4
        self.run = Run(type, size, [None] * size)

    def go_on(self, today):
        """ "Next question". After the last one, the rules of design.md."""
        run = self.run
        run.position += 1
        if run.position < run.size:
            return
        self.run = None
        right = run.marks.count("right")
        if run.type == "practice":
            self.start("round")
            return
        if run.type == "round":
            self.last = (right, run.size)
            self.step = 0 if right >= 0.9 * run.size else None
        elif right == 4:
            self.step = min(self.step + 1, 2)
        elif right < 3:
            self.last, self.step = (right, 4), None
        self.due = None if self.step is None else today + timedelta(days=(3, 7, 21)[self.step])


class Student:
    def __init__(self, path, seed):
        self.random = random.Random(seed)
        self.path = path
        self.data = Data(path)
        self.today = DAY
        self.facts = {"First": 3, "Second": 11}
        ids = add_notes(self.data, **self.facts)
        self.parts = {id: Part(facts) for id, facts in zip(ids, self.facts.values())}
        self.part = None  # the part that was opened last
        self.care = 1  # how often an answer is right

    def step(self):
        """Do one thing and return its name."""
        actions = {
            self.go_on: 80, self.click_anywhere: 12, self.open_or_start: 4, self.wait: 2,
            self.close_and_open: 2, self.replace_notes: 0.5,
        }
        [action] = self.random.choices(list(actions), list(actions.values()))
        action()
        return action.__name__

    def request(self, function, *arguments, refused=None, **fields):
        """Send the request twice. A refused one, and the second one, must not change anything."""
        before = dump(self.data)
        assert error_from(function, self.data, MODEL, *arguments, **fields) == refused
        if refused is None:
            before = dump(self.data)
            assert error_from(function, self.data, MODEL, *arguments, **fields) is None
        assert dump(self.data) == before

    def go_on(self):
        """Do what comes next in the run that is on the screen."""
        if self.part is None or self.part.run is None:
            return self.open_or_start()
        run = self.part.run
        question = get_study(self.data, MODEL)["run"]["question"]
        if question is None:
            write_question(self.data)
        elif question["state"] == "open":
            if run.position == 0:
                self.care = self.random.choice([1, 0.9, 0.7, 0.4])
            is_right = self.random.random() < self.care
            self.request(answer_question, question["id"], **reply_to(question, is_right))
            if question["kind"] == "typed":
                grade_answer(self.data)
            run.marks[run.position] = "right" if is_right else "wrong"
        elif self.random.random() < 0.8:
            self.request(next_question, self.today, question["id"])
            self.part.left.append(question["id"])
            self.part.go_on(self.today)
        elif question["kind"] == "choice":
            self.request(undo_answer, question["id"])
            run.marks[run.position] = None
        else:
            is_right = self.random.random() < 0.5
            self.request(change_grade, question["id"], is_right)
            run.marks[run.position] = "right" if is_right else "wrong"

    def click_anywhere(self):
        """Requests that come too late, too early, or for nothing."""
        self.request(answer_question, 10**6, option=0, refused="not_found")
        left = [question_id for part in self.parts.values() for question_id in part.left]
        if left:
            question_id = self.random.choice(left)
            self.request(answer_question, question_id, dont_know=True)
            self.request(next_question, self.today, question_id)
            self.request(undo_answer, question_id, refused="not_now")
            self.request(change_grade, question_id, True, refused="not_now")
        run = get_study(self.data, MODEL)["run"]
        if run and run["question"] and run["question"]["state"] == "open":
            question_id = run["question"]["id"]
            self.request(next_question, self.today, question_id, refused="not_now")
            self.request(answer_question, question_id, option=4, refused="invalid")

    def open_or_start(self):
        part_id = self.random.choice(list(self.parts))
        part = self.parts[part_id]
        if self.random.random() < 0.3:
            self.request(open_part, part_id)
            self.part = part
            return
        type = self.random.choice(["practice", "practice", "round", "review"])
        if part.due is None:
            can_start = type != "review"
        else:
            can_start = type == "review" and part.due <= self.today
        if part.run is None and not can_start:
            self.request(start_run, self.today, part_id, type, refused="not_now")
            return
        self.request(start_run, self.today, part_id, type)
        self.part = part
        if part.run is None:
            part.start(type)

    def wait(self):
        self.today += timedelta(days=self.random.choice([1, 3, 7, 30]))

    def close_and_open(self):
        self.data.close()
        self.data = Data(self.path)

    def replace_notes(self):
        """New facts for one part. Its result, step and day stay, and its run starts again."""
        name, part = self.random.choice(list(zip(self.facts, self.parts.values())))
        self.facts[name] = part.facts = 14 - part.facts
        part.run, part.left = None, []
        text = make_notes(**self.facts)
        self.request(save_notes, self.today, text, None, True)

    def check(self):
        """Compare the home screen and the question screen with what the documents say."""
        home = get_home(self.data, MODEL, self.today)
        for shown, part in zip(home["topics"][0]["parts"], self.parts.values(), strict=True):
            run = part.run
            assert shown["facts"] == part.facts
            assert (shown["last_right"], shown["last_total"]) == part.last
            assert shown["mastered"] == (part.step is not None)
            days = None if part.due is None else max(0, (part.due - self.today).days)
            assert shown["comes_back_in"] == days
            assert shown["open_run"] == (run and {
                "type": run.type,
                "position": run.position,
                "size": run.size,
                "right": run.marks.count("right"),
            })

        study = get_study(self.data, MODEL)
        if self.part is None or self.part.run is None:
            is_learning = self.part is not None and self.part.step is None
            assert study["stage"] == ("notes" if is_learning else "none")
            return
        run = self.part.run
        assert study["run"]["marks"] == run.marks
        question = study["run"]["question"]
        if question is not None:
            is_choice = run.position < (run.size + 1) // 2
            assert question["kind"] == ("choice" if is_choice else "typed")
            # The right answer is only there after the student has answered.
            is_answered = run.marks[run.position] is not None
            assert (question["answer"] == "right") == is_answered
            assert (question["right_option"] is not None) == (is_answered and is_choice)


def test_criteria_4_5_6_a_student_who_does_random_things(tmp_path):
    student = Student(tmp_path / "study.sqlite", seed=1)  # the same steps each time
    done = []
    try:
        for _ in range(900):
            done.append(student.step())
            student.check()
    except Exception as error:
        error.add_note(f"Step {len(done)}. The last steps: {done[-10:]}")
        raise
    finally:
        finished = read(student.data, "SELECT DISTINCT type FROM rounds WHERE position = size")
        student.data.close()
    assert len(finished) == 3  # it was long enough for a practice, a round and a review
