"""A run: start, answer, take back, change the grade, go on, the result. And what the model does.

The functions for the page return Study of api.md as a dictionary, or raise RequestError.
"""

import json
from datetime import date
from sqlite3 import Connection, Row

from coach.notes import clean_text
from window.data import Data, RequestError
from window.facts import is_same_sentence, is_same_text, read_blocks
from window.rules import SHORT_SIZE, after_review, after_round, kind_at, needed, round_size
from window.topics import choose_next_part, days_until, list_parts, read_settings

MAX_ANSWER_LENGTH = 2000
AHEAD = 4  # so many questions wait for the next run

# What is saved as the answer after "I don't know". An empty text is never accepted, so it cannot
# mean anything else.
DONT_KNOW = ""


# The requests of the page


def get_study(data: Data, model: dict, stuck: bool = False) -> dict:
    """Return Study for the part that was opened last.

    `model` goes into it as it is. `stuck` says that the worker has stopped for this part.
    """
    with data.transaction() as connection:
        return build_study(connection, model, stuck)


def open_part(data: Data, model: dict, part_id: int) -> dict:
    with data.transaction() as connection:
        remember_part(connection, find_part(connection, part_id))
        return build_study(connection, model)


def start_run(data: Data, model: dict, today: date, part_id: int, type: str) -> dict:
    """Start a practice, a round or a review. A run that is open already goes on instead."""
    if type not in ("practice", "round", "review"):
        raise RequestError("invalid")
    with data.transaction() as connection:
        part = find_part(connection, part_id)
        if find_open_run(connection, part_id) is None:
            if not can_start(connection, part, type, today):
                raise RequestError("not_now")
            create_run(connection, part_id, type)
        remember_part(connection, part)
        return build_study(connection, model)


def answer_question(
    data: Data,
    model: dict,
    question_id: int,
    option: int | None = None,
    text: str | None = None,
    dont_know: bool | None = None,
) -> dict:
    """Save the first answer to a question: an option, a text or "I don't know"."""
    with data.transaction() as connection:
        question = find_question(connection, question_id)
        if question["given"] is None:
            check_on_screen(connection, question)
            given = read_answer(question["kind"], option, text, dont_know)
            connection.execute(
                "UPDATE questions SET given = ?, correct = ? WHERE id = ?",
                (given, grade_at_once(question, given), question_id),
            )
        return build_study(connection, model)


def undo_answer(data: Data, model: dict, question_id: int) -> dict:
    """Take back the answer to a choice."""
    with data.transaction() as connection:
        question = find_question(connection, question_id)
        check_on_screen(connection, question)
        if question["kind"] == "typed":
            raise RequestError("not_now")
        connection.execute(
            "UPDATE questions SET given = NULL, correct = NULL WHERE id = ?", (question_id,)
        )
        return build_study(connection, model)


def change_grade(data: Data, model: dict, question_id: int, correct: bool) -> dict:
    """Save the student's own decision about a typed answer.

    What the model wrote is deleted then, because it gives the reason for the other grade.
    """
    with data.transaction() as connection:
        question = find_question(connection, question_id)
        check_on_screen(connection, question)
        has_no_grade = question["correct"] is None
        if question["kind"] == "choice" or has_no_grade or question["given"] == DONT_KNOW:
            raise RequestError("not_now")
        connection.execute(
            "UPDATE questions SET correct = ?, feedback = NULL WHERE id = ? AND correct != ?",
            (correct, question_id, correct),
        )
        return build_study(connection, model)


def next_question(data: Data, model: dict, today: date, question_id: int) -> dict:
    """Leave this question. Return the next one, or the result after the last one."""
    with data.transaction() as connection:
        question = find_question(connection, question_id)
        if is_on_screen(connection, question):
            if question["correct"] is None:
                raise RequestError("not_now")
            leave_question(connection, question["round_id"], today)

        run = connection.execute(
            "SELECT * FROM rounds WHERE id = ?", (question["round_id"],)
        ).fetchone()
        if run is None or question["position"] > run["position"]:
            raise RequestError("not_now")  # the student has never seen this question

        # The result is not saved as a place where the student is. So the same request twice
        # has to find it again.
        if run["position"] == run["size"] and run["type"] != "practice":
            is_open = find_open_run(connection, run["part_id"]) is not None
            is_current = read_settings(connection)["current_part"] == run["part_id"]
            if is_current and not is_open:
                return build_result(connection, model, run, today)
        return build_study(connection, model)


