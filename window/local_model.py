"""Everything we ask Ollama: check, download, write, grade, free the memory.

Only the worker's thread imports this file, because the packages for it need 1 to 2 seconds.
"""

import threading
from collections.abc import Callable
from contextlib import suppress

import httpx
from pydantic import BaseModel, ValidationError

from coach.errors import ModelError
from coach.model import MAX_TRIES, OLLAMA_URL, CoachModel, Grade, check_ollama
from window.questions import (
    CHECK_RULES,
    CHOICE_RULES,
    GRADE_RULES,
    TYPED_RULES,
    Check,
    ChoiceDraft,
    Draft,
    GradeReply,
    TypedDraft,
    agrees_with_key,
    choose_notes,
    is_repeated,
    name_options,
    read_draft,
    read_grade,
)

MODEL = "qwen3.5:4b"
MAX_TOKENS = 700  # for one reply. A choice does not fit into the 400 of the terminal version
MAX_ASKED = 5  # so many earlier questions about a fact are shown to the model

DOWNLOAD_TIMEOUT = 60  # seconds of silence
FREE_TIMEOUT = 0.4  # seconds to connect, and again for the reply


class Progress(BaseModel):
    """One line of Ollama's reply while it downloads. Other fields do not matter here."""

    error: str | None = None
    digest: str | None = None  # the part of the model that the two numbers belong to
    completed: int = 0
    total: int = 0


class LocalModel:
    """The model on this computer. `transport` lets tests answer the requests without Ollama.

    Every function except free_memory() raises ModelError if Ollama does not work.
    """

    def __init__(self, transport: httpx.BaseTransport | None = None) -> None:
        self._transport = transport
        self._model = CoachModel(MODEL, transport, MAX_TOKENS)

    def check(self) -> None:
        """Raise ModelError, unless Ollama runs and has the model."""
        check_ollama(MODEL, self._transport)

    def download(self, go_on: Callable[[int, int], bool]) -> None:
        """Download the model, or go on with a download that was stopped.

        `go_on` gets how many bytes are there and how many there will be, as often as Ollama says
        it. If it returns False, the download stops. Only check() knows whether it is complete.
        """
        parts = {}
        try:
            with (
                self._connect(DOWNLOAD_TIMEOUT) as client,
                client.stream("POST", "/api/pull", json={"model": MODEL}) as response,
            ):
                for line in response.iter_lines():
                    progress = Progress.model_validate_json(line)
                    if progress.error:
                        raise ModelError(
                            "The download has stopped.", "ollama_error", detail=progress.error
                        )
                    if progress.digest:
                        parts[progress.digest] = progress
                    done = sum(part.completed for part in parts.values())
                    total = sum(part.total for part in parts.values())
                    if not go_on(done, total):
                        return  # this closes the connection, and Ollama keeps what it has
        except httpx.TimeoutException as error:
            raise ModelError("Ollama is silent during the download.", "timeout") from error
        except (httpx.HTTPError, httpx.InvalidURL) as error:
            raise ModelError("The connection was lost during the download.", "lost") from error
        except ValidationError as error:
            raise ModelError("This is not the progress of a download.", "unreadable") from error

    def write(
        self,
        kind: str,
        part: str,
        facts: list[str],
        fact: str,
        asked: list[str],
        between: Callable[[], object],
    ) -> Draft | None:
        """Return a new question about the fact, or None if 3 tries were not enough.

        `asked` has all earlier questions about it, the newest one last. The model sees only the
        last 5 of them, but must not repeat any. Only the last try may do that, because a repeated
        question is better than none.

        `between` is called before every request except the first one, so a grade waits only for
        the one that is running.
        """
        rules, form = (
            (CHOICE_RULES, ChoiceDraft) if kind == "choice" else (TYPED_RULES, TypedDraft)
        )
        notes = choose_notes(facts, fact)
        shown = asked[-MAX_ASKED:]
        for number in range(MAX_TRIES):
            if number > 0:
                between()
            data = {"category": part, "notes": notes, "fact": fact, "already_asked": shown}
            reply = self._ask_once(rules, data, form)
            if reply is None:
                continue
            try:
                draft = read_draft(reply)
            except ValueError:
                pass  # one of our own rules is broken
            else:
                is_allowed = number == MAX_TRIES - 1 or not is_repeated(draft.question, asked)
                if is_allowed and (kind == "typed" or self._passes_check(draft, notes, between)):
                    return draft
            # Otherwise the model writes the same question again.
            shown = [*shown, reply.question]
        return None

    def grade(self, facts: list[str], fact: str, question: str, answer: str) -> Grade | None:
        """Return the grade of a typed answer, or None if 3 tries were not enough."""
        data = {
            "notes": choose_notes(facts, fact),
            "fact": fact,
            "question": question,
            "student_answer": answer,
        }
        return self._model.ask(GRADE_RULES, data, GradeReply.model_json_schema(), read_grade)

    def free_memory(self) -> None:
        """Let Ollama free about 4 GB now, and not in 5 minutes. Errors do not matter here."""
        # In a thread, because httpx counts the seconds anew for each part of a slow reply. Nobody
        # needs the reply, so the program does not have to wait for its end.
        thread = threading.Thread(target=self._send_free_memory, daemon=True)
        thread.start()
        thread.join(2 * FREE_TIMEOUT)

    def _send_free_memory(self) -> None:
        with (
            suppress(httpx.HTTPError, httpx.InvalidURL),
            self._connect(FREE_TIMEOUT) as client,
        ):
            client.post("/api/generate", json={"model": MODEL, "keep_alive": 0})

    def _passes_check(self, draft: Draft, notes: str, between: Callable[[], object]) -> bool:
        """Let the model judge each option without knowing which one should be right."""
        between()
        options = name_options(draft.options)
        data = {"notes": notes, "question": draft.question, "options": options}
        check = self._ask_once(CHECK_RULES, data, Check)
        return check is not None and agrees_with_key(check, draft.options)

    def _ask_once(self, rules: str, data: dict, form: type[BaseModel]) -> BaseModel | None:
        """Return the reply if it has this form, otherwise None. write() counts the tries."""
        schema = form.model_json_schema()
        return self._model.ask(rules, data, schema, form.model_validate_json, tries=1)

    def _connect(self, timeout: float) -> httpx.Client:
        # trust_env=False: no proxy. Redirects are not followed, which is the default here.
        return httpx.Client(
            base_url=OLLAMA_URL, transport=self._transport, timeout=timeout, trust_env=False
        )
