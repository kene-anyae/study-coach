# Exercise 3: Wait for the student

## What you will learn

- How `interrupt()` stops a graph in the middle, and how the graph continues later.
- Why a node that pauses runs again from its first line.
- What must not stand before the pause.

## The idea

### Why not `input()`?

`input()` also waits for the student. But everything the program knows is in memory while it waits. If the window is closed, the question is lost.

The coach should continue tomorrow with the same question. So it must save the state and stop, and find its place again later. LangGraph does this in four steps:

1. A node calls `interrupt(value)`. The value is what the person should see.
2. LangGraph saves the state and stops the graph. The program shows the value. It may even end here.
3. When there is a reply, the program starts the graph again with `Command(resume=reply)`.
4. LangGraph runs the node again. This time `interrupt()` does not stop. It returns the reply.

### An example you can run

A cinema sells a ticket, and the price depends on the age. To try it, save this as `cinema.py` in the folder above the project, and run `.venv\Scripts\python ..\cinema.py`.

```python
from typing import TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt


class CinemaState(TypedDict, total=False):
    film: str
    price: int


def sell_ticket(state):
    print("sell_ticket starts")
    age = interrupt(f"How old are you? The film is {state['film']}.")
    print("The reply is", age)
    if age < 12:
        return {"price": 5}
    return {"price": 9}


builder = StateGraph(CinemaState)
builder.add_node("sell_ticket", sell_ticket)
builder.add_edge(START, "sell_ticket")
builder.add_edge("sell_ticket", END)

# The checkpointer is the place where the state is saved. The thread_id says whose state it is.
graph = builder.compile(checkpointer=InMemorySaver())
config = {"configurable": {"thread_id": "visitor 1"}}

result = graph.invoke({"film": "The Whale"}, config)
print("Paused with:", result["__interrupt__"][0].value)

result = graph.invoke(Command(resume=10), config)
print("Price:", result["price"])
```

It prints:

```
sell_ticket starts
Paused with: How old are you? The film is The Whale.
sell_ticket starts
The reply is 10
Price: 5
```

This example must keep running between the pause and the reply. `InMemorySaver` keeps the saved state in memory only, so it is gone when the program ends. The real coach uses a SQLite file instead.

### Why does it start twice?

`sell_ticket starts` is there two times. Python cannot save a function that is half finished. LangGraph can only save the state. So it does this:

| Run | What `interrupt()` does | What happens to the function |
|---|---|---|
| First | Raises a special exception | It stops at this line. The lines below do not run |
| Second | Returns the reply | It runs from the first line to the end |

Two rules follow from this:

- **Do nothing important before the pause.** Those lines run twice. If a node asked the model for a question and then paused, the second run would ask again and get another question. The student would have answered a question that is gone. That is why the coach writes the question in one node and waits in the next one.
- **Do not put `interrupt()` inside `try` with `except Exception`.** That would catch the special exception, and the graph would never pause.

## Your task

Open `exercises\ex3_pause.py` and write two functions. Do `ask_student` first.

| | `ask_student` | `confirm_grade` |
|---|---|---|
| When | A question is ready | The model has graded the answer |
| Give `interrupt()` | `{"kind": "question", "category": ..., "question": ...}` | `{"kind": "grade", "correct": ..., "explanation": ...}` |
| The reply | The student's answer, a text | The text `"keep"` or `"flip"` |
| Return the field | `answer` | `correct` |

Replace each `...` with the value from the state. `kind` is a fixed text, so that the screen knows which of the two pauses it has to show.

`confirm_grade` exists because a small model sometimes grades wrongly. The student sees the grade before it is saved, and can flip it:

| `correct` in the state | Reply | `correct` that you return |
|---|---|---|
| `True` | `"keep"` | `True` |
| `False` | `"keep"` | `False` |
| `True` | `"flip"` | `False` |
| `False` | `"flip"` | `True` |

Step by step, for both functions:

1. Build the dictionary for the screen.
2. Pause with it, and keep the reply in a variable.
3. Return a dictionary with one field.

Delete the line `raise ExerciseNotDone(3)` in each function when you start it.

## Check it

```powershell
.venv\Scripts\python -m exercises 3
```

You do not build a graph in this exercise. The tests put each function into a small graph of its own, like the one in the example, and send the reply.

When only `ask_student` is done, 1 test passes and 4 fail. That is right, because those 4 test `confirm_grade`.

## Hints

<details>
<summary>Hint 1: which line of the example matters?</summary>

Look at the line with `age =` in `sell_ticket`. It does two jobs: it shows something to the person, and it gives you the reply. Both of your functions need one line like this. You do not need `Command`, because the tests and later the coach send the reply.

</details>

<details>
<summary>Hint 2: what goes into the brackets</summary>

`interrupt()` takes one value. In the example it is a text, but it can also be a dictionary. The names of the fields must be exactly as in the table, because the screen looks for them.

If a test says "gave interrupt() the wrong value", compare the two dictionaries it shows field by field.

</details>

<details>
<summary>Hint 3: from a word to True or False</summary>

In `confirm_grade` the reply is a word, but `correct` must be `True` or `False`. The word alone does not tell you the result. You need the word and the grade from the state together.

Go through the last table again: for one of the two words, the grade stays as it is. For the other one, Python's `not` gives you the opposite: `not True` is `False`, and `not False` is `True`.

</details>
