# Brief: the window (#16)

**Goal.** A student opens Study Coach with a double click, adds their own notes, and is asked about them until they know them. No terminal, no account, no cost, and the notes stay on the computer.

**How we know it works.** Someone who has never seen a terminal can start it, add the sample notes, finish a round and see the result, and find everything again the next day.

The look, the screens and the texts are in the clickable mockup. The rules are here. If the two disagree, this page is right.

## In scope

1. **Start.** A double click opens a window of its own. Closing the window ends everything that the app has started. A second double click brings up the window that is already open.
2. **The local model.** If Ollama is missing or not running, the window says so, says what to do, and finds it again without a restart. If only the model is missing, the window downloads it after asking, with the size and the progress. Everything that needs no model (topics, progress, settings, adding notes) works without it.
3. **Notes.** Pick a file (`.md`, `.txt`) or paste the text. `#` is the topic, `##` are its parts, by the same rules as the terminal version. Before saving, the window shows which parts and how many facts it has found. The app keeps its own copy of the text, so the file can be moved or deleted.
   - Notes for a topic that exists: the app asks whether to replace its notes. Parts with the same name keep their progress. A part that is gone is removed together with its progress, and the question says so.
   - A topic can be deleted, after a question.
4. **A round.** First the part of the notes that the round is about, then, if wanted, a practice of 4 questions that do not count, then the round. 5, 10 or 15 questions, 10 at first. At least 90 % right means mastered. Otherwise the app shows what went wrong, and the next round starts from zero and asks in other words.
5. **Two kinds of question.** Multiple choice with four options, or an answer in the student's own words. The setting is "Mix" (the first half choices, then typed), "Multiple choice" or "Type your answer".
   - After a choice: which one is right, the sentence from the notes that says so, and a reason for the option that was picked. "That was a misclick" takes the answer back, until the next question.
   - After a typed answer: the grade, a short explanation and the sentence from the notes. The student can change the grade, until the next question.
   - "I don't know" shows the answer and counts as wrong.
6. **Mastered parts come back** after 3 days, then 7, then 21, and then every 21 days, with 4 questions. All 4 right: the next step. 3 right: the same step again. Fewer: the part goes back to learning. Can be turned off.
7. **Stop at any time.** Every answer is saved at once. The next start goes on at the same question, also after a crash or a power cut. No answer is lost or counted twice.
8. **Progress.** All parts with their last result, the weakest ones, and what comes back when.
9. **Themes.** The six of the mockup, "Late night" at first, calculated from two colors and a scene.

## Decided

| Decision | Reason |
|---|---|
| The terminal version and its four exercises stay as they are | They teach LangGraph. On `main` the exercises are empty on purpose, so the window must not need them |
| The window has its own, simple flow, without LangGraph | A round is a list of questions and a number. It must work on `main` for everybody |
| It reuses `coach/notes.py` and the careful Ollama client in `coach/model.py` | Both are finished and tested |
| It saves its own data and does not use Mastery API | There, early mistakes count forever and nothing can be deleted. Here every round starts from zero |
| The first page of a round shows the student's own notes, not a summary by the model | In both tests the model said something about the notes that is not true. The notes are free and right |
| The sentence from the notes is the proof. What the model writes comes after it | See the test below |
| Windows 11 first | It is what we can test |

## The test that comes before the design

Multiple choice needs wrong options that are really wrong. Tried on 2026-12-31 with `qwen3.5:4b`, on `notes/sample.md` and a page about Python lists, 20 questions in each run, all read by hand.

| | Question, answer and options at once | The model first copies one sentence from the notes |
|---|---|---|
| Right answer is right | 19 of 20 | 20 of 20 |
| More than one option can be right | 1 of 20 | 0 of 20, one is arguable |
| Time for one question | 3.7 s | 4.0 s |

- **The one wrong answer** was "Chlorophyll absorbs red and blue light poorly". The notes say the opposite.
- **A second request that checks the options** did not notice it when it only had to name the right letters (0.4 s). When it has to give a reason for every option first (3 s), it rejected both bad questions every time (8 of 8) and accepted all 21 good ones.
- **The program can verify the copied sentence** by looking for it in the notes. All 20 were there.
- **Reasons for wrong options are not always true**, in about 1 of 10 questions. So the sentence from the notes comes first, and the reason is small.
- Two questions were about the same sentence, because one copy was longer than the other.

**What follows from it.** Every multiple choice question needs: a sentence that is really in the notes, four different options, and a check with reasons that finds exactly the right one. Otherwise it is thrown away and written again. That takes about 7 seconds, so the app must write questions ahead, while the student reads and answers.

**Limits.** 40 questions in total, short facts in simple English. Notes with formulas, tables, long paragraphs or other languages were not tried.

## Out of scope

A download page or a release (the owner decides that), other systems than Windows, phones, accounts, syncing, PDF, Word and pictures, paid models, true or false questions, a practice exam, moving old results over from Mastery API.

## Limits

- Python 3.14 and as few packages as possible. Every new one needs a reason.
- The window's page is plain HTML, CSS and JavaScript without a build step.
- The local server only answers this window: only on this computer, and not to other web pages that are open in a browser.
- A first-year student should be able to read the code.
- Automatic tests need no Ollama, no model and no internet. All of the window's tests together take about two to three minutes.
- Notes, answers and questions are private. They are never written to a log and never leave the computer.

## Assumptions

Practice is on at first. English texts only. One window, one student. What the terminal version has saved stays where it is, and the window does not show it.