# Parts and runs


def find_part(connection: Connection, part_id: int) -> Row:
    part = connection.execute(
        """
        SELECT parts.id, parts.name, topic_id, topics.name AS topic, step, due
        FROM parts JOIN topics ON topics.id = topic_id WHERE parts.id = ?
        """,
        (part_id,),
    ).fetchone()
    if part is None:
        raise RequestError("not_found")
    return part


def find_current_part(connection: Connection) -> Row | None:
    """Return the part that was opened last."""
    part_id = read_settings(connection)["current_part"]
    return None if part_id is None else find_part(connection, part_id)


def remember_part(connection: Connection, part: Row) -> None:
    connection.execute("UPDATE settings SET current_part = ?", (part["id"],))


def find_open_run(connection: Connection, part_id: int) -> Row | None:
    return connection.execute(
        "SELECT * FROM rounds WHERE part_id = ? AND position < size", (part_id,)
    ).fetchone()


def can_start(connection: Connection, part: Row, type: str, today: date) -> bool:
    """A mastered part can only start a review, from its day on. Another part everything else."""
    if part["step"] is None:
        return type != "review"
    reviews = read_settings(connection)["reviews"]
    return type == "review" and reviews == 1 and days_until(part["due"], today) == 0


def count_facts(connection: Connection, part_id: int) -> int:
    [number] = connection.execute(
        "SELECT count(*) FROM facts WHERE part_id = ?", (part_id,)
    ).fetchone()
    return number


def create_run(connection: Connection, part_id: int, type: str) -> None:
    """Start a run with the settings of this moment and the questions that were written ahead."""
    settings = read_settings(connection)
    size = SHORT_SIZE
    if type == "round":
        size = round_size(settings["size"], count_facts(connection, part_id))
    round_id = connection.execute(
        "INSERT INTO rounds (part_id, type, kind, size) VALUES (?, ?, ?, ?)",
        (part_id, type, settings["kind"], size),
    ).lastrowid

    for position in range(size):
        kind = kind_at(position, size, settings["kind"])
        question_id = find_question_ahead(connection, part_id, round_id, kind)
        if question_id is not None:
            connection.execute(
                "UPDATE questions SET round_id = ?, position = ? WHERE id = ?",
                (round_id, position, question_id),
            )


def find_question_ahead(
    connection: Connection, part_id: int, round_id: int, kind: str
) -> int | None:
    """Return the oldest question of this kind that was written ahead, or None.

    It must not be about a fact that the run has already. That can happen if both kinds were
    written ahead, because the setting was changed.
    """
    [question_id] = connection.execute(
        """
        SELECT min(questions.id) FROM questions JOIN facts ON facts.id = fact_id
        WHERE part_id = ? AND round_id IS NULL AND kind = ?
          AND fact_id NOT IN (SELECT fact_id FROM questions WHERE round_id = ?)
        """,
        (part_id, kind, round_id),
    ).fetchone()
    return question_id


def find_empty_places(connection: Connection, run: Row) -> list[tuple[int, str]]:
    """Return the places of a run that have no question yet, each with its kind."""
    rows = connection.execute("SELECT position FROM questions WHERE round_id = ?", (run["id"],))
    filled = {row["position"] for row in rows}
    return [
        (position, kind_at(position, run["size"], run["kind"]))
        for position in range(run["size"])
        if position not in filled
    ]


# Questions and answers


def find_question(connection: Connection, question_id: int) -> Row:
    question = connection.execute(
        """
        SELECT questions.*, text AS sentence FROM questions JOIN facts ON facts.id = fact_id
        WHERE questions.id = ?
        """,
        (question_id,),
    ).fetchone()
    if question is None:
        raise RequestError("not_found")
    return question


