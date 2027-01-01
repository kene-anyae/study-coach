// What the buttons of a run do: open a part, start, answer, take back, go on, stop.

import { showToast } from "./basics.js";
import { when } from "./home.js";
import { refresh, showScreen, state, updateHome, updateStudy } from "./screens.js";

/**
 * Send a request that changes something in a run, and show the reply. Return false if it was about
 * something that is gone or has moved on, for example in another window. Then the screen shows what
 * is there now.
 */
async function change(path, body) {
  try {
    await updateStudy(path, body);
    return true;
  } catch (error) {
    if (error.code !== "not_now" && error.code !== "not_found") throw error;
    await startOver();
    return false;
  }
}

/** Forget what the Question screen shows, and ask the program. */
function startOver() {
  state.study = null;
  return refresh();
}

/* ---------- Parts ---------- */

/** Open a part on the Question screen. If it comes back today, its review starts at once. */
export async function openPart({ id }) {
  const { screen } = state;
  // The day, the topics and the runs can have changed since this screen was drawn.
  await updateHome("api/home");
  const isWanted = (part) => part.id === Number(id);
  const topic = state.home.topics.find((one) => one.parts.some(isWanted));
  if (!topic) {
    await startOver();
    return;
  }

  const part = topic.parts.find(isWanted);
  const { open_run: openRun, mastered, comes_back_in: days } = part;
  if (mastered && days !== 0 && !openRun) {
    showToast(days === null
      ? `${part.name} is mastered.`
      : `${part.name} is mastered and comes back ${when(days)}.`);
    return;
  }
  const isReview = days === 0 && !openRun;
  const isOpen = isReview
    ? await change("api/start", { part_id: part.id, type: "review" })
    : await change("api/open", { part_id: part.id });
  // The student may have gone to another screen in the meantime.
  if (!isOpen || state.screen !== screen) return;
  state.topicId = topic.id;
  showScreen("study");
}

/** After a round that was not enough: the same part again, with what went wrong. */
export function readAgain({ part }) {
  return change("api/open", { part_id: Number(part) });
}

export function startRun({ part, type }) {
  return change("api/start", { part_id: Number(part), type });
}

export function stop() {
  const isInRun = state.study?.stage === "question";
  showScreen("topics");
  if (isInRun) showToast("Saved. The Question tab goes on right here.");
  return refresh();
}

/* ---------- A question ---------- */

export function pick({ question, option }) {
  return change("api/answer", { question_id: Number(question), option: Number(option) });
}

export function dontKnow({ question }) {
  return change("api/answer", { question_id: Number(question), dont_know: true });
}

export async function sendAnswer({ question }) {
  const field = document.getElementById("answer");
  try {
    await change("api/answer", { question_id: Number(question), text: field.value });
  } catch (error) {
    field.focus(); // the text is still there, and can be changed
    throw error;
  }
}

export function undo({ question }) {
  return change("api/undo", { question_id: Number(question) });
}

export function changeGrade({ question, correct }) {
  return change("api/grade", { question_id: Number(question), correct: correct === "true" });
}

export function next({ question }) {
  return change("api/next", { question_id: Number(question) });
}
