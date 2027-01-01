// The dialogs about notes: adding them, replacing them, and deleting a topic.

import {
  closeDialog, esc, nameHtml, openDialog, plural, showError, showToast, speak,
} from "./basics.js";
import { RequestError, loadSampleNotes, send } from "./requests.js";
import { showScreen, state, updateHome } from "./screens.js";

const TYPING_PAUSE = 500; // milliseconds after the last key until the notes are checked

const NOTHING_FOUND = `<p class="soft">The coach shows here what it found in your notes.</p>`;
const UNREADABLE_FILE = "This file cannot be opened. Close other programs that use it, or paste "
  + "your notes.";

// What stands in the dialog. It stays after closing, so nobody loses long notes with one wrong key.
// `source` is the name of the file, or null for pasted notes.
let draft = { text: "", source: null };

/* ---------- Adding notes ---------- */

export function openNotes() {
  openDialog(`
    <div class="dialog-head">
      <h2 id="dialog-title">Add notes</h2>
      <button class="button second" data-do="close">Close</button>
    </div>
    <p>A line that starts with # is the topic. Lines that start with ## are its parts.</p>
    <input id="file" type="file" accept=".md,.txt,text/plain,text/markdown"
      aria-label="Choose a file" autofocus>
    <label for="notes"><b>Or paste them here</b></label>
    <textarea id="notes" rows="7" spellcheck="false"
      placeholder="# Topic&#10;## First part&#10;- A fact&#10;- Another fact"></textarea>
    <div id="found" class="found">${NOTHING_FOUND}</div>
    <button id="save-notes" class="button" data-do="save-notes" disabled>Add this
      topic</button>`);
  const file = document.getElementById("file");
  const field = document.getElementById("notes");
  field.value = draft.text;

  let typingTimer;
  field.addEventListener("input", () => {
    draft.text = field.value;
    clearTimeout(typingTimer);
    typingTimer = setTimeout(checkNotes, TYPING_PAUSE);
  });
  field.addEventListener("paste", () => {
    if (field.selectionStart > 0 || field.selectionEnd < field.value.length) return;
    // What is pasted over everything are new notes, which do not come from the file any more.
    draft.source = null;
    file.value = "";
  });
  // Without this, the browser does nothing when the same file is chosen again after a correction.
  file.addEventListener("click", () => (file.value = ""));
  file.addEventListener("change", () => readFile(file.files[0], field));
  checkNotes();
}

let lastRequest = 0; // the number of the newest request about the notes in the dialog

/** Put the text of a file into the field. The program reads it, because it also knows UTF-16. */
async function readFile(file, field) {
  const number = ++lastRequest;
  let text;
  try {
    const content = await file.arrayBuffer().catch(() => {
      throw new RequestError("no_file", UNREADABLE_FILE);
    });
    ({ text } = await send("api/notes/read", content));
  } catch (error) {
    if (number === lastRequest) showFound(problemHtml(error), error.message);
    return;
  }
  if (number !== lastRequest) return; // another file was chosen meanwhile
  draft = { text, source: file.name };
  field.value = text;
  checkNotes();
}

/** Show what the program finds in the notes. Nothing is saved. */
async function checkNotes() {
  const number = ++lastRequest;
  const button = document.getElementById("save-notes");
  if (!button) return; // the dialog shows something else by now
  if (draft.text.trim() === "") {
    showFound(NOTHING_FOUND);
    button.disabled = true;
    return;
  }

  let found;
  try {
    found = await send("api/notes/check", draft);
  } catch (error) {
    if (number !== lastRequest) return;
    showFound(problemHtml(error), error.message);
    // After another error, such as a full disk, the same notes can work at the next try.
    button.disabled = error.code === "notes_invalid" || error.code === "too_large";
    return;
  }
  // The reply about an older text can arrive after the one about a newer text.
  if (number !== lastRequest) return;
  const facts = found.parts.reduce((sum, part) => sum + part.facts, 0);
  showFound(
    foundHtml(found),
    `${found.topic}: ${plural(found.parts.length, "part")}, ${plural(facts, "fact")}.`,
  );
  button.disabled = false;
}