def is_on_screen(connection: Connection, question: Row) -> bool:
    """Say whether the open run of the part that was opened last is at this question."""
    part_id = read_settings(connection)["current_part"]
    run = find_open_run(connection, part_id)
    place = (question["round_id"], question["position"])
    return run is not None and place == (run["id"], run["position"])


def check_on_screen(connection: Connection, question: Row) -> None:
    if not is_on_screen(connection, question):
        raise RequestError("not_now")


def read_answer(
    kind: str, option: int | None, text: str | None, dont_know: bool | None
) -> str:
    """Check what the student has sent and return it as it is saved."""
    sent = [value for value in (option, text, dont_know) if value is not None]
    if len(sent) != 1:
        raise RequestError("invalid")
    if dont_know is True:
        return DONT_KNOW
    # type() and not isinstance(), because for Python True is the number 1.
    if kind == "choice" and type(option) is int and option in range(4):
        return str(option)
    if kind == "typed" and isinstance(text, str):
        return check_text(text)
    raise RequestError("invalid")


def check_text(text: str) -> str:
    text = clean_text(text).strip()
    if not text:
        raise RequestError("empty_answer")
    if len(text) > MAX_ANSWER_LENGTH:
        raise RequestError("answer_too_long")
    return text


def grade_at_once(question: Row, given: str) -> bool | None:
    """Return whether the answer is right, or None if the model has to read it."""
    if given == DONT_KNOW:
        return False
    if question["kind"] == "typed":
        # Somebody who has learned the sentence by heart is right. The model once said they were not.
        by_heart = [question["answer"], question["sentence"]]
        return True if any(is_same_sentence(given, text) for text in by_heart) else None
    return int(given) == find_right_option(json.loads(question["options"]))


def find_right_option(options: list[dict]) -> int:
    """Return the number of the only option without a reason why it is wrong."""
    return [option["why"] for option in options].index(None)


def leave_question(connection: Connection, round_id: int, today: date) -> None:
    """Go on to the next place of the run. After the last one, save what follows from it."""
    connection.execute("UPDATE rounds SET position = position + 1 WHERE id = ?", (round_id,))
    run = connection.execute("SELECT * FROM rounds WHERE id = ?", (round_id,)).fetchone()
    if run["position"] < run["size"]:
        return
    if run["type"] == "practice":
        create_run(connection, run["part_id"], "round")
    else:
        save_result(connection, run, today)


def save_result(connection: Connection, run: Row, today: date) -> None:
    """Save the step of the part and the day it comes back, and the result if it counts."""
    right = count_right(connection, run["id"])
    if run["type"] == "review":
        old_step = find_part(connection, run["part_id"])["step"]
        step, due = after_review(old_step, right, today)
    else:
        step, due = after_round(right, run["size"], today)
    connection.execute(
        "UPDATE parts SET step = ?, due = ? WHERE id = ?",
        (step, None if due is None else due.isoformat(), run["part_id"]),
    )
    # A part that stays mastered keeps the result of its round.
    if run["type"] == "round" or step is None:
        connection.execute(
            "UPDATE parts SET last_right = ?, last_total = ? WHERE id = ?",
            (right, run["size"], run["part_id"]),
        )


def count_right(connection: Connection, round_id: int) -> int:
    """Count the right answers. There is no saved number that could be wrong."""
    [right] = connection.execute(
        "SELECT count(*) FROM questions WHERE round_id = ? AND correct = 1", (round_id,)
    ).fetchone()
    return right


# The object for the page


def build_study(connection: Connection, model: dict, stuck: bool = False) -> dict:
    """Return what is on the screen now."""
    study = {
        "stage": "none",
        "part": None,
        "model": model,
        "notes": None,
        "run": None,
        "result": None,
    }
    part = find_current_part(connection)
    if part is None:
        return study
    run = find_open_run(connection, part["id"])
    if run is not None:
        shown = build_run(connection, run, stuck)
        return study | {"stage": "question", "part": build_part(part), "run": shown}
    if part["step"] is not None:
        return study  # a mastered part has nothing to show
    notes = build_notes(connection, part["id"])
    return study | {"stage": "notes", "part": build_part(part), "notes": notes}


