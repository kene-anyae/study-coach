// What all screens need: text that is safe to show, short messages, and the dialog.

import { RequestError } from "./requests.js";

const main = document.querySelector("main");
const dialog = document.querySelector("dialog");
const dialogBody = document.querySelector(".dialog-body");
const dialogError = document.querySelector(".dialog-error");
const toast = document.getElementById("toast");
const spoken = document.getElementById("spoken");

/* ---------- Text ---------- */

const SIGNS = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };

/** Every text from the notes, the model or the student goes through here before it becomes HTML. */
export function esc(text) {
  return text.replace(/[&<>"']/g, (sign) => SIGNS[sign]);
}

/** The HTML for a name from the notes. <bdi> keeps an Arabic name from mixing up our own words. */
export function nameHtml(name) {
  return `<bdi>${esc(name)}</bdi>`;
}

export function plural(count, word) {
  return `${count} ${word}${count === 1 ? "" : "s"}`;
}

/* ---------- Short messages ---------- */

let speakTimer;

/** Let a screen reader read a text. It also reads the same text again. */
export function speak(text) {
  clearTimeout(speakTimer);
  // A moment later. The element may have just moved into the dialog or out of it, and then a
  // screen reader does not know it yet.
  speakTimer = setTimeout(() => spoken.replaceChildren(text), 100);
}

let toastTimer;

/** Show a short message at the bottom. A longer one stays longer. */
export function showToast(text) {
  toast.textContent = text;
  speak(text);
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (toast.textContent = ""), Math.max(3600, text.length * 80));
}

/** Show why a request failed: in the dialog if one is open, otherwise at the bottom. */
export function showError(error) {
  if (!(error instanceof RequestError)) throw error; // a mistake in our own code
  if (dialog.open) {
    dialogError.textContent = error.message;
    speak(error.message);
  } else {
    showToast(error.message);
  }
}

/** Take away the error in the dialog, because the student tries again. */
export function clearError() {
  dialogError.textContent = "";
}

/* ---------- The dialog ---------- */

let focusAfterDialog = ""; // the id of an element

/** Open the dialog, or show something else in the open one. The focus goes to `autofocus`. */
export function openDialog(html) {
  const wasOpen = dialog.open;
  dialogBody.innerHTML = html;
  clearError();
  if (wasOpen) {
    // A screen reader reads the title by itself only when a dialog opens.
    speak(document.getElementById("dialog-title").textContent);
    dialogBody.querySelector("[autofocus]").focus();
    return;
  }
  focusAfterDialog = document.activeElement.id;
  // While a dialog is open, a screen reader does not read anything outside of it.
  dialog.append(spoken);
  dialog.showModal();
}

/** Close the dialog. The focus goes back to the button that opened it, or to `focusId`. */
export function closeDialog(focusId = focusAfterDialog) {
  focusAfterDialog = focusId;
  if (dialog.open) dialog.close();
  else focusOn(focusId); // the student has closed it while the request was running
}

// Also after the Escape key and after a click next to the dialog.
dialog.addEventListener("close", () => {
  document.body.append(spoken);
  focusOn(focusAfterDialog);
});

function focusOn(id) {
  // By its id, because the screen may have been drawn again since then.
  const element = document.getElementById(id) ?? main;
  element.focus({ preventScroll: true });
}
