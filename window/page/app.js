// The start of the page: what each button does, the keys, and the events of the window.

import {
  clearMessages, closeDialog, isSecondClick, showError, showToast, watchDialog,
} from "./basics.js";
import {
  addSample, askToDelete, deleteTopic, openNotes, replaceNotes, saveNotes,
} from "./notes.js";
import {
  changeGrade, dontKnow, next, openPart, pick, readAgain, sendAnswer, startRun, stop, undo,
} from "./run.js";
import { refresh, showScreen, state, updateModel } from "./screens.js";
import { openSettings } from "./settings.js";
import { applyTheme } from "./theme.js";

/* ---------- Buttons ---------- */

// What a button does, by its data-do. The function gets all data- attributes of the button: with
// data-id="3", `id` is "3". If it sends a request, it also needs isStillShown() from watchDialog().
const ACTIONS = {
  "show-screen": ({ screen }) => {
    showScreen(screen);
    return refresh();
  },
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
  refresh,

  // A run
  "read-again": readAgain,
  "start-run": startRun,
  pick,
  "dont-know": dontKnow,
  "send-answer": sendAnswer,
  undo,
  "change-grade": changeGrade,
  next,
  stop,

  // The model
  "check-model": checkModel,
  "download-model": () => updateModel("api/model/download", {}),
  "stop-download": () => updateModel("api/model/stop", {}),
};

function chooseTopic({ id }) {
  state.topicId = Number(id);
  showScreen("topics"); // on a narrow window the card of the topic is far above the list
}

function checkModel() {
  showToast("Trying again."); // what is wrong can stay the same, and then nothing else changes
  return updateModel("api/model/check", {});
}

document.addEventListener("click", async (event) => {
  // The second click of a double click does nothing. It can hit something that the first one has
  // just brought up, such as "Delete this topic", and nobody has read the question yet.
  if (event.detail > 1) event.preventDefault(); // nor what the browser does, as with a checkbox
  const button = event.target.closest("[data-do]");
  if (!button || button.ariaDisabled === "true" || isSecondClick(event)) return;
  clearMessages();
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

/* ---------- Keys ---------- */

document.addEventListener("keydown", (event) => {
  const { key, repeat, target } = event;
  if (key === "Enter") {
    const isAnswer = target.id === "answer" && !event.shiftKey && !event.isComposing;
    // A key that is held down counts once. Otherwise a long Enter would open a question and
    // answer it. In a field, it can make many empty lines.
    if (isAnswer || (repeat && !target.matches("textarea"))) event.preventDefault();
    if (isAnswer && !repeat) document.getElementById("main-button").click();
    return;
  }
  if (repeat || event.ctrlKey || event.altKey || event.metaKey) return;
  if (document.querySelector("dialog[open]")) return;
  const number = Math.max("1234".indexOf(key), "abcd".indexOf(key.toLowerCase()));
  const option = document.getElementById(`option-${number}`);
  if (!option) return; // there is no choice, or it has an answer already
  option.focus({ preventScroll: true }); // so it goes on to "Next question", as after a click
  option.click();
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
window.addEventListener("focus", () => refresh().catch(showError));

/* ---------- Start ---------- */

applyTheme();
showScreen("topics");
refresh();
