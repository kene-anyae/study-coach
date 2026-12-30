# Exercise 1: Choose the next category

## What you will learn

- A node is an ordinary function. It reads the state and returns what changed.
- Why a node returns only the changed fields, and never changes the state it was given.
- How to turn a rule with ties into code.

## The idea

### A node reads the state and returns what changed

A LangGraph program is a set of nodes with arrows between them. The nodes do not call each other. They share one dictionary, the **state**. For each node, LangGraph does three things:

1. It calls the function and gives it the state.
2. The function returns a small dictionary with the new values.
3. LangGraph puts those values into the state and moves on to the next node.

Here is a node for a shop. It adds up the prices in a basket:

```python
def add_up(state):
    total = 0
    for price in state["prices"]:
        total = total + price
    return {"total": total}
```

| Moment | Value |
|---|---|
| State before | `{"customer": "Ada", "prices": [3, 4]}` |
| The node returns | `{"total": 7}` |
| State after | `{"customer": "Ada", "prices": [3, 4], "total": 7}` |

`customer` and `prices` are still there, although the node did not return them. LangGraph keeps every field that you do not return.

Two rules follow from this:

- **Return only what changed.** Then everybody can see in one line what the node does. There is a second reason: some graphs have a field that collects values, for example a list of log lines. If LangGraph joins the old list and the returned one with `+`, a node that returns the whole state adds all the old lines a second time.
- **Read the state, but do not change it.** `state["prices"].sort()` changes the list inside the state, but LangGraph is not told about it. Whether the new order is saved then depends on where the state is stored. And nobody can see from the `return` line that the node changed it. `sorted(state["prices"])` is safe, because it makes a new list.

### Which category needs most practice?

The first idea is "the one with the lowest score". Look at two categories:

| Category | Correct answers | Score |
|---|---|---|
| Cells | 19 of 20 | 95% |
| Plants | 3 of 3 | 100% |

Mastery API wants two things from every category: at least 10 answers, and at least 90% of them correct. Cells has both. Plants has too few answers.

"Lowest score first" chooses Cells. One more correct answer gives 20 of 21, which is 95.2%. That is still lower than 100%, so it chooses Cells again, and again. The old mistake never goes away, so Cells never reaches 100% and Plants never gets a question. The coach would run forever.

A better question is: **how many correct answers in a row does this category still need?** The function `answers_needed(category)` is already written and imported in your file. Give it the whole dictionary of a category, not only the name, and it returns that number:

| Category | Correct answers | `answers_needed` |
|---|---|---|
| Light reactions | 19 of 20 | 0 |
| Calvin cycle | 3 of 3 | 7 |
| Why it matters | 4 of 6 | 14 |
| Leaf structure | 0 of 0 | 10 |

The largest number needs most practice, so `Why it matters` is next.

### Ties

In a new topic every category needs 10, so there must be a rule for equal numbers:

1. Take the category with the most answers needed.
2. If several are equal, take the one with the fewest answers so far.
3. If they are still equal, take the one that comes first in the list.

Try it on paper before you write code. Which one is next?

| Category | Correct answers | `answers_needed` |
|---|---|---|
| Roots | 2 of 2 | 8 |
| Cells | 8 of 10 | 10 |
| Plants | 0 of 0 | 10 |

Rule 1 leaves Cells and Plants. Rule 2 chooses Plants, because 0 answers are fewer than 10.

## Your task

Open `exercises\ex1_pick_category.py` and write `pick_category`.

This is the part of the state that you need:

```python
{
    "progress": {
        "categories": [
            {"name": "Light reactions", "correct": 19, "answered": 20, "score": 95.0},
            {"name": "Calvin cycle", "correct": 3, "answered": 3, "score": 100.0},
        ],
    },
}
```

For this state, your function must return `{"category": "Calvin cycle"}`.

Step by step:

1. Get the list of categories out of the state.
2. Find the category that wins by the three rules above.
3. Return a dictionary with one field, `category`. Its value is the name only, not the whole category.

Delete the line `raise ExerciseNotDone(1)` when you start.

## Check it

```powershell
.venv\Scripts\python -m exercises 1
```

A failed test shows the categories, the expected result and what you returned. Work out on paper why the expected one wins, then find the line in your code that decides differently.

## Hints

<details>
<summary>Hint 1: the general plan</summary>

This is like finding the largest number in a list. Go through the list once, and remember the best one so far. At the end, the best one so far is the best of all.

</details>

<details>
<summary>Hint 2: when does another category win?</summary>

Begin with the first category as the best so far. Another category takes its place in two cases only:

- it needs more answers, or
- it needs the same number of answers and has fewer answers so far.

In every other case, keep the one you have. Think about what this means for two categories that are equal in both numbers: rule 3 is then already done.

</details>

<details>
<summary>Hint 3: comparing two things at once</summary>

You can write the two cases with `or` and `and`. Python can also compare pairs. It looks at the first numbers, and only if they are equal at the second ones:

```python
(3, 50) > (2, 99)    # True, because 3 is more than 2
(3, 50) > (3, 20)    # True, because the first numbers are equal and 50 is more than 20
```

In this exercise one number should be large to win and the other one small. A minus sign turns that around: 2 is less than 5, but -2 is more than -5.

</details>
