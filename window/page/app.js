// The start of the page: what each button does, the keys, and the events of the window.

import {
  clearError, closeDialog, esc, showError, showToast, watchDialog,
} from "./basics.js";
import { when } from "./home.js";
import {
  addSample, askToDelete, deleteTopic, openNotes, replaceNotes, saveNotes,
} from "./notes.js";
import { showInMain, showScreen, state, updateHome } from "./screens.js";
import { openSettings } from "./settings.js";
import { applyTheme } from "./theme.js";

const main = document.querySelector("main");

/* ---------- Buttons ---------- */

// What a button does, by its data-do. The function gets all data- attributes of the button: with
// data-id="3", `id` is "3". If it sends a request, it also needs isStillShown() from watchDialog().
const ACTIONS = {
  "show-screen": ({ screen }) => showScreen(screen),
  "choose-topic": chooseTopic,
  "open-part": openPart,
  "add-notes": openNotes,
  "add-sample": addSample,
  "save-notes": saveNotes,
  "replace-notes": replaceNotes,
  "ask-to-delete": askToDelete,
  "delete-topic": deleteTopic,
  settings: openSettings,
  close: () => closeDialog(),
  start,
};

function chooseTopic({ id }) {
  state.topicId = Number(id);
  showScreen("topics"); // on a narrow window the card of the topic is far above the list
}

function openPart({ id }) {
  const isWanted = (part) => part.id === Number(id);
  const topic = state.home.topics.find((one) => one.parts.some(isWanted));
  const part = topic.parts.find(isWanted);
  if (part.mastered && part.comes_back_in !== 0 && !part.open_run) {
    const isComing = part.comes_back_in !== null;
    showToast(isComing
      ? `${part.name} is mastered and comes back ${when(part.comes_back_in)}.`
      : `${part.name} is mastered.`);
    return;
  }
  state.topicId = topic.id;
  showScreen("study");
  main.focus();
}

document.addEventListener("click", async (event) => {
  // The second click of a double click does nothing. It can hit something that the first one has
  // just brought up, such as "Delete this topic", and nobody has read the question yet.
  if (event.detail > 1) {
    event.preventDefault(); // also nothing of what the browser does, such as choosing a file
    return;
  }
  const button = event.target.closest("[data-do]");
  if (!button || button.ariaDisabled === "true") return;
  clearError();
  const isStillShown = watchDialog();
  // Off while the request runs. With `disabled` instead, the button would lose the focus.
  button.ariaDisabled = "true";
  try {
    await ACTIONS[button.dataset.do](button.dataset, isStillShown);
  } catch (error) {
    showError(error, isStillShown());
  } finally {
    button.ariaDisabled = null;
  }
});

// A key that is held down counts once. Otherwise a long Enter would open a question and answer it.
document.addEventListener("keydown", (event) => {
  const isTyping = event.target.matches("textarea");
  if (event.repeat && event.key === "Enter" && !isTyping) event.preventDefault();
});

/* ---------- The window ---------- */

// A file that is dropped on the window would open there and replace the page.
for (const event of ["dragover", "drop"]) {
  document.addEventListener(event, (e) => e.preventDefault());
}

let resizeTimer;
window.addEventListener("resize", () => {
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(applyTheme, 200);
});

// It can be another day since the window was used last, and then other parts come back.
window.addEventListener("focus", () => updateHome("api/home").catch(showError));

/* ---------- Start ---------- */

async function start() {
  try {
    await updateHome("api/home");
  } catch (error) {
    showInMain(`
      <h1>Your topics cannot be shown</h1>
      <p class="below-title">${esc(error.message)}</p>
      <button id="main-button" class="button" data-do="start">Try again</button>`);
  }
}

applyTheme();
showScreen("topics");
start();
