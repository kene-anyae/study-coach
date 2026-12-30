"""Talks to Mastery API, which keeps every result and decides when a topic is mastered."""

from collections.abc import Callable
from typing import Any, TypedDict

import httpx
from pydantic import TypeAdapter, ValidationError

from coach.errors import MasteryError, NotesError
from coach.notes import Notes
from coach.state import Progress

MASTERY_URL = "http://127.0.0.1:8000"

# When its database is busy, Mastery API can need 12.5 seconds before it answers.
TIMEOUT_SECONDS = 15

RUN_AGAIN = "Run the same command to continue."


class ErrorDetails(TypedDict):
    code: str
    message: str


class ErrorReply(TypedDict):
    """The body of every error from Mastery API."""

    error: ErrorDetails


class MasteryApi:
    """The requests the coach needs.

    Every failure raises MasteryError, as long as the names come from parse_notes. It removes the
    characters that cannot be sent as UTF-8, which would raise UnicodeEncodeError here.
    """

    def __init__(self, transport: httpx.BaseTransport | None = None) -> None:
        """`transport` lets a test answer the requests without a server."""
        self._client = httpx.Client(
            base_url=MASTERY_URL,
            timeout=TIMEOUT_SECONDS,
            # Ignore proxy settings, which could send the requests to another computer.
            trust_env=False,
            transport=transport,
        )

    def is_running(self) -> bool:
        """Return False if nothing is there. Raise MasteryError if it is another program."""
        try:
            # Without a topic this changes nothing, and only Mastery API refuses it in this way.
            # stream() gives us the status first. We must not wait for the whole body, because
            # another program may send one that never ends.
            with self._client.stream("GET", "/progress") as response:
                is_mastery_api = (
                    response.status_code == 400
                    and read_error(response)["code"] == "validation_error"
                )
        except httpx.ConnectError:
            return False
        except (httpx.HTTPError, httpx.InvalidURL):
            # InvalidURL is not an HTTPError. httpx raises it if the reply is a redirect to an
            # address that it cannot read, such as "localhost:3000" without "http://".
            is_mastery_api = False

        if not is_mastery_api:
            raise MasteryError(
                f"Another program is using {MASTERY_URL}, the address of Mastery API. "
                "Close that program, then run the same command again."
            )
        return True

    def create_topic(self, topic: str, categories: list[str]) -> None:
        self._post("/topics", {"name": topic, "categories": categories})

    def get_progress(self, topic: str) -> Progress | None:
        """Return the scores of the topic, or None if there is no such topic."""
        response = self._send("GET", "/progress", params={"topic": topic})
        if response.status_code == 404 and read_error(response)["code"] == "topic_not_found":
            return None

        progress = read_json(Progress, response) if response.status_code == 200 else None
        if progress is None:
            raise unexpected_reply(response)
        return progress

    def record_answer(self, topic: str, category: str, correct: bool) -> None:
        """Add one answer. Calling this twice counts two answers."""
        self._post("/answers", {"topic": topic, "category": category, "correct": correct})

    def _post(self, path: str, body: dict[str, Any]) -> None:
        response = self._send("POST", path, json=body)
        if response.status_code != 201:
            raise unexpected_reply(response)

    def _send(self, method: str, path: str, **options: Any) -> httpx.Response:
        """Send one request, and never repeat it.

        After a lost connection we cannot know whether Mastery API already saved the answer,
        so a second try could count it twice.
        """
        try:
            return self._client.request(method, path, **options)
        except httpx.TimeoutException as error:
            raise MasteryError(
                f"Mastery API did not answer within {TIMEOUT_SECONDS} seconds. {RUN_AGAIN}"
            ) from error
        except (httpx.HTTPError, httpx.InvalidURL) as error:  # InvalidURL: see is_running
            raise MasteryError(f"The connection to Mastery API was lost. {RUN_AGAIN}") from error


def read_json(expected_type: Any, response: httpx.Response) -> Any:
    """Return the body, or None if it is not JSON with the fields of `expected_type`."""
    try:
        return TypeAdapter(expected_type).validate_json(response.read(), strict=True)
    except ValidationError:
        return None


def read_error(response: httpx.Response) -> ErrorDetails:
    """Return the code and message of an error. Both are empty if the reply has none."""
    reply = read_json(ErrorReply, response)
    return reply["error"] if reply else {"code": "", "message": ""}


def unexpected_reply(response: httpx.Response) -> MasteryError:
    """Return the error for a reply that the coach cannot use."""
    text = f"Mastery API sent an unexpected reply (status {response.status_code})."
    api_message = read_error(response)["message"]
    if api_message:
        text += f" It says: {api_message}"
    return MasteryError(f"{text}\n{RUN_AGAIN}")


def open_topic(
    api: MasteryApi, notes: Notes, on_create: Callable[[], None] = lambda: None
) -> tuple[Progress, bool]:
    """Find the topic of the notes in Mastery API, or create it.

    Return its progress, and True if it was just created. `on_create` is called just before that.
    """
    progress = api.get_progress(notes.topic)
    is_new = progress is None
    if is_new:
        on_create()
        api.create_topic(notes.topic, list(notes.sections))
        progress = api.get_progress(notes.topic)
        if progress is None:
            raise MasteryError(f'Mastery API lost the new topic "{notes.topic}". {RUN_AGAIN}')

    check_categories_match(notes, progress)
    return progress, is_new


def check_categories_match(notes: Notes, progress: Progress) -> None:
    """Raise NotesError if the notes and the topic have different categories."""
    in_notes = list(notes.sections)
    in_topic = [category["name"] for category in progress["categories"]]
    only_in_notes = names_missing_from(in_topic, in_notes)
    only_in_topic = names_missing_from(in_notes, in_topic)

    if only_in_notes or only_in_topic:
        raise NotesError(
            "The headings in your notes do not match the topic "
            f'"{progress["topic"]}" in Mastery API.\n'
            f"  Only in your notes: {', '.join(only_in_notes) or '(none)'}\n"
            f"  Only in the topic:  {', '.join(only_in_topic) or '(none)'}\n"
            "A topic cannot be changed after it is created. You can either\n"
            "  - change the ## headings back, or\n"
            "  - give the notes a new # heading. That starts a new topic from zero."
        )


def names_missing_from(known_names: list[str], names: list[str]) -> list[str]:
    """Return the `names` that are not in `known_names`, ignoring case and outer spaces."""
    known_keys = {name_key(name) for name in known_names}
    return [name for name in names if name_key(name) not in known_keys]


def name_key(name: str) -> str:
    """Return the form in which Mastery API compares names."""
    return name.strip().casefold()