def build_part(part: Row) -> dict:
    return {key: part[key] for key in ("id", "name", "topic_id", "topic")}


def build_notes(connection: Connection, part_id: int) -> dict:
    """Return what stands on the page before a round."""
    settings = read_settings(connection)
    [notes] = connection.execute("SELECT notes FROM parts WHERE id = ?", (part_id,)).fetchone()
    [last_round_id] = connection.execute(
        "SELECT max(id) FROM rounds WHERE part_id = ? AND type != 'practice'", (part_id,)
    ).fetchone()
    missed = find_missed(connection, last_round_id)
    size = round_size(settings["size"], count_facts(connection, part_id))
    return {
        "blocks": read_blocks(notes),
        "missed": missed,
        "practice": settings["practice"] == 1 and not missed,
        "size": size,
        "needed": needed(size),
    }


def find_missed(connection: Connection, round_id: int | None) -> list[dict]:
    """Return the questions of a run with a wrong answer: what was given, and what is right."""
    rows = connection.execute(
        """
        SELECT questions.*, text AS sentence FROM questions JOIN facts ON facts.id = fact_id
        WHERE round_id = ? AND correct = 0 ORDER BY questions.position
        """,
        (round_id,),
    )
    return [build_missed(build_question(row)) for row in rows]


def build_missed(question: dict) -> dict:
    picked = question["picked"]
    return {
        "question": question["text"],
        "given": question["written"] if picked is None else question["options"][picked],
        "why": question["feedback"] if picked is None else question["reason"],
        "answer": question["answer"],
        "sentence": question["sentence"],
        "same_text": question["same_text"],
    }


def build_run(connection: Connection, run: Row, stuck: bool) -> dict:
    rows = connection.execute(
        """
        SELECT questions.*, text AS sentence FROM questions JOIN facts ON facts.id = fact_id
        WHERE round_id = ?
        """,
        (run["id"],),
    )
    questions = {row["position"]: row for row in rows}
    marks = {None: None, 0: "wrong", 1: "right"}
    grades = {position: row["correct"] for position, row in questions.items()}

    question = questions.get(run["position"])
    waiting = None
    if question is None:
        waiting = "question"
        # Without a fact that can be used, no question will ever come.
        stuck = stuck or count_usable_facts(connection, run["part_id"]) == 0
    elif find_state(question) == "grading":
        waiting = "grade"
    return {
        "type": run["type"],
        "size": run["size"],
        "position": run["position"],
        "marks": [marks[grades.get(position)] for position in range(run["size"])],
        "waiting": waiting,
        "stuck": stuck and waiting == "question",
        "question": None if question is None else build_question(question),
    }


def find_state(question: Row) -> str:
    if question["given"] is None:
        return "open"
    return "grading" if question["correct"] is None else "graded"


def build_question(question: Row) -> dict:
    """Return the question. What is right is only in it after the answer has a grade."""
    is_choice = question["kind"] == "choice"
    is_graded = find_state(question) == "graded"
    has_answer = question["given"] not in (None, DONT_KNOW)
    fields = {
        "id": question["id"],
        "kind": question["kind"],
        "text": question["question"],
        "options": None,
        "state": find_state(question),
        "dont_know": question["given"] == DONT_KNOW,
        "picked": None,
        "written": None,
        "correct": None,
        "right_option": None,
        "answer": None,
        "sentence": None,
        "same_text": None,
        "reason": None,
        "feedback": None,
    }
    if is_graded:
        fields["correct"] = question["correct"] == 1
        fields["answer"] = question["answer"]
        fields["sentence"] = question["sentence"]
        fields["same_text"] = is_same_text(question["answer"], question["sentence"])
        fields["feedback"] = question["feedback"]
    if has_answer and not is_choice:
        fields["written"] = question["given"]
    if is_choice:
        options = json.loads(question["options"])
        fields["options"] = [option["text"] for option in options]
        if is_graded:
            fields["right_option"] = find_right_option(options)
        if has_answer:
            fields["picked"] = int(question["given"])
            fields["reason"] = options[fields["picked"]]["why"]  # None for the right option
    return fields


