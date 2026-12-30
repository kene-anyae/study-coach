"""Everything the student sees and types during a session."""

from collections.abc import Callable

from coach.notes import clean_text
from coach.state import CategoryProgress, CoachState, Progress

MAX_ANSWER_LENGTH = 2000
MAX_NAME_WIDTH = 40  # in the table only

QUIT = "/quit"


class Screen:
    """Shows text and asks for input. `read` and `write` let a test take the student's place."""

    def __init__(
        self, read: Callable[[str], str] = input, write: Callable[[str], None] = print
    ) -> None:
        self._read = read
        self._write = write

    def ask_answer(self, category: str, question: str) -> str | None:
        """Show the question and return the answer, or None if the student wants to stop."""
        self._write(f"\n[{category}] {question}")
        while True:
            answer = self._ask("Your answer (/quit to stop): ")
            if answer is None:
                return None
            if not answer:
                self._write("Please type an answer. If you do not know, type: I don't know")
            elif len(answer) > MAX_ANSWER_LENGTH:
                self._write(f"That is too long. Use at most {MAX_ANSWER_LENGTH:,} characters.")
            else:
                return answer

    def ask_grade(self, correct: bool, explanation: str) -> str | None:
        """Show the grade and return "keep" or "flip", or None if the student wants to stop."""
        self._write(f"\nThe coach says: {'CORRECT' if correct else 'NOT CORRECT'}")
        self._write(explanation)
        while True:
            reply = self._ask("s = save, f = flip the grade and save, /quit = stop: ")
            if reply is None:
                return None
            if reply.lower() in ("s", "save"):
                return "keep"
            if reply.lower() in ("f", "flip"):
                return "flip"
            # Enter alone comes here too. Otherwise a student who presses it while waiting would
            # save a grade without seeing it.
            self._write("Type s, f or /quit.")

    def _ask(self, prompt: str) -> str | None:
        """Return what the student typed, without outer spaces, or None to stop."""
        try:
            # First of all, because it removes characters that could never be saved or sent.
            text = clean_text(self._read(prompt)).strip()
        except KeyboardInterrupt:  # Ctrl+C
            self._write("")  # the next text must not start behind the prompt
            return None
        except EOFError:  # Ctrl+Z and Enter
            return None
        return None if text.lower() == QUIT else text

    def show_continuing(self) -> None:
        self._write("\nContinuing where you stopped.")

    def show_answered(self, category: str, question: str, answer: str) -> None:
        """Show a question again that the student has already answered."""
        self._write(f"\n[{category}] {question}")
        self._write(f"Your answer: {answer}")

    def show_step(self, node: str, state: CoachState) -> None:
        """Say what happens next, if the step that just finished is followed by a long wait."""
        if node == "pick_category":
            self.show_writing(state["category"])
        elif node == "ask_student":
            self.show_grading()

    def show_writing(self, category: str) -> None:
        self._write(f"\nWriting a question about {category}...")

    def show_grading(self) -> None:
        self._write("Grading...")

    def show_saved(self, correct: bool, category: CategoryProgress) -> None:
        """Confirm a saved answer, with the newest count of its category."""
        self._write(
            f"Saved as {'correct' if correct else 'not correct'}. "
            f"{category['name']}: {category['correct']} of {category['answered']} correct."
        )

    def show_mastered(self, progress: Progress) -> None:
        self.show_progress(progress)
        self._write(f"\nYou have mastered {progress['topic']}!")

    def show_progress(self, progress: Progress) -> None:
        """Show a table with one line for each category."""
        rows = [("Category", "Correct", "Answered", "Score")]
        for category in progress["categories"]:
            score = category["score"]
            rows.append(
                (
                    shorten(category["name"]),
                    category["correct"],
                    category["answered"],
                    "-" if score is None else f"{score:.1f}%",
                )
            )

        width = max(len(name) for name, *_ in rows)
        self._write("")
        for name, correct, answered, score in rows:
            self._write(f"  {name:<{width}}{correct:>10}{answered:>10}{score:>7}")


def shorten(name: str) -> str:
    """Cut a long name, so that every line of the table fits into the window."""
    if len(name) <= MAX_NAME_WIDTH:
        return name
    return name[: MAX_NAME_WIDTH - 3] + "..."
