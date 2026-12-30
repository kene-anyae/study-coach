# Exercise 2: Go on or stop

## What you will learn

- A conditional edge is an arrow that asks a function where to go.
- That function returns the name of the next node, not a change to the state.
- `END` is only a name for a text.

## The idea

### An arrow that asks a question

An ordinary edge always goes the same way: after node A comes node B. A **conditional edge** calls a function first. The function reads the state and returns the name of the node that comes next.

Here is a drinks machine. After each coin it must decide what to do:

```python
def after_coin(state):
    if state["paid"] < state["price"]:
        return "ask_for_coin"
    return "give_drink"
```

This line connects the function to the graph. It says: after the node `count_coins`, ask `after_coin`.

```python
builder.add_conditional_edges("count_coins", after_coin)
```

A drink costs 3, and the customer puts in one coin at a time:

| `paid` | `price` | `after_coin` returns | What happens |
|---|---|---|---|
| 1 | 3 | `"ask_for_coin"` | Back to the customer |
| 2 | 3 | `"ask_for_coin"` | Back to the customer |
| 3 | 3 | `"give_drink"` | The machine goes on |

Compare this with exercise 1. A node returns a **dictionary** with changes. This function returns a **text**, the name of a node, and changes nothing.

### The way out

The arrow back to the customer makes a loop. Every loop needs a way out. In LangGraph the way out has the name `END`:

```python
from langgraph.graph import END

print(END)    # __end__
```

So `END` is the text `"__end__"`. If the function returns it, no other node runs and the graph is finished.

This also explains the first line of your function. `Literal["pick_category", "__end__"]` means: the result is one of exactly these two texts. LangGraph reads it to find out which arrows are possible. Python itself does not check it, so a spelling mistake shows up only when the program runs.

### Where your function sits in the coach

```mermaid
flowchart LR
    check_progress -->|your function| pick_category
    check_progress -->|your function| finish([END])
    pick_category --> more[question, answer, grade]
    more --> check_progress
```

`check_progress` asks Mastery API for the newest results and puts them into the state. Then your function decides. This happens before every question.

### Who decides that a topic is mastered?

The results contain scores, and also a field `mastered` that is `True` or `False`. It is tempting to look at the scores yourself. Do not do it, for two reasons:

- A score alone is not enough. 3 of 3 correct answers are 100%, but a category needs at least 10 answers.
- Mastery API already has the complete rule. If you write it again, there are two rules. If one of them changes later, they disagree, and the coach may stop too early or never.

One place decides, and everybody else reads the decision.

## Your task

Open `exercises\ex2_choose_next_step.py` and write `choose_next_step`.

This is the part of the state that you need:

```python
{
    "progress": {
        "mastered": False,
        "overall": {"correct": 7, "answered": 9, "score": 77.8},
        "categories": [...],
    },
}
```

Step by step:

1. Find the decision of Mastery API in the state.
2. If the topic is mastered, the coach is finished.
3. If not, the next node is `pick_category`, the one from exercise 1.

Return the name of the next step as a text, not in a dictionary. Delete the line `raise ExerciseNotDone(2)` when you start.

## Check it

```powershell
.venv\Scripts\python -m exercises 2
```

Two of the tests have scores that do not fit the decision, for example perfect scores with `mastered` set to `False`. If those fail, your function looks at the scores. An error with `NoneType` has the same reason: `score` is `None` as long as a category has no answers.

## Hints

<details>
<summary>Hint 1: say it in words first</summary>

Complete this sentence: "If ..., the coach stops. Otherwise it goes on." One field in the state answers the question. You need no loop and no calculation.

</details>

<details>
<summary>Hint 2: a value inside a dictionary inside a dictionary</summary>

Use one pair of brackets for each level. If an order contains a customer, and the customer has a city, it is `state["customer"]["city"]`.

A field that is already `True` or `False` can stand in an `if` by itself. You do not have to compare it with anything.

</details>

<details>
<summary>Hint 3: two names, two ways to write them</summary>

You need two `return` lines, one for each way. `END` is a variable that is already imported at the top of the file, so write it without quotes. With quotes, `"END"` is a different text, and LangGraph knows no node with that name. The name of an ordinary node is a text, so it needs quotes.

</details>
