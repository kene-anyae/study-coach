"""How far a category is from passing. It only decides the order of practice:
whether the topic is mastered is always Mastery API's decision."""

from coach.state import CategoryProgress


def answers_needed(category: CategoryProgress) -> int:
    """Return how many correct answers in a row the category still needs to pass."""
    correct = category["correct"]
    answered = category["answered"]

    # Mastery API wants at least 10 answers in every category.
    missing_for_10_answers = 10 - answered

    # It also wants 90%. With k more correct answers that is
    # (correct + k) * 100 >= (answered + k) * 90, which gives k >= 9 * answered - 10 * correct.
    missing_for_90_percent = 9 * answered - 10 * correct

    return max(missing_for_10_answers, missing_for_90_percent, 0)
