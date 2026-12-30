"""Every error the coach expects. main() prints the message and ends with the exit code."""


class CoachError(Exception):
    """A problem the student can fix. Only the subclasses below are raised."""

    exit_code: int


class NotesError(CoachError):
    """The notes file cannot be used."""

    exit_code = 3


class ExerciseError(CoachError):
    """An exercise the coach needs is not started."""

    exit_code = 4


class ModelError(CoachError):
    """Ollama or the model does not work."""

    exit_code = 5


class MasteryError(CoachError):
    """Mastery API does not work."""

    exit_code = 6


class SessionError(CoachError):
    """The session file cannot be used."""

    exit_code = 7