/** Show something in the box below the field. `summary` is for a screen reader. */
function showFound(html, summary) {
  const box = document.getElementById("found");
  if (!box) return; // the dialog shows something else by now
  box.innerHTML = html;
  if (summary) speak(summary);
}

function problemHtml(error) {
  return `<p class="problem">${esc(error.message)}</p>`;
}

function foundHtml(found) {
  const { size } = state.home.settings;
  const parts = found.parts.map(
    (part) => `<li>${nameHtml(part.name)}: ${plural(part.facts, "fact")}</li>`,
  );
  const hints = [];
  if (found.parts.some((part) => part.facts < size)) {
    hints.push(`Parts with fewer than ${size} facts get shorter rounds: one question for each `
      + "fact.");
  }
  if (found.has_intro) hints.push("Text before the first ## is not used for questions.");
  return `
    <h3>${nameHtml(found.topic)}</h3>
    <ul class="plain">${parts.join("")}</ul>
    ${hints.map((hint) => `<p class="soft small">${hint}</p>`).join("")}`;
}

/* ---------- Saving ---------- */

let replacement = null; // the notes that wait for the answer to "Replace?", and the topic's id

/** "Add this topic". If there is one with this name already, ask before anything is replaced. */
export async function saveNotes() {
  const notes = { ...draft };
  try {
    await updateHome("api/notes/save", { ...notes, replace: false });
  } catch (error) {
    if (error.code !== "topic_exists") throw error;
    const { replaces } = await send("api/notes/check", notes);
    replacement = { notes, topicId: replaces.topic_id };
    askToReplace(replaces);
    return;
  }
  showSavedTopic(state.home.topics.at(-1), "is added"); // a new topic is always the last one
}

function askToReplace({ name, removed, restarts }) {
  const list = (names) => names.map(nameHtml).join(", ");
  openDialog(`
    <h2 id="dialog-title">Replace the notes for "${nameHtml(name)}"?</h2>
    <p>Parts with the same name keep their progress.</p>
    ${removed.length ? `<p>These parts are not in the new notes. They are removed together with
      their progress: ${list(removed)}.</p>` : ""}
    ${restarts.length ? `<p>An open round starts again, because its notes have changed:
      ${list(restarts)}.</p>` : ""}
    <div class="row">
      <button class="button" data-do="replace-notes">Replace the notes</button>
      <button class="button second" data-do="add-notes" autofocus>Cancel</button>
    </div>`);
}

export async function replaceNotes() {
  const { notes, topicId } = replacement;
  await updateHome("api/notes/save", { ...notes, replace: true });
  const topic = state.home.topics.find((one) => one.id === topicId);
  showSavedTopic(topic, "has its new notes");
}

/** The sample notes of the first start are saved like any other notes. */
export async function addSample() {
  const text = await loadSampleNotes();
  await updateHome("api/notes/save", { text, source: "sample.md", replace: false });
  showSavedTopic(state.home.topics.at(-1), "is added");
}

function showSavedTopic(topic, whatHappened) {
  draft = { text: "", source: null };
  state.topicId = topic.id;
  showScreen("topics");
  closeDialog("main-button");
  showToast(`"${topic.name}" ${whatHappened}.`);
}

/* ---------- Deleting a topic ---------- */

export function askToDelete({ id }) {
  const topic = findTopic(id);
  openDialog(`
    <h2 id="dialog-title">Delete "${nameHtml(topic.name)}"?</h2>
    <p>Its notes, questions and progress are removed from this computer. Your own file is not
      touched.</p>
    <div class="row">
      <button class="button" data-do="delete-topic" data-id="${topic.id}">Delete this topic</button>
      <button class="button second" data-do="close" autofocus>Keep it</button>
    </div>`);
}

export async function deleteTopic({ id }) {
  const { name } = findTopic(id);
  await updateHome("api/topics/delete", { topic_id: Number(id) });
  closeDialog("main-button");
  showToast(`"${name}" is deleted.`);
}

function findTopic(id) {
  return state.home.topics.find((topic) => topic.id === Number(id));
}
