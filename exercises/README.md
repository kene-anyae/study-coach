# Exercises

The coach is a LangGraph program with a few pieces missing. You write those pieces. Everything around them is finished: reading the notes, the model, the connection to Mastery API and the screen.

| # | Lesson | You edit | You write |
|---|---|---|---|
| 1 | [ex1_lesson.md](ex1_lesson.md) | `ex1_pick_category.py` | A node: which category comes next? |
| 2 | [ex2_lesson.md](ex2_lesson.md) | `ex2_choose_next_step.py` | A conditional edge: go on or stop? |
| 3 | [ex3_lesson.md](ex3_lesson.md) | `ex3_pause.py` | Two nodes that wait for the student |
| 4 | [ex4_lesson.md](ex4_lesson.md) | `ex4_build_graph.py` | The graph that connects everything |

Do them in this order. Each lesson uses ideas from the one before.

## Before you start

Run every command in PowerShell, from the main folder of the project. Install the packages once:

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
```

## How to do an exercise

1. Read the lesson on GitHub, or in the Markdown preview of your editor (`Ctrl+Shift+V` in VS Code). There the pictures are drawn and the hints are closed.
2. Open the Python file. Read the text under the function name, which says what to return.
3. Delete the line `raise ExerciseNotDone(...)` and write your code there.
4. Check it:

   ```powershell
   .venv\Scripts\python -m exercises 1    # check one
   .venv\Scripts\python -m exercises      # check all, one line each
   ```

5. If a test fails, read the first failure. It shows what was expected and what your function returned. If your code stopped with an error, look for the lines that start with `E`. In between you may see files from the folder `site-packages`. That is LangGraph calling your function, and the mistake is not there. The same error can appear many times. Then it is enough to read the last one.
6. When the exercise has passed, save it in Git:

   ```powershell
   git add exercises
   git commit -m "Finish exercise 1"
   ```

   If Git says `Author identity unknown`, it does not know yet who you are. Run the two `git config --global` commands that it shows, with your own name and e-mail address, and commit again. Everyone who can see the repository can see both.

### Messages with a simple reason

| The message contains | Reason | What to do |
|---|---|---|
| `Returned: None` or `Actual: None` | The function ended without `return` | Return the result, on every way through your function |
| `ModuleNotFoundError: No module named 'coach'` | You used the Run button of your editor, so Python does not find the rest of the project | Run your exercises only with the check command |
| `source code string cannot contain null bytes` | The file is saved as UTF-16 | Save it as UTF-8 |
| `reading from stdin while output is captured!` | Your code in exercise 3 calls `input()` | Do not follow pytest's advice to use `-s`. Wait for the student in the way the lesson explains |

## Why the project's tests can be red

`.venv\Scripts\python -m pytest` runs all tests of the project, and so does GitHub after every push.

| Your exercise | Its tests |
|---|---|
| Not started | Skipped, with the reason at the end of the output |
| Started, but not right yet | Red |
| Right | Green |

Red in the middle of an exercise is normal. Commit when the check passes, and `main` stays green.

## The reference solution

The branch `reference-solution` is the same project with the exercises solved. Use it to run the coach before you have done the exercises, or to compare after yours have passed.

Git keeps one version of each file in the folder, so put your own work away first. Commit it if the exercise has passed. If it is unfinished, use `git stash`:

```powershell
git stash                       # only for unfinished work
git switch reference-solution
```

To go back:

```powershell
git switch main
git stash pop                   # only if you used git stash
```
