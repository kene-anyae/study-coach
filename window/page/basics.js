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

/**
 * Show a short message at the bottom. A longer one stays longer. A screen reader can say more,
 * because a second speak() would replace the first one.
 */
export function showToast(text, spokenText = text) {
  toast.textContent = text;
  toast.hidePopover(); // what is shown last lies above everything else
  toast.showPopover();
  speak(spokenText);
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => toast.hidePopover(), Math.max(3600, text.length * 80));
}

/** Show why a request failed: in the dialog if it came from there, otherwise at the bottom. */
export function showError(error, isFromDialog = false) {
  if (!(error instanceof RequestError)) throw error; // a mistake in our own code
  if (isFromDialog) {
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

/**
 * Return a function that says if the dialog is open and still shows the same as now. A reply can
 * come late: then the student has closed the dialog, or it shows something else.
 */
export function watchDialog() {
  const content = dialogBody.firstElementChild;
  return () => dialog.open && dialogBody.firstElementChild === content;
}

/** Close the dialog. The focus goes back to the button that opened it, or to `focusId`. */
export function closeDialog(focusId = focusAfterDialog) {
  focusAfterDialog = focusId;
  dialog.close();
}

// Also after the Escape key.
dialog.addEventListener("close", () => {
  dialogBody.replaceChildren(); // so a late reply finds nothing here that it could change
  document.body.append(spoken);
  focusOn(focusAfterDialog);
});

// A click next to the dialog closes it. The second click of a double click does not, because the
// first one may have opened it. The browser's own closedby="any" makes no difference there.
dialog.addEventListener("mousedown", (event) => {
  if (event.target === dialog && event.detail === 1) closeDialog();
});

/** Put the focus on the element with this id, or on the main button if it is gone. */
export function focusOn(id) {
  const element = document.getElementById(id) ?? document.getElementById("main-button") ?? main;
  element.focus({ preventScroll: true });
}
