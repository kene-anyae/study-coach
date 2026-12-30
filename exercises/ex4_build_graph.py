"""Exercise 4: connect all the pieces into one graph. Read ex4_lesson.md first."""

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from coach.nodes import Nodes
from coach.state import CoachState
from exercises.ex1_pick_category import pick_category
from exercises.ex2_choose_next_step import choose_next_step
from exercises.ex3_pause import ask_student, confirm_grade


def build_graph(nodes: Nodes, checkpointer: BaseCheckpointSaver) -> CompiledStateGraph:
    """Connect the eight nodes of the coach, as in the picture in the lesson.

    Three nodes are your own functions: pick_category, ask_student and confirm_grade. The other
    five are methods of `nodes`, for example nodes.check_progress. Give every node the name of
    its function. After "check_progress", your function choose_next_step decides where to go.

    Return the compiled graph. It must save its state in `checkpointer`.
    """
    builder = StateGraph(CoachState)

    builder.add_node("check_progress", nodes.check_progress)
    builder.add_node("pick_category", pick_category)
    builder.add_node("write_question", nodes.write_question)
    builder.add_node("ask_student", ask_student)
    builder.add_node("grade_answer", nodes.grade_answer)
    builder.add_node("confirm_grade", confirm_grade)
    builder.add_node("count_answers", nodes.count_answers)
    builder.add_node("save_answer", nodes.save_answer)

    builder.add_edge(START, "check_progress")
    # The possible ways, "pick_category" and END, are in the return type of choose_next_step.
    builder.add_conditional_edges("check_progress", choose_next_step)
    builder.add_edge("pick_category", "write_question")
    builder.add_edge("write_question", "ask_student")
    builder.add_edge("ask_student", "grade_answer")
    builder.add_edge("grade_answer", "confirm_grade")
    builder.add_edge("confirm_grade", "count_answers")
    # Two steps, so that the count is saved to disk before the answer is sent.
    builder.add_edge("count_answers", "save_answer")
    builder.add_edge("save_answer", "check_progress")  # the loop

    return builder.compile(checkpointer=checkpointer)
