"""Helpers that several test files share."""

import pytest

from exercises.status import is_untouched


def needs_exercises(*numbers: int) -> pytest.MarkDecorator:
    """Skip the tests while one of these exercises is not started."""
    not_started = [number for number in numbers if is_untouched(number)]
    reason = " ".join(
        f"Exercise {number} is not started, see exercises\\ex{number}_lesson.md."
        for number in not_started
    )
    return pytest.mark.skipif(len(not_started) > 0, reason=reason)


class FakeApi:
    """Mastery API with one topic, in memory. It follows the same rules as the real one."""

    def __init__(self, topic=None, categories=()):
        self.topic = topic  # None: not created yet
        self.categories = list(categories)
        self.answers = []  # (category, correct), oldest first

    def is_running(self):
        return True

    def create_topic(self, topic, categories):
        assert self.topic is None
        self.topic = topic
        self.categories = list(categories)

    def get_progress(self, topic):
        if self.topic is None or topic.casefold() != self.topic.casefold():
            return None
        categories = [{"name": name, **self.score_of([name])} for name in self.categories]
        overall = self.score_of(self.categories)
        return {
            "topic": self.topic,
            "mastered": all(
                item["answered"] >= 10 and item["correct"] * 100 >= item["answered"] * 90
                for item in categories
            ),
            "overall": overall,
            "categories": categories,
        }

    def record_answer(self, topic, category, correct):
        assert topic.casefold() == self.topic.casefold()
        assert category in self.categories
        self.answers.append((category, correct))

    def score_of(self, categories):
        grades = [correct for category, correct in self.answers if category in categories]
        correct, answered = sum(grades), len(grades)
        # Mastery API rounds down to one decimal.
        score = correct * 1000 // answered / 10 if answered else None
        return {"correct": correct, "answered": answered, "score": score}


class FakeModel:
    """Writes numbered questions. The answer "right" is correct, and every other one is not.

    The number comes from the earlier questions it is shown, so it also goes on after a restart.
    Like the real model, it sees only the last 5. After "Question 6", the number stays the same.
    """

    def __init__(self):
        self.questions = []  # what write_question was given
        self.answers = []  # what grade_answer was given

    def write_question(self, category, notes, already_asked):
        self.questions.append((category, notes, already_asked))
        return f"Question {len(already_asked) + 1} about {category}?"

    def grade_answer(self, notes, question, answer):
        # Imported here, because it is slow, and most of the tests do not need it.
        from coach.model import Grade

        self.answers.append((notes, question, answer))
        is_right = answer == "right"
        explanation = "Your notes say the same." if is_right else "Your notes say something else."
        return Grade(explanation=explanation, correct=is_right)


class FakeStudent:
    """Types one line at each prompt. Use it as Screen(student.read, student.write)."""

    def __init__(self, *lines):
        self.lines = list(lines)  # an exception instead of a text is raised, such as Ctrl+C
        self.typed = []
        self.screen = []  # every line on the screen, also what the student typed

    def read(self, prompt):
        if not self.lines:
            pytest.fail(f"The student has nothing left to type at: {prompt}")
        line = self.lines.pop(0)
        if isinstance(line, BaseException):
            raise line
        self.typed.append(line)
        self.screen.append(prompt + line)
        return line

    def write(self, text):
        self.screen += text.split("\n")


class CarefulStudent(FakeStudent):
    """Answers question 1, flips its grade, and quits at question 2, wherever the session starts.

    So exactly one answer must be saved, however often the coach was stopped on the way.
    """

    def read(self, prompt):
        if "Your answer" not in prompt:
            line = "f"
        elif any("Question 2" in text for text in self.screen):
            line = "/quit"
        else:
            line = "right"
        self.lines.append(line)
        return super().read(prompt)
