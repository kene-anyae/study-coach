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

/**
 * Every text from the notes, the model or the student goes through here before it becomes HTML. Its
 * element has dir="auto", so an Arabic text begins at the right and ends with its full stop.
 */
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
let toSpeak = [];

/**
 * Let a screen reader read a text. It also reads the same text again. Texts that come at almost the
 * same time are read one after the other.
 */
export function speak(text) {
  toSpeak.push(text);
  clearTimeout(speakTimer);
  // A moment later. The element may have just moved into the dialog or out of it, and then a
  // screen reader does not know it yet.
  speakTimer = setTimeout(() => {
    spoken.replaceChildren(toSpeak.join(" "));
    toSpeak = [];
  }, 100);
}

let toastTimer;

/** Show a short message at the bottom. A longer one stays longer. */
export function showToast(text) {
  toast.textContent = text;
  toast.hidePopover(); // what is shown last lies above everything else
  toast.showPopover();
  speak(text);
  clearTimeout(toastTimer);
  toastTimer = setTimeout(hideToast, Math.max(3600, text.length * 80));
}

/** Take the short message away, because it is about something that is not on the screen any more. */
export function hideToast() {
  toast.hidePopover();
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

/* ---------- Impatient clicks ---------- */

let lastClick = { x: 0, y: 0, time: -Infinity };

// On `window`, so it comes after everything else that reacts to the same click.
window.addEventListener("click", ({ detail, clientX, clientY, timeStamp }) => {
  // 0: with a key, such as Enter on a button
  if (detail > 0) lastClick = { x: clientX, y: clientY, time: timeStamp };
});

/**
 * Say if this is the second click of a double click. The browser counts them in `event.detail`, but
 * if the mouse moves 3 pixels in between, it takes them for two single clicks.
 */
export function isSecondClick(event) {
  if (event.detail !== 1) return event.detail > 1;
  const way = Math.hypot(event.clientX - lastClick.x, event.clientY - lastClick.y);
  return way < 20 && event.timeStamp - lastClick.time < 500;
}

/* ---------- The dialog ---------- */

let focusAfterDialog = ""; // the id of an element
let openedFrom = null; // the element that had the focus before

/** Open the dialog, or show something else in the open one. The focus goes to `autofocus`. */
export function openDialog(html) {
  const wasOpen = dialog.open;
  dialogBody.innerHTML = html;
  clearError();
  if (wasOpen) {
    // A screen reader reads the title by itself only when a dialog opens.
    speak(document.getElementById("dialog-title").textContent);
    dialogBody.querySelector("[autofocus]").focus();
  } else {
    openedFrom = document.activeElement;
    focusAfterDialog = openedFrom.id;
    // While a dialog is open, a screen reader does not read anything outside of it.
    dialog.append(spoken);
    dialog.showModal();
  }
  dialogBody.scrollTop = 0; // the focus can be on a button at the end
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
  if (dialog.open) return; // the browser tells it a moment later. By then, another one can be open
  dialogBody.replaceChildren(); // so a late reply finds nothing here that it could change
  document.body.append(spoken);
  // The browser has put the focus back at once, if the element is still there. If it is on another
  // one by now, the student has gone on already, and the next Enter is meant for that one.
  const focused = document.activeElement;
  const hasGoneOn = ![openedFrom, document.body].includes(focused) && !dialog.contains(focused);
  if (!hasGoneOn) focusOn(focusAfterDialog);
});

// A click next to the dialog closes it. The second click of a double click does not, because the
// first one may have opened it. The browser's own closedby="any" makes no difference there.
dialog.addEventListener("mousedown", (event) => {
  if (event.target === dialog && !isSecondClick(event)) closeDialog();
});

/** Put the focus on the element with this id, or on the main button if it is gone. */
export function focusOn(id) {
  const element = document.getElementById(id) ?? document.getElementById("main-button") ?? main;
  element.focus({ preventScroll: true });
}
