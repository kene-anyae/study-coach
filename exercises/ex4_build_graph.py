"""Exercise 4: connect all the pieces into one graph. Read ex4_lesson.md first."""

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from coach.nodes import Nodes
from coach.state import CoachState
from exercises.ex1_pick_category import pick_category
from exercises.ex2_choose_next_step import choose_next_step
from exercises.ex3_pause import ask_student, confirm_grade
from exercises.status import ExerciseNotDone


def build_graph(nodes: Nodes, checkpointer: BaseCheckpointSaver) -> CompiledStateGraph:
    """Connect the eight nodes of the coach, as in the picture in the lesson.

    Three nodes are your own functions: pick_category, ask_student and confirm_grade. The other
    five are methods of `nodes`, for example nodes.check_progress. Give every node the name of
    its function. After "check_progress", your function choose_next_step decides where to go.

    Return the compiled graph. It must save its state in `checkpointer`.
    """
    raise ExerciseNotDone(4)  # delete this line when you start