def build_result(connection: Connection, model: dict, run: Row, today: date) -> dict:
    """Return the result of a finished round or review."""
    part = find_part(connection, run["part_id"])
    next_part = choose_next_part(list_parts(connection, part["topic_id"], today))
    if next_part is not None:
        next_part = {"id": next_part["id"], "name": next_part["name"]}

    right = count_right(connection, run["id"])
    enough = SHORT_SIZE - 1 if run["type"] == "review" else needed(run["size"])
    passed = right >= enough
    reviews = read_settings(connection)["reviews"]
    result = {
        "type": run["type"],
        "right": right,
        "size": run["size"],
        "needed": enough,
        "passed": passed,
        "comes_back_in": days_until(part["due"], today) if passed and reviews else None,
        "missed": find_missed(connection, run["id"]),
        "next_part": next_part,
    }
    return {
        "stage": "result",
        "part": build_part(part),
        "model": model,
        "notes": None,
        "run": None,
        "result": result,
    }


# What the model has to do. Only the worker uses these functions


def find_answer_to_grade(data: Data) -> dict | None:
    """Return a typed answer without a grade and what the model needs to grade it, or None."""
    with data.transaction() as connection:
        answer = connection.execute(
            """
            SELECT questions.id, part_id, fact_id, question, given
            FROM rounds JOIN questions ON round_id = rounds.id
            WHERE rounds.position < size AND questions.position = rounds.position
              AND given IS NOT NULL AND correct IS NULL
            """
        ).fetchone()
        if answer is None:
            return None
        facts = read_facts(connection, answer["part_id"])
        return {
            "question_id": answer["id"],
            "facts": list(facts.values()),
            "fact": facts[answer["fact_id"]],
            "question": answer["question"],
            "answer": answer["given"],
        }


def find_question_to_write(data: Data) -> dict | None:
    """Return the next question that is missing and what the model needs to write it, or None.

    First come the empty places of the open run, then the questions for the next run.
    """
    with data.transaction() as connection:
        part = find_current_part(connection)
        if part is None:
            return None

        run = find_open_run(connection, part["id"])
        empty_places = [] if run is None else find_empty_places(connection, run)
        if empty_places:
            place, kind = empty_places[0]
            round_id = run["id"]
        else:
            # The next run starts with this kind. The other kind is written during the run.
            kind = kind_at(0, SHORT_SIZE, read_settings(connection)["kind"])
            round_id, place = None, None
            enough = min(AHEAD, count_usable_facts(connection, part["id"]))
            if count_ahead(connection, part["id"], kind) >= enough:
                return None

        fact_id = find_next_fact(connection, part["id"], round_id, place)
        if fact_id is None:
            return None
        facts = read_facts(connection, part["id"])
        return {
            "part_id": part["id"],
            "fact_id": fact_id,
            "kind": kind,
            "part": part["name"],
            "facts": list(facts.values()),
            "fact": facts[fact_id],
            "asked": read_asked(connection, fact_id),
        }


def count_usable_facts(connection: Connection, part_id: int) -> int:
    [number] = connection.execute(
        "SELECT count(*) FROM facts WHERE part_id = ? AND failed = 0", (part_id,)
    ).fetchone()
    return number


def count_ahead(connection: Connection, part_id: int, kind: str) -> int:
    """Count the questions of this kind that wait for the next run."""
    [number] = connection.execute(
        """
        SELECT count(*) FROM questions JOIN facts ON facts.id = fact_id
        WHERE part_id = ? AND round_id IS NULL AND kind = ?
        """,
        (part_id, kind),
    ).fetchone()
    return number


