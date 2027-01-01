# Study Coach

> **Beta.** An experiment that works from start to finish, but has only been tested on Windows. Things can still change.

Study Coach asks you questions about your own notes, one at a time, until you know them. It runs on a local AI model, so it is free, needs no account, and your notes stay on your computer.

There are two versions:

| | For | Start here |
|---|---|---|
| **The window** | Studying. It opens with a double click | [Set it up](#set-it-up) |
| **The terminal version** | Learning how an AI agent works. It is built with LangGraph, and you write four pieces of it yourself | [The terminal version](#the-terminal-version) |

## Set it up

For the window. You need Windows 11, an internet connection, and about 10 GB of free disk space, most of it for the AI model and the program that runs it. You do this once.

1. **Install Python.** Open [the page of Python 3.14](https://www.python.org/downloads/release/python-31410/), scroll down to "Files" and download the "Windows installer (64-bit)". Open the downloaded file. If it offers to add Python to the PATH, tick that box. Then click "Install Now".
2. **Get Study Coach.** Download [this ZIP file](https://github.com/kene-anyae/study-coach/archive/refs/heads/main.zip). Right-click it, choose "Extract All", and choose a new folder directly in your own user folder, such as `C:\Users\you\StudyCoach`. Documents is not a good place, because OneDrive often copies that folder, and step 4 adds 6,000 files.
3. **Open the folder** until you see a file with the name `Study Coach`. Right-click an empty place in this folder and choose "Open in Terminal". A window for typing commands opens.
4. **Install what the program needs.** Copy the first line into that window and press Enter. When it is done, do the same with the second one, which takes a few minutes:

   ```powershell
   python -m venv .venv
   .venv\Scripts\python -m pip install -r requirements.txt
   ```

   You can close that window now, and you will not need it again.
5. **Double-click `Study Coach`** (Windows may show it as `Study Coach.pyw`). The window opens.
6. **Let it guide you to the AI model.** A box on "Topics" says what is missing. It can take a few seconds to appear. Click "Get Ollama", which is the free program that runs the model, and install it. Study Coach finds it by itself. Then click "Download 3.3 GB".

From now on, only step 5 is needed. Everything except the questions already works during the download.

## Use the window

1. Click "Try it with sample notes" for a first look, or "Add my notes" for your own. They are a text file or pasted text, where a line with `#` is the topic and each line with `##` begins a part:

   ```markdown
   # Photosynthesis

   ## Light reactions
   - The light reactions happen in the thylakoid membranes of the chloroplast.

   ## Calvin cycle
   - The Calvin cycle happens in the stroma.
   ```

2. Pick a part and read it. "Practice first" gives you 4 questions that do not count.
3. Start the round. With at least 90 % right, the part is mastered. Otherwise you see what went wrong, and the next round starts from zero and asks in other words.
4. A mastered part comes back after 3 days, then 7, then 21, with 4 questions.

- **The sentence from your notes is what counts.** It is shown after every answer. The model can be wrong, so you can change the grade of an answer that you have typed.
- **Stop at any time.** Every answer is saved at once, and the next start goes on at the same question.
- **Short, complete sentences** make the best questions.
- In the settings at the top, you choose the kind of question, 5, 10 or 15 questions in a round, and one of six themes.

Your topics and your progress are in the folder `%LOCALAPPDATA%\StudyCoach`. Nothing is sent to the internet.

| Problem | Help |
|---|---|
| The terminal says that `python` was not found | Close it and open it again. If that does not help, install Python again, and tick the box for the PATH |
| "Study Coach is not set up yet" or "A package is missing" | Do steps 3 and 4 again |
| The window stays empty for more than a minute | Close it and open Study Coach again. The part of Windows that shows the page sometimes gets stuck while it starts |
| The window says that Ollama is not running | Open Ollama from the Start menu. The window finds it by itself |
| The first question takes long | The model is loading, which can take a minute. Without a graphics card, every question takes longer |

## The terminal version

The coach for the terminal is built with [LangGraph](https://docs.langchain.com/oss/python/langgraph/overview). It keeps going back to your weak spots until you have mastered the topic.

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

### Set up the terminal version

> **Mastery API is private at the moment,** so for now nobody else can download it, and without it the terminal version does not start. The window does not need it. The lessons and exercises work without it: skip its part and the model below, and go to [The exercises](#the-exercises).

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

### Try it now

On `main`, the four exercises are still empty, so the coach cannot run there yet. The branch `reference-solution` has them solved. In the folder `study-coach`:

```powershell
git switch reference-solution
.venv\Scripts\python -m coach notes\sample.md
```

The first question can take a minute, while the model loads. After that, a question or a grade takes one or two seconds on a laptop with an NVIDIA RTX 4050. The coach starts Mastery API by itself and stops it again at the end. While the coach runs, you can open http://127.0.0.1:8000 in your browser to see your progress in all topics. Quit with `/quit`, and go back to your own version before you start with the exercises:

```powershell
git switch main
```

### The exercises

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

### Use your own notes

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

### How it works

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

### If something goes wrong

The coach says what is wrong and what to do. Three things to know:

| Problem | Help |
|---|---|
| The computer is slow after you stop | Ollama keeps the model in memory for about 5 minutes. `ollama stop qwen3.5:4b` frees it at once |
| Mastery API still runs, because the coach was killed in Task Manager | The next start finds it and uses it. To stop it, use the command below |
| You want to forget the waiting question | Delete `sessions.sqlite`. The answers already counted stay in Mastery API |

```powershell
Get-NetTCPConnection -LocalPort 8000 -State Listen | ForEach-Object { Stop-Process -Id $_.OwningProcess }
```

## The project

| Folder | What is in it |
|---|---|
| `window` | The window: a small local server, and the page in `window/page` |
| `coach` | The finished parts of the terminal version: notes, model, Mastery API, screen, session |
| `exercises` | The four lessons, the files you edit and the check command |
| `tests` | All tests. None of them needs Ollama, a model or the internet |
| `docs` | The brief, the [design](docs/design.md) with the reason for each decision, and the [test with the real model](docs/live-check.md). The same for the window: [brief](docs/window/brief.md), [design](docs/window/design.md) and [requests](docs/window/api.md) |

Run the tests with `.venv\Scripts\python -m pytest`. They take two to three minutes. GitHub runs them on every pull request.

## Tickets

[GitHub Issues](https://github.com/kene-anyae/study-coach/issues)

## License

[MIT](LICENSE): you can use, change and share the code, as long as you keep the copyright notice.
