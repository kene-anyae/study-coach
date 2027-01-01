# The requests between the page and the program

This is the contract between `window/server.py` and the page. `window/page/requests.js` sends every request. The reasons are in [design.md](design.md).

## For all requests

- The address is `http://127.0.0.1:<port>/<secret>/` plus the path. The page uses only relative paths, such as `api/home`.
- The checks of `Host`, `Origin`, secret and size come first, see [design.md](design.md#security-and-privacy).
- A `POST` sends one JSON object with exactly the fields named here. `POST api/notes/read` is the only exception.
- A reply is one JSON object in UTF-8 with status 200, or an [error](#errors).
- Every field named here is always in the reply. `null` means "not yet" or "not for this kind".
- Numbers for topics, parts and questions are ids from the database. They are never used twice.
- Days are whole numbers: 0 is today or earlier, 1 is tomorrow.

| Request | Does | Replies with |
|---|---|---|
| [`GET api/home`](#get-apihome) | Everything for Topics, Progress and Settings | Home |
| [`POST api/settings`](#post-apisettings) | Saves the settings | Home |
| [`POST api/notes/read`](#post-apinotesread) | Turns the bytes of a file into text | Text |
| [`POST api/notes/check`](#post-apinotescheck) | Says what is in the notes, saves nothing | Found |
| [`POST api/notes/save`](#post-apinotessave) | Adds or replaces a topic | Home |
| [`POST api/topics/delete`](#post-apitopicsdelete) | Deletes a topic | Home |
| [`GET api/study`](#get-apistudy) | The part that was opened last | Study |
| [`POST api/open`](#post-apiopen) | Opens a part | Study |
| [`POST api/start`](#post-apistart) | Starts a practice, a round or a review | Study |
| [`POST api/answer`](#post-apianswer) | Answers the question | Study |
| [`POST api/undo`](#post-apiundo) | "That was a misclick" | Study |
| [`POST api/grade`](#post-apigrade) | Changes the grade of a typed answer | Study |
| [`POST api/next`](#post-apinext) | Next question, or the result | Study |
| [`GET api/model`](#get-apimodel) | The state of Ollama and the download | Model |
| [`POST api/model/check`](#post-apimodelcheck) | "Check again" and "Try again" | Model |
| [`POST api/model/download`](#post-apimodeldownload) | Starts the download, or goes on with it | Model |
| [`POST api/model/stop`](#post-apimodelstop) | Stops the download | Model |

**Files.** `GET` on the address itself sends `index.html`. The other names are `style.css`, `app.js`, `screens.js`, `home.js`, `study.js`, `run.js`, `model.js`, `notes.js`, `settings.js`, `basics.js`, `requests.js`, `theme.js`, `coach.ico`, `sample.md` (the file `notes/sample.md`), `fonts/atkinson-400.woff2`, `fonts/atkinson-700.woff2` and `fonts/gabarito.woff2`. Every other path is `not_found`.

## A request that comes twice

A double click, or a page that sends again, must not change anything a second time. The server makes sure of it. The page also switches its buttons off while a request runs.

| The same request again | Reply |
|---|---|
| `start`, while the part has an open run | 200 with the open run, also if another type was asked for |
| `answer` to a question that has an answer | 200. The first answer stays, also if the second one is different |
| `undo` of a question on the screen without an answer | 200, nothing to do |
| `grade` with the value that is there | 200, nothing to do |
| `next` for a question that was left already | 200 with what is on the screen now |
| `topics/delete` for a topic that is gone | 200 |
| `model/download` while it is downloading, `model/stop` while it is not | 200, nothing to do |
| `notes/save` without `replace` for the topic it has just added | 409 `topic_exists`. Nothing changes |

## Home

### GET api/home

Works without the model. Also repairs days that are too far away, see [design.md](design.md#the-calendar).

```json
{
  "settings": {"kind": "mix", "size": 10, "practice": true, "reviews": true, "theme": "late-night"},
  "model": {"state": "ready", "title": null, "text": null, "done": null, "total": null},
  "current_part": 2,
  "topics": [
    {
      "id": 1,
      "name": "Photosynthesis",
      "source": "photosynthesis.md",
      "next_part": 2,
      "parts": [
        {"id": 1, "name": "Light reactions", "facts": 11, "last_right": 10, "last_total": 10,
         "mastered": true, "comes_back_in": 3, "open_run": null},
        {"id": 2, "name": "Calvin cycle", "facts": 11, "last_right": 7, "last_total": 10,
         "mastered": false, "comes_back_in": null,
         "open_run": {"type": "round", "position": 3, "size": 10, "right": 2}},
        {"id": 3, "name": "Why it matters", "facts": 11, "last_right": null, "last_total": null,
         "mastered": false, "comes_back_in": null, "open_run": null}
      ]
    }
  ]
}
```

| Field | Meaning |
|---|---|
| `current_part` | The part that was opened last, or null. The Question screen goes on there |
| `topics` | In the order in which they were added. An empty list means the first start |
| `next_part` | The part for the main button of the topic, or null if all parts are mastered and none comes back today |
| `comes_back_in` | Days. null if the part is not mastered, or if reviews are off |
| `open_run` | `position` starts at 0, so the page shows "Question 4 of 10". `right` is how many of its questions are right so far |

The page makes these itself: the line of a part (the first that fits: "Question 4 of 10" or "Practice 2 of 4", "Comes back today", "Mastered, back in 3 days", "Mastered", "7 of 10 last time", "Not started"), the weakest parts (not mastered, with a result, the lowest share first), and what comes back when (the nearest day first).

### POST api/settings

Always all five fields. They are saved together.

```json
{"kind": "typed", "size": 15, "practice": false, "reviews": true, "theme": "deep-sea"}
```

`kind`: `mix`, `choice` or `typed`. `size`: 5, 10 or 15. `theme`: one of the six names in [design.md](design.md#colors). Anything else is `invalid`, and nothing is saved.

## Notes and topics

### POST api/notes/read

The body is the file itself, not JSON. The page sends it as it is, so the program can also read UTF-16.

```json
{"text": "# Photosynthesis\n\n## Light reactions\n- The light reactions happen in the thylakoid membranes."}
```

Errors: `notes_invalid` if it is not UTF-8 or UTF-16 text, or has more than 1,000,000 bytes. Also if there is nothing in it but spaces and empty lines: `This file is empty.`

### POST api/notes/check

```json
{"text": "# Photosynthesis\n\n## Light reactions\n- ...", "source": "photosynthesis.md"}
```

`source` is the name of the file, or null for pasted text. If there is no `#` line, the topic is the file's name without its ending, or `My notes`.

```json
{
  "topic": "Photosynthesis",
  "has_title": true,
  "has_intro": false,
  "parts": [{"name": "Light reactions", "facts": 11}, {"name": "Plants", "facts": 4}],
  "replaces": {
    "topic_id": 1,
    "name": "Photosynthesis",
    "removed": ["Calvin cycle", "Why it matters"],
    "restarts": ["Light reactions"]
  }
}
```

| Field | Meaning |
|---|---|
| `has_title` | There is a line with `#`. Without one, the page says why the topic has this name |
| `has_intro` | There is text before the first `##`. It is not used for questions |
| `replaces` | null if the topic is new |
| `removed` | Parts that are gone from the new notes. Saving deletes them with their progress |
| `restarts` | Parts with an open run whose text has changed. Saving starts them again |

Errors: `notes_invalid`. Its message is the one of `coach/notes.py`, such as `Line 2: there is no text under "Cells". Write some notes there, or remove the heading.`, or one of these:

- `There is no part yet. Each part starts with a line like this: ## Cells`
- `Line 2: a space is missing after ##. Write it like this: ## Cells`, with the student's own line. Also if other parts are written well, because this one would be lost without a word.
- `The notes are too large. Use at most 1,000,000 bytes.`
- `"Pictures" has nothing that can be asked about. Write some facts there as sentences, or remove the heading.`

An empty field sends no request.

### POST api/notes/save

```json
{"text": "# Photosynthesis\n\n## Light reactions\n- ...", "source": "photosynthesis.md", "replace": false}
```

Saves the topic with its parts and facts, or replaces the one with the same name if `replace` is true. The reply is [Home](#get-apihome). If `replace` is true and there is no such topic, it is simply added.

Errors: `notes_invalid`, and `topic_exists` if the topic exists and `replace` is false. The page then asks, as if `check` had said so.

### POST api/topics/delete

```json
{"topic_id": 1}
```

Deletes the topic with everything that belongs to it. The reply is [Home](#get-apihome). If the part that was opened last was in it, `current_part` becomes null.

## A run

Every reply here is the same object, Study. It always has the same five fields. `stage` says which one of `notes`, `run` and `result` is filled. The other two are null.

### GET api/study

The part that was opened last. The page sends this every half second while `waiting` is not null and the Question screen is shown. Also when that screen is opened, when the window gets the focus, and after a new setting.

**`none`**: no part was opened yet, or the last one is mastered and has no open run. `part` is null too. The page then suggests where to go on, from the home screen.

```json
{
  "stage": "none",
  "part": null,
  "model": {"state": "ready", "title": null, "text": null, "done": null, "total": null},
  "notes": null, "run": null, "result": null
}
```

**`notes`**: the part is not mastered and has no open run.

```json
{
  "stage": "notes",
  "part": {"id": 2, "name": "Calvin cycle", "topic_id": 1, "topic": "Photosynthesis"},
  "model": {"state": "ready", "title": null, "text": null, "done": null, "total": null},
  "notes": {
    "blocks": [
      {"kind": "item", "text": "The Calvin cycle happens in the stroma, the fluid around the thylakoids."},
      {"kind": "table", "text": "| Sugar | Carbon atoms |\n|---|---|\n| RuBP | 5 |"}
    ],
    "missed": [
      {"question": "What does the enzyme rubisco do?",
       "given": "It splits water.",
       "why": "Rubisco does not split water. It joins carbon dioxide to RuBP.",
       "answer": "It joins carbon dioxide to RuBP.",
       "sentence": "The enzyme rubisco joins carbon dioxide to a sugar called RuBP.",
       "same_text": false}
    ],
    "practice": false,
    "size": 10,
    "needed": 9
  },
  "run": null, "result": null
}
```

| Field | Meaning |
|---|---|
| `blocks` | `kind` is `item`, `text`, `heading`, `table` or `code` |
| `missed` | The wrong answers of the last round or review, if the part is not mastered. Otherwise empty |
| `practice` | Offer a practice: it is on in the settings, and `missed` is empty |
| `size`, `needed` | What the next round will have |

| Field of `missed` | Meaning |
|---|---|
| `given` | What the student has answered: the text of the picked option, or the student's own text. null after "I don't know" |
| `why` | Why that was not right: the reason of the picked option, or what the model wrote about a typed answer. null after "I don't know", and when the student has changed the grade |
| `answer`, `sentence`, `same_text` | As in a question |

**`question`**: the part has an open run.

```json
{
  "stage": "question",
  "part": {"id": 2, "name": "Calvin cycle", "topic_id": 1, "topic": "Photosynthesis"},
  "model": {"state": "ready", "title": null, "text": null, "done": null, "total": null},
  "notes": null,
  "run": {
    "type": "round",
    "size": 5,
    "position": 1,
    "marks": ["right", "wrong", null, null, null],
    "waiting": null,
    "stuck": false,
    "question": {
      "id": 31,
      "kind": "choice",
      "text": "How many carbon atoms does the molecule RuBP contain?",
      "options": ["three", "six", "five", "seven"],
      "state": "graded",
      "dont_know": false,
      "picked": 1,
      "written": null,
      "correct": false,
      "right_option": 2,
      "answer": "five",
      "sentence": "RuBP has five carbon atoms.",
      "same_text": false,
      "reason": "This is the number of carbon dioxide molecules for one glucose.",
      "feedback": null
    }
  },
  "result": null
}
```

| Field | Meaning |
|---|---|
| `type` | `practice`, `round` or `review` |
| `position` | The question on the screen, from 0 |
| `marks` | One for each place: `right`, `wrong`, or null without a grade |
| `waiting` | `question`: it is still being written, and `question` is null. `grade`: the model is reading the answer. null: the student can do something |
| `stuck` | The worker found no question and has stopped. The page shows "Try again", which sends `model/check` |

| Field of `question` | `open` | `grading` | `graded` |
|---|---|---|---|
| `options` | The 4 texts for a choice. null for a typed question | null | as in `open` |
| `dont_know` | false | false | true after "I don't know" |
| `picked` | null | null | 0 to 3 for a choice, null after "I don't know" |
| `written` | null | The student's text | The student's text for a typed question, null after "I don't know" |
| `correct` | null | null | true or false |
| `right_option` | null | null | 0 to 3 for a choice |
| `answer`, `sentence` | null | null | The right answer, and the fact from the notes |
| `same_text` | null | null | true if these two are the same text, see [design.md](design.md#the-same-text-twice). The page then shows it once |
| `reason` | null | null | For a choice: why the picked option is wrong. null if it is right, or after "I don't know" |
| `feedback` | null | null | For a typed answer: what the model wrote. null after "I don't know", and when the student has changed the grade |

So the page never knows the right answer before the student has answered. A choice is never `grading`.

**`result`**: only as the reply to `next`. It is not saved that the student is looking at it. A later `GET api/study` gives `notes`, or `none` if the part is mastered now. So the page ignores these replies until the student has left the result.

```json
{
  "stage": "result",
  "part": {"id": 2, "name": "Calvin cycle", "topic_id": 1, "topic": "Photosynthesis"},
  "model": {"state": "ready", "title": null, "text": null, "done": null, "total": null},
  "notes": null, "run": null,
  "result": {
    "type": "round",
    "right": 9,
    "size": 10,
    "needed": 9,
    "passed": true,
    "comes_back_in": 3,
    "missed": [
      {"question": "What is the product of the Calvin cycle?",
       "given": "glucose", "why": "Glucose is made later, from two of these sugars.",
       "answer": "G3P", "sentence": "The cycle's product is a small sugar called G3P.",
       "same_text": false}
    ],
    "next_part": {"id": 3, "name": "Why it matters"}
  }
}
```

`needed` is 3 for a review. `missed` is the same list as in `notes`. The result shows only the questions with their right answers, and "What went wrong" all of it. `comes_back_in` is null if `passed` is false or reviews are off. `next_part` is the next part of the same topic by the rule in [design.md](design.md#the-rules-of-a-run), or null.

### POST api/open

```json
{"part_id": 2}
```

Makes this the part that was opened last, and wakes the worker. The reply is Study, by the same rules as in `GET api/study`. Works without the model.

The page asks for Home first, because the day can have changed. For a part with a review today and without an open run, it sends `start` instead, so a review begins at once. For a mastered part that does not come back today, the page sends nothing and shows "Light reactions is mastered and comes back in 3 days."

Errors: `not_found`.

### POST api/start

```json
{"part_id": 2, "type": "round"}
```

Starts the run, makes this the part that was opened last, and moves the questions that were written ahead into it. The reply is Study with `question`. `waiting` is `question` if none was ready. Which facts it asks about, and in which order, is in [design.md](design.md#which-fact-is-next). Two rounds about the same part have the same order only by chance.

Errors: `not_found`, and `not_now` if the part is mastered and `type` is not `review`, or if `type` is `review` and the part does not come back today.

### POST api/answer

One of these three:

```json
{"question_id": 31, "option": 2}
```

```json
{"question_id": 32, "text": "It joins carbon dioxide to RuBP"}
```

```json
{"question_id": 32, "dont_know": true}
```

The answer is saved before the reply. A choice and "I don't know" are graded at once. So is a typed answer of 3 words or more that is exactly the right answer or the sentence from the notes: it is right, and `feedback` is null. A capital letter at the start, a full stop and the signs for bold text may differ. Every other typed answer gets `grading`, and the page asks with `GET api/study` until it is `graded`. It is right if it says what the question asks for, in any words. It does not need the other details of the notes, see [design.md](design.md#grading).

Control characters are removed from the text, and spaces at both ends. Then it must have 1 to 2,000 characters, as in the terminal version.

Errors: `not_found`, `empty_answer`, `answer_too_long`, `not_now` if the question has no answer and is not on the screen, and `invalid` if `option` does not fit the kind of question.

### POST api/undo

```json
{"question_id": 31}
```

Takes back the answer to a choice, also an "I don't know". The question is `open` again, with the options in the same order.

Errors: `not_found`, and `not_now` if the question is not on the screen or is typed.

### POST api/grade

```json
{"question_id": 32, "correct": true}
```

The student's own decision about a typed answer. It can be changed as often as the student likes, until `next`.

Errors: `not_found`, and `not_now` if the question is not on the screen, is a choice, has no grade yet, or was answered with "I don't know".

### POST api/next

```json
{"question_id": 32}
```

The id is the question that the student wants to leave.

| The question was | Reply |
|---|---|
| Not the last one | The next question |
| The last of a practice | The first question of the round, which has started by itself |
| The last of a round or review | The result |
| Left already | What is on the screen now. If its run is finished and no other is open: the result of that run |

Errors: `not_found`, and `not_now` if the question is on the screen without a grade.

## The model

### GET api/model

The page sends this every second while the state is not `ready` and it is not sending `GET api/study` already. When it becomes `ready`, the page asks for the home screen again.

```json
{"state": "downloading", "title": "Downloading the model", "text": "You can add notes in the meantime. If you stop or close the window, it goes on from here next time.", "done": 1200000000, "total": 3324162340}
```

`state` is one of `checking`, `ready`, `not_installed`, `not_running`, `not_ollama`, `missing`, `downloading` and `trouble`. The titles and texts are in [design.md](design.md#what-the-student-sees). The page shows them as they are, and chooses the buttons by `state`. `done` and `total` are bytes. They are there while it is downloading. In the state `missing` they keep the last numbers after a download that was stopped or broke off since the program started. Otherwise they are null. `total` is also null until Ollama has said it.

In the state `missing`, the button says "Go on with the download" if `done` is not null, and "Download 3.3 GB" if it is. `done` can be 0, if the download ended before its first byte.

### POST api/model/check

Body `{}`. Ends the worker's waiting time, so it looks for Ollama now. Also lets it try the facts of the open part again that gave no question. The reply comes at once with the state as it is now, and the page goes on asking.

### POST api/model/download

Body `{}`. Starts the download if the state is `missing`. Otherwise nothing happens.

### POST api/model/stop

Body `{}`. Stops the download. What is already there is kept. The state is `missing` again after at most a second or two.

## Errors

The form is the same as in Mastery API:

```json
{"error": {"code": "empty_answer", "message": "Write something first, or choose \"I don't know\"."}}
```

The page shows `message` as it is: in the dialog that has sent the request, or as a short message at the bottom if that dialog is closed or there was none. What the student has typed stays.

| Status | `code` | When | `message` |
|---|---|---|---|
| 400 | `invalid` | No JSON, a missing, extra or wrong field. Only a mistake in our page can cause it | This did not work, and it is not your fault. Close Study Coach and open it again. |
| 400 | `notes_invalid` | The notes cannot be used | What is wrong with them, see above |
| 400 | `empty_answer` | Nothing but spaces | Write something first, or choose "I don't know". |
| 400 | `answer_too_long` | More than 2,000 characters | That is too long. Use at most 2,000 characters. |
| 403 | `forbidden` | `Host` or `Origin` is not ours | This is not for you. |
| 404 | `not_found` | Wrong secret, unknown path or method, or a topic, part or question that is gone | This is not there any more. |
| 409 | `topic_exists` | See `notes/save` | You already have notes for this topic. |
| 409 | `not_now` | The request does not fit what is on the screen | This question has moved on. |
| 413 | `too_large` | More than 4,000,000 bytes | The notes are too large. Use at most 1,000,000 bytes. |
| 500 | `not_saved` | SQLite reports an error | This could not be saved. Your disk may be full. Make some room and try again. |
| 500 | `internal` | Any other error. Its type and place go into `errors.log` | Something went wrong. What you have answered is saved. Try again. |

- After `not_now`, and after `not_found` for a part or a question, the page does not show the message. It asks for `api/study` or `api/home` and shows that.
- If there is no reply at all, the page shows "Study Coach does not answer. Close the window and open it again. Your answers are saved."
- After `forbidden`, the server closes the connection without reading the rest. After `too_large` it reads the rest in small pieces and throws it away, because Edge shows a reply only when everything was sent.