def find_next_fact(
    connection: Connection, part_id: int, round_id: int | None, place: int | None
) -> int | None:
    """Return the fact for this place of a run, or for the next question that is written ahead.

    First come the facts that were never asked about, in the order of the notes. Then those that were
    not asked about for the longest time. Chance decides between all that were last in the same run.
    Otherwise all rounds of a small part would be the same.

    A question that waits for the next run counts as asked. But it does not count if the student
    wants no questions of its kind any more, because then it can wait for ever.

    Facts that are in this run already come last, and first of them the one that is furthest away.
    So the same one never comes twice in a row. Without a run, the facts that wait come last.
    """
    # In SQLite, NULL comes first. 1e9 is later than every run.
    row = connection.execute(
        """
        SELECT facts.id FROM facts LEFT JOIN questions ON fact_id = facts.id
            AND (round_id IS NOT NULL OR :kind IN (questions.kind, 'mix'))
        WHERE part_id = :part AND failed = 0
        GROUP BY facts.id
        ORDER BY max(iif(round_id IS :round,
                         ifnull(-abs(questions.position - :place), questions.id), NULL)),
                 max(iif(questions.id IS NULL, NULL, ifnull(round_id, 1e9))),
                 iif(max(questions.id) IS NULL, facts.position, random())
        LIMIT 1
        """,
        {
            "part": part_id,
            "round": round_id,
            "place": place,
            "kind": read_settings(connection)["kind"],
        },
    ).fetchone()
    return None if row is None else row["id"]


def read_facts(connection: Connection, part_id: int) -> dict[int, str]:
    """Return the facts of a part by their ids, in the order of the notes."""
    rows = connection.execute(
        "SELECT id, text FROM facts WHERE part_id = ? ORDER BY position", (part_id,)
    )
    return {row["id"]: row["text"] for row in rows}


def read_asked(connection: Connection, fact_id: int) -> list[str]:
    """Return all questions about a fact, the newest one last."""
    rows = connection.execute(
        "SELECT question FROM questions WHERE fact_id = ? ORDER BY id", (fact_id,)
    )
    return [row["question"] for row in rows]


def save_question(
    data: Data,
    fact_id: int,
    kind: str,
    question: str,
    answer: str,
    options: list[dict] | None = None,
) -> None:
    """Save a question in the first empty place of its kind in the open run, or ahead.

    The place is chosen now and not before the question was written, because the student can have
    started a run meanwhile, and is waiting for this question then.
    """
    with data.transaction() as connection:
        fact = connection.execute("SELECT part_id FROM facts WHERE id = ?", (fact_id,)).fetchone()
        if fact is None:
            return  # its notes were deleted or replaced meanwhile

        round_id, position = None, None
        run = find_open_run(connection, fact["part_id"])
        if run is not None and can_join(connection, run, fact_id):
            for empty_position, its_kind in find_empty_places(connection, run):
                if its_kind == kind:
                    round_id, position = run["id"], empty_position
                    break
        connection.execute(
            """
            INSERT INTO questions (fact_id, round_id, position, kind, question, answer, options)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                fact_id,
                round_id,
                position,
                kind,
                question,
                answer,
                None if options is None else json.dumps(options, ensure_ascii=False),
            ),
        )


def can_join(connection: Connection, run: Row, fact_id: int) -> bool:
    """Say whether the run may ask about this fact.

    It asks about each fact only once, until it has asked about all of them.
    """
    rows = connection.execute("SELECT fact_id FROM questions WHERE round_id = ?", (run["id"],))
    asked = {row["fact_id"] for row in rows}
    rows = connection.execute(
        "SELECT id FROM facts WHERE part_id = ? AND failed = 0", (run["part_id"],)
    )
    return fact_id not in asked or {row["id"] for row in rows} <= asked


def save_grade(data: Data, question_id: int, correct: bool, feedback: str) -> None:
    """Save the model's grade for a typed answer, but only if there is none."""
    with data.transaction() as connection:
        connection.execute(
            """
            UPDATE questions SET correct = ?, feedback = ?
            WHERE id = ? AND given IS NOT NULL AND correct IS NULL
            """,
            (correct, feedback, question_id),
        )


def mark_failed(data: Data, fact_id: int) -> None:
    """Do not use this fact any more, because the model could not write a question about it."""
    with data.transaction() as connection:
        connection.execute("UPDATE facts SET failed = 1 WHERE id = ?", (fact_id,))


def allow_failed_facts(data: Data) -> None:
    """Use all facts of the part that was opened last again, after a click on "Try again"."""
    with data.transaction() as connection:
        connection.execute(
            "UPDATE facts SET failed = 0 WHERE part_id = (SELECT current_part FROM settings)"
        )
