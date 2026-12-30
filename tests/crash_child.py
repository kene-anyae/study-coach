"""One run of the coach in a process of its own, for the crash tests in test_whole_coach.py.

    python tests/crash_child.py FOLDER [MOMENT]

The session file and the answers of the fake Mastery API are files in FOLDER, so the next run
finds them. At MOMENT the process ends itself, as if somebody had killed it. Without MOMENT it
goes on until question 2, and the student quits there.
"""

import json
import os
import sys
import time
from pathlib import Path

from coach.nodes import Nodes
from coach.notes import Notes
from coach.screen import Screen
from coach.session import open_sessions, run_session
from exercises.ex4_build_graph import build_graph
from fakes import CarefulStudent, FakeApi, FakeModel

FOLDER = Path(sys.argv[1])
KILL_AT = sys.argv[2] if len(sys.argv) > 2 else None

ANSWERS_FILE = FOLDER / "answers.json"


def moment(name):
    """End the process if this is the moment. Nothing is cleaned up, as after a real kill."""
    if name == KILL_AT:
        os._exit(9)


class Student(CarefulStudent):
    def read(self, prompt):
        moment("question on screen" if "Your answer" in prompt else "grade on screen")
        return super().read(prompt)


class Model(FakeModel):
    def grade_answer(self, notes, question, answer):
        moment("grading")
        return super().grade_answer(notes, question, answer)


class Api(FakeApi):
    """Keeps its answers in a file, because memory is lost with the process."""

    def __init__(self):
        super().__init__("Biology", ["Cells"])
        if ANSWERS_FILE.exists():
            self.answers = json.loads(ANSWERS_FILE.read_text())

    def record_answer(self, topic, category, correct):
        moment("before the POST")
        super().record_answer(topic, category, correct)
        ANSWERS_FILE.write_text(json.dumps(self.answers))
        moment("POST finished, but no reply yet")


def watch(saver, api):
    """Add the moments in which LangGraph saves, and make the disk slow.

    On a fast disk, a step may be saved in time by luck. The slow one shows whether the coach
    really waits for it, which is what durability="sync" is for.
    """
    real_put, real_put_writes = saver.put, saver.put_writes

    def put(*arguments):  # saves the state after a step
        time.sleep(0.05)
        return real_put(*arguments)

    def put_writes(config, writes, *more):  # saves a reply, or what one node returned
        if ("__resume__", "right") in writes:
            moment("answer typed, but not saved")
        if api.answers:
            moment("after the POST")
        return real_put_writes(config, writes, *more)

    saver.put, saver.put_writes = put, put_writes


def main():
    notes = Notes("Biology", {"Cells": "A cell has a nucleus."}, has_intro=False)
    student, api = Student(), Api()
    with open_sessions(FOLDER / "sessions.sqlite") as saver:
        watch(saver, api)
        graph = build_graph(Nodes(notes, Model(), api), saver)
        run_session(graph, "Biology", Screen(student.read, student.write))
    print("\n".join(student.screen))


if __name__ == "__main__":
    main()
