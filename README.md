# Study Coach

> **Beta.** An experiment that works from start to finish, but has only been tested on Windows. Things can still change.

A study coach for the terminal, built with [LangGraph](https://docs.langchain.com/oss/python/langgraph/overview). It asks you questions about your own notes, one at a time, and keeps going back to your weak spots until you have mastered the topic.

It runs on a local AI model, so it is free and your notes stay on your computer.

```
[Light reactions] What is the name of the stack of thylakoids found in chloroplasts?
Your answer (/quit to stop): a stroma
Grading...

The coach says: NOT CORRECT
Your answer is incorrect because a stack of thylakoids is called a granum, not a stroma. The stroma is the fluid surrounding the thylakoids.
s = save, f = flip the grade and save, /quit = stop: s
Saved as not correct. Light reactions: 0 of 1 correct.
```

- **You decide the grade.** In [a test with the real model](docs/live-check.md), 15 of 16 grades were right. So you see every grade before it is saved, and can flip it. The explanation can be wrong too: your notes are what counts.
- **Stop at any time.** The next start continues at the same question. Even if the program is killed, an answer is counted exactly once, apart from [a few rare cases](docs/design.md#the-gap-that-remains).
- **You write four pieces of it yourself.** They are guided exercises about the main ideas of LangGraph. See [The exercises](#the-exercises).

## Set it up

> **Mastery API is private at the moment,** so for now nobody else can download it, and without it the coach does not start. The lessons and exercises work without it: skip its part and the model below, and go to [The exercises](#the-exercises).

You need Windows, [Git](https://git-scm.com/download/win), [Python 3.14](https://www.python.org/downloads/release/python-31410/) and [Ollama](https://ollama.com/download). The model needs 3.3 GB of disk space, and about 4 GB of free memory while it runs.

If the Python installer offers to add Python to the PATH, say yes. Then open a new PowerShell window and run `python --version`. It must show 3.14.

Run these in PowerShell, in the folder where you keep your projects. The two projects must be next to each other, because the coach looks for Mastery API there.

```powershell
# Mastery API keeps your results and decides when a topic is mastered
git clone https://github.com/kene-anyae/mastery-api
cd mastery-api
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
cd ..

# the coach
git clone https://github.com/kene-anyae/study-coach
cd study-coach
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt

# the model
ollama pull qwen3.5:4b
```

## Try it now

On `main`, the four exercises are still empty, so the coach cannot run there yet. The branch `reference-solution` has them solved. In the folder `study-coach`:

```powershell
git switch reference-solution
.venv\Scripts\python -m coach notes\sample.md
```

The first question can take a minute, while the model loads. After that, a question or a grade takes one or two seconds on a laptop with an NVIDIA RTX 4050. The coach starts Mastery API by itself and stops it again at the end. While the coach runs, you can open http://127.0.0.1:8000 in your browser to see your progress in all topics. Quit with `/quit`, and go back to your own version before you start with the exercises:

```powershell
git switch main
```

## The exercises

| # | You write | You learn |
|---|---|---|
| 1 | Which category comes next? | Nodes, and how they change the state |
| 2 | Go on or stop? | Conditional edges |
| 3 | Wait for the student | `interrupt()`, and why a node runs twice |
| 4 | Connect everything | Building a graph with a checkpointer |

Start with [exercises/README.md](exercises/README.md). Then read the first lesson, [exercises/ex1_lesson.md](exercises/ex1_lesson.md), and check your work with:

```powershell
.venv\Scripts\python -m exercises 1
```

When all four pass, the coach runs on `main` with your own code.

## Use your own notes

Notes are a Markdown file. The `#` heading is the topic, and each `##` heading is a category that you have to master:

```markdown
# Photosynthesis

## Light reactions
- The light reactions happen in the thylakoid membranes of the chloroplast.

## Calvin cycle
- The Calvin cycle happens in the stroma.
```

Save it in the folder `notes`, for example as `notes\biology.md`. Git ignores your files there, so they are never uploaded.

```powershell
.venv\Scripts\python -m coach notes\biology.md
```

- A category is mastered with at least 10 answers, of which at least 90% are correct. So write enough facts for 10 different questions.
- You can edit the text at any time. The headings are fixed once you have started, because Mastery API cannot change a topic. For other headings, give the notes a new `#` heading.
- `--model NAME` uses another Ollama model.

## How it works

```mermaid
flowchart TD
    begin([START]) --> check_progress
    check_progress -->|mastered| finish([END])
    check_progress -->|not mastered| pick_category
    pick_category --> write_question
    write_question --> ask_student
    ask_student --> grade_answer
    grade_answer --> confirm_grade
    confirm_grade --> count_answers
    count_answers --> save_answer
    save_answer --> check_progress
```

Each box is a small Python function, called a node. LangGraph saves the state after each one in `sessions.sqlite`, which is how the coach finds its place again. `count_answers` notes how many answers the category has before a new one is sent. After a crash, the coach compares that number and knows whether the answer had already arrived.

| Folder | What is in it |
|---|---|
| `coach` | The finished parts: notes, model, Mastery API, screen, session |
| `exercises` | The four lessons, the files you edit and the check command |
| `tests` | All tests. None of them needs Ollama, a model or the internet |
| `docs` | The brief, the [design](docs/design.md) with the reason for each decision, and the [test with the real model](docs/live-check.md) |

Run the tests with `.venv\Scripts\python -m pytest`. They take two to three minutes. GitHub runs them on every pull request.

## If something goes wrong

The coach says what is wrong and what to do. Three things to know:

| Problem | Help |
|---|---|
| The computer is slow after you stop | Ollama keeps the model in memory for about 5 minutes. `ollama stop qwen3.5:4b` frees it at once |
| Mastery API still runs, because the coach was killed in Task Manager | The next start finds it and uses it. To stop it, use the command below |
| You want to forget the waiting question | Delete `sessions.sqlite`. The answers already counted stay in Mastery API |

```powershell
Get-NetTCPConnection -LocalPort 8000 -State Listen | ForEach-Object { Stop-Process -Id $_.OwningProcess }
```

## Tickets

[GitHub Issues](https://github.com/kene-anyae/study-coach/issues)

## License

[MIT](LICENSE): you can use, change and share the code, as long as you keep the copyright notice.
