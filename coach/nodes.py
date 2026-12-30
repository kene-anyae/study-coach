"""The five finished steps of the graph. The student writes the other three in the exercises."""

from coach.errors import MasteryError
from coach.mastery import RUN_AGAIN, MasteryApi, name_key
from coach.model import CoachModel
from coach.notes import Notes, split_into_parts
from coach.state import CategoryProgress, CoachState, Progress

# A small model repeats itself if it does not see what it asked before.
REMEMBERED_QUESTIONS = 5


class Nodes:
    """Each method without "_" is one step: it reads the state and returns what changed.

    The notes, the model and the API are kept here and not in the state, because the state is
    saved to disk and can only hold plain values.
    """

    def __init__(self, notes: Notes, model: CoachModel, api: MasteryApi) -> None:
        self._notes = notes
        self._model = model
        self._api = api

    def check_progress(self, state: CoachState) -> dict:
        """Get the newest results. Mastery API decides whether the topic is mastered."""
        return {"progress": self._get_progress(state)}

    def write_question(self, state: CoachState) -> dict:
        """Ask the model for a question about one part of the category's notes."""
        category = state["category"]
        parts = split_into_parts(self._notes.text_for(category))
        # Each answer moves on to the next part, and after the last one back to the first.
        answered = find_category(state["progress"], category)["answered"]
        excerpt = parts[answered % len(parts)]

        asked = state.get("asked", {})  # before the first question there is no such field
        already_asked = asked.get(category, [])
        question = self._model.write_question(category, excerpt, already_asked)

        newest = [*already_asked, question][-REMEMBERED_QUESTIONS:]
        return {"excerpt": excerpt, "question": question, "asked": {**asked, category: newest}}

    def grade_answer(self, state: CoachState) -> dict:
        """Ask the model for a grade. The student sees it before anything is saved."""
        grade = self._model.grade_answer(state["excerpt"], state["question"], state["answer"])
        return {"correct": grade.correct, "explanation": grade.explanation}

    def count_answers(self, state: CoachState) -> dict:
        """Note how many answers the category has, so save_answer can see if it already ran."""
        return {"answered_before": self._count(state)}

    def save_answer(self, state: CoachState) -> dict:
        """Send the answer to Mastery API, but never twice.

        If the program stopped after the answer was sent, LangGraph runs this step again at the
        next start. The category then has more answers than count_answers noted.
        """
        if self._count(state) <= state["answered_before"]:
            self._api.record_answer(state["topic"], state["category"], state["correct"])
        return {}

    def _count(self, state: CoachState) -> int:
        """Ask Mastery API how many answers the category has now."""
        return find_category(self._get_progress(state), state["category"])["answered"]

    def _get_progress(self, state: CoachState) -> Progress:
        progress = self._api.get_progress(state["topic"])
        if progress is None:
            raise MasteryError(
                f'The topic "{state["topic"]}" is no longer in Mastery API. {RUN_AGAIN}'
            )
        return progress


def find_category(progress: Progress, name: str) -> CategoryProgress:
    """Return the results of one category."""
    for category in progress["categories"]:
        if name_key(category["name"]) == name_key(name):
            return category
    raise KeyError(name)
