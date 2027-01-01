"""One practice and one round in a process of its own, for test_window_crash.py.

    python tests/window_crash_child.py FILE MOMENT

A moment is for example "before round 1 answer": everything that belongs to the answer to the first
question is written, but not saved yet. There the process ends itself, as if somebody had killed it.
"""

import os
import sys
from contextlib import contextmanager
from pathlib import Path

from window.data import Data
from window.study import start_run
from window_fakes import DAY, MODEL, add_notes, find_step, take_step

FILE = Path(sys.argv[1])
KILL_AT = sys.argv[2]


class WatchedData(Data):
    """Knows which step is under way, and can end the process before and after its save."""

    step = ""

    @contextmanager
    def transaction(self):
        with super().transaction() as connection:
            changes_before = connection.total_changes
            yield connection
            is_save = connection.total_changes > changes_before
            if is_save:
                self.moment("before")
        if is_save:
            self.moment("after")

    def moment(self, when):
        if f"{when} {self.step}" == KILL_AT:
            os._exit(9)  # nothing is cleaned up, as after a real kill


def main():
    data = WatchedData(FILE)
    data.step = "notes"
    [part_id] = add_notes(data, Cells=2)

    data.step = "start"
    study = start_run(data, MODEL, DAY, part_id, "practice")
    while study["stage"] == "question":
        run = study["run"]
        data.step = f"{run['type']} {run['position'] + 1} {find_step(study)}"
        study = take_step(data, study)


if __name__ == "__main__":
    main()
