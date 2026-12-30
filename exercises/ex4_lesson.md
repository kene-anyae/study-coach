# Exercise 4: Connect the graph

## What you will learn

- How nodes and arrows become one program.
- What `compile()` does.
- Why the graph must get the checkpointer, and why nobody warns you if it does not.

## The idea

### From pieces to a program

You have written a node that chooses, a function that decides, and two nodes that wait. None of them knows the others. The **graph** says which one runs after which.

You make it in four steps:

1. Create a **builder**. It collects the parts of the plan.
2. Add the **nodes**. Each one has a name and a function.
3. Add the arrows, which LangGraph calls **edges**. `START` is where the graph begins.
4. **Compile** the plan. LangGraph checks it and gives you a graph that can run.

### An example you can run

A robot waters a plant until the soil is wet enough. To try it, save this as `plant.py` in the folder above the project, and run `.venv\Scripts\python ..\plant.py`.

```python
from typing import Literal, TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph


class PlantState(TypedDict, total=False):
    wetness: int


class Robot:
    def measure(self, state):
        print("Wetness:", state["wetness"])
        return {}

    def water(self, state):
        return {"wetness": state["wetness"] + 2}


def enough_water(state) -> Literal["water", "__end__"]:
    if state["wetness"] >= 5:
        return END
    return "water"


robot = Robot()

builder = StateGraph(PlantState)
builder.add_node("measure", robot.measure)
builder.add_node("water", robot.water)
builder.add_edge(START, "measure")
builder.add_conditional_edges("measure", enough_water)
builder.add_edge("water", "measure")
graph = builder.compile(checkpointer=InMemorySaver())

config = {"configurable": {"thread_id": "my plant"}}
result = graph.invoke({"wetness": 1}, config)
print("Finished:", result)
```

It prints:

```
Wetness: 1
Wetness: 3
Wetness: 5
Finished: {'wetness': 5}
```

This is the picture of it. A dotted arrow asks a function where to go:

```mermaid
flowchart TD
    begin([START]) --> measure
    measure -.->|not wet enough| water
    measure -.->|wet enough| finish([END])
    water --> measure
```

Three things are worth a second look:

- **The arrow from `water` goes back to `measure`.** That makes the loop. If you forget it, the graph waters once and stops, without an error.
- **There is no line for the arrow to `END`.** `enough_water` names both of its goals behind the `->` in its first line. LangGraph reads them there. That is the `Literal` from exercise 2.
- **`robot.measure` has no brackets.** With brackets, Python would call the function at once, while you are still building. Without them, you hand over the function itself, and LangGraph calls it later with the state. This works for a method of an object in the same way as for an ordinary function.

### What compile() checks

`compile()` finds an arrow from or to a node that does not exist, for example because of a spelling mistake:

```
ValueError: Found edge ending at unknown node `mesure`
```

It also notices if no arrow comes from `START`, because the graph could not begin:

```
ValueError: Graph must have an entrypoint: add at least one edge from START to another node
```

It does not find any other arrow that you forgot, or one that leads to the wrong node. It cannot know what you wanted. The tests of this exercise do.

### The mistake without a message

In lesson 3 you saw that the state must be saved during a pause. The **checkpointer** does that, and the graph gets it from `compile()`.

What happens without one? Take `cinema.py` from lesson 3, write only `builder.compile()`, and run it again:

```
sell_ticket starts
Paused with: How old are you? The film is The Whale.
```

Up to here everything looks right. The graph has paused, and there was no warning. The next line should send the reply, and only then the program stops with an error:

```
RuntimeError: Cannot use Command(resume=...) without checkpointer
```

A new checkpointer of your own does not help either. The coach opens the session file and gives your function a checkpointer that writes into it. With another one, the coach would look for the waiting question in the wrong place. So use the one you are given.

## Your task

Open `exercises\ex4_build_graph.py` and write `build_graph`. It must connect these nodes:

```mermaid
flowchart TD
    begin([START]) --> check_progress
    check_progress -.->|mastered| finish([END])
    check_progress -.->|not mastered| pick_category
    pick_category --> write_question
    write_question --> ask_student
    ask_student --> grade_answer
    grade_answer --> confirm_grade
    confirm_grade --> count_answers
    count_answers --> save_answer
    save_answer --> check_progress
```

| Node | What it does | Its function |
|---|---|---|
| `check_progress` | Gets the newest results from Mastery API | A method of `nodes` |
| `pick_category` | Chooses the category | Yours, from exercise 1 |
| `write_question` | Asks the model for a question | A method of `nodes` |
| `ask_student` | Waits for the answer | Yours, from exercise 3 |
| `grade_answer` | Asks the model for a grade | A method of `nodes` |
| `confirm_grade` | Waits until the student keeps or flips the grade | Yours, from exercise 3 |
| `count_answers` | Notes how many answers the category has now | A method of `nodes` |
| `save_answer` | Sends the answer to Mastery API | A method of `nodes` |

Your function from exercise 2, `choose_next_step`, is not a node. It decides at the dotted arrows.

Your function gets two things. `nodes` is an object, like `robot` in the example, and five of its methods are nodes. `checkpointer` is the place where the graph must save its state.

Step by step:

1. Create a builder for `CoachState`.
2. Add the eight nodes. Give each one the same name as its function.
3. Add the arrows of the picture.
4. Compile with the checkpointer you were given, and return the result.

Delete the line `raise ExerciseNotDone(4)` when you start.

Why are `count_answers` and `save_answer` two nodes? In this coach, LangGraph saves the state after a node, before the next one starts. If the program is killed while the answer is on its way, the coach compares the saved number with the newest one, and sees whether the answer has arrived. That is how it never counts an answer twice.

## Check it

```powershell
.venv\Scripts\python -m exercises 4
```

The graph runs your functions from exercises 1 to 3, so this command first checks that they still pass.

A failed test names the arrows that are missing and those that should not be there:

```
Missing arrows:
  save_answer -> check_progress
Extra arrows:
  save_answer -> END
```

Here one line was forgotten. LangGraph draws an arrow to `END` by itself if a node has no way on.

If your code stops with an error, look for its last line here:

| The message contains | Reason | What to do |
|---|---|---|
| `missing 1 required positional argument: 'state'` | You called a function, as in `nodes.check_progress()` | Remove the brackets. LangGraph calls the function later, and gives it the state |
| `object is not iterable`, or `unknown node` with `<function` or `<bound method` | An arrow got a function instead of a name | `add_edge` needs the names of the nodes, in quotes |
| `unknown node` with `START` | The word is in quotes | `START` is a variable. Write it without quotes |
| `unknown node` with `END` | You added an arrow to `END` yourself | Remove it. The function of the conditional edge already leads there |
| `unknown node` with another name | There is no node with this name | Compare it with the names of your nodes, letter by letter |

When the test passes, your coach is complete. Start it with the sample notes:

```powershell
.venv\Scripts\python -m coach notes\sample.md
```

If something else is missing, such as Ollama, it tells you what to do.

## Hints

<details>
<summary>Hint 1: the general plan</summary>

Your function has the same four parts as the example, in the same order. Only the names are different, and there are more of them.

Count your lines at the end. There are 8 nodes. In the picture there are 8 ordinary arrows, and 2 dotted ones that belong to one line.

</details>

<details>
<summary>Hint 2: what goes into quotes</summary>

The name of a node is a text, so it needs quotes. Its function is not a text, so it needs none, and no brackets either.

Your own three functions are already imported at the top of the file. The other five belong to `nodes`. Write them with a dot, as the example does with `robot`.

</details>

<details>
<summary>Hint 3: the two arrows that are easy to forget</summary>

- The dotted arrows start at `check_progress`. Look at how the example connects `measure` and `enough_water`. It is one line, and it does not mention `END`.
- The last arrow goes back up to the first node. Without it, the coach would stop after one question.

At the end, do not return the builder. Return what `compile()` gives you.

</details>
