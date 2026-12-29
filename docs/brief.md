# Brief: Study Coach

**Goal.** A student points the coach at a file of their own notes. The coach quizzes them in the terminal, one question at a time, explains what they missed, and keeps returning to weak categories until the topic is mastered. It is also a learning project: the student writes the core LangGraph pieces themselves.

## In scope
1. **Notes in.** One Markdown or plain text file. The first `#` heading (or the file name) is the topic. Each `##` heading is a category.
2. **One question at a time.** The coach picks the category that most needs practice and writes one short-answer question from that section of the notes only.
3. **Grading with an explanation.** The coach grades the answer against the notes, says correct or not, and explains briefly.
4. **The student can correct a grade.** A small local model will sometimes grade wrongly, and recorded answers can never be removed. So the student sees the grade first and can flip it before it is saved.
5. **Mastery comes from Mastery API.** Topics, answers and progress go through the existing HTTP API (see below). The coach never decides mastery itself.
6. **Stop and resume.** The student can quit at any time and continue later, even in the middle of a question, without an answer being lost or counted twice.
7. **One command to start.** It starts Mastery API if it is not already running, and stops only what it started. If Ollama or the model is missing, it says exactly what to do.

## The student writes the core
Three or four core LangGraph pieces are left as guided exercises, for example the routing decision, pausing for an answer, and connecting the graph.
- Each exercise has a short lesson from the basics, clear instructions, hints, and its own tests, with one command to check it.
- The student does them in order, and each builds on the one before.
- Everything around them (notes parsing, model calls, API client, terminal screen, tests) is finished and working.
- A complete reference solution lives on the branch `reference-solution`, never on `main`. It proves the exercises can be solved, and lets the student use the coach straight away.
- `main` must stay green on GitHub both before and after each exercise is done.

## Out of scope
A web page, several users, PDF or Word files, images, paid model APIs, spaced repetition, and any change to Mastery API.

## Constraints
- Windows 11, Python 3.14, a laptop with 16 GB of memory and a 6 GB graphics card.
- LangGraph 1.3.6 and langchain-ollama 1.2.0 were installed and imported on this Python version on 2026-12-29. Local model through Ollama: `qwen3.5:4b` by default, configurable.
- No API keys and no cost. Notes never leave the computer.
- Automated tests must not need Ollama, a model, the network or Mastery API. They use fakes.
- Readable by a first-year computer science student who knows Python basics and has seen one introductory LangGraph lesson.
- The student's own notes are private and must never be committed. The repo includes one short sample note written for this project.

## Mastery API
A separate local project in the sibling folder `mastery-api`, run with `.venv\Scripts\python -m mastery` on `http://127.0.0.1:8000`. Its contract is `docs/openapi.yaml` there. Points that matter:
- `POST /topics`, `POST /answers`, `GET /progress?topic=`.
- Mastered means at least 90% overall and in every category, with at least 10 answers in every category.
- Every successful `POST /answers` adds an answer. Repeating a request counts twice, and nothing can be deleted.
- Names are 1 to 100 characters, at most 50 categories, matched without regard to case.

## Assumptions
- Short-answer questions, not multiple choice.
- Categories come from the headings, not from the model, so they stay the same between sessions.
- If the headings change after a topic was created, the coach explains the problem instead of guessing.

## Done when
Every in-scope item works against the real model and the real Mastery API on the reference branch, the exercises are solvable using only their own instructions, and both branches pass on GitHub.
