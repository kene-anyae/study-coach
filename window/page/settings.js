// The settings and their dialog. Each click is saved at once.

import { clearMessages, openDialog, showError } from "./basics.js";
import { state, updateHome, updateStudy } from "./screens.js";
import { THEMES, applyTheme, drawTile } from "./theme.js";

let unsaved = null; // the newest choice, until the program has answered

/** The settings that count now. They are in use before they are saved. */
export function newestSettings() {
  return unsaved ?? state.home.settings;
}

export function openSettings() {
  if (state.home === null) return; // the settings have not arrived yet
  const themes = Object.entries(THEMES).map(([name, { title }]) => `
    <label>
      <input type="radio" name="theme" value="${name}">
      <span class="tile"><canvas data-theme="${name}" aria-hidden="true"></canvas></span>
      ${title}
    </label>`);
  openDialog(`
    <h2 id="dialog-title">Settings</h2>
    <fieldset>
      <legend>Theme</legend>
      <div class="themes">${themes.join("")}</div>
    </fieldset>
    <fieldset>
      <legend>Kind of question</legend>
      ${choice("radio", "kind", "mix", "Mix", "Starts with choices, ends with typed answers")}
      ${choice("radio", "kind", "choice", "Multiple choice",
        "Tap an answer, then see why it is right or wrong")}
      ${choice("radio", "kind", "typed", "Type your answer", "Harder, and it sticks better")}
    </fieldset>
    <fieldset>
      <legend>Questions in a round</legend>
      <div class="three-choices">
        ${[5, 10, 15].map((size) => choice("radio", "size", size, size)).join("")}
      </div>
    </fieldset>
    <fieldset>
      <legend>Extras</legend>
      ${choice("checkbox", "practice", "", "Practice before a round",
        "4 questions that do not count")}
      ${choice("checkbox", "reviews", "", "Bring mastered parts back",
        "After 3 days, then 7, then 21")}
    </fieldset>
    <div class="dialog-buttons">
      <button class="button second" data-do="close" autofocus>Done</button>
    </div>`);
  showSettings();
  for (const input of allInputs()) input.addEventListener("change", save);
  for (const canvas of document.querySelectorAll(".tile canvas")) {
    drawTile(canvas, canvas.dataset.theme);
  }
}

function choice(type, name, value, title, text = "") {
  return `
    <label class="choice">
      <input type="${type}" name="${name}" value="${value}">
      <b>${title}</b>
      ${text ? `<span>${text}</span>` : ""}
    </label>`;
}

/** Return the inputs of the settings. There are none if the dialog is closed or shows notes. */
function allInputs() {
  return document.querySelectorAll("dialog[open] fieldset input");
}

/** Show the settings in the dialog, and the theme on the page. */
function showSettings() {
  const settings = newestSettings();
  for (const input of allInputs()) {
    const value = settings[input.name];
    input.checked = input.type === "checkbox" ? value : input.value === String(value);
  }
  showTheme(settings.theme);
}

function showTheme(name) {
  document.documentElement.dataset.theme = name;
  applyTheme();
}

/** Return the value of the chosen radio button. */
function chosen(name) {
  return document.querySelector(`dialog input[name=${name}]:checked`).value;
}

function isOn(name) {
  return document.querySelector(`dialog input[name=${name}]`).checked;
}

async function save() {
  clearMessages();
  const settings = {
    kind: chosen("kind"),
    size: Number(chosen("size")),
    practice: isOn("practice"),
    reviews: isOn("reviews"),
    theme: chosen("theme"),
  };
  unsaved = settings;
  showTheme(settings.theme);
  try {
    await updateHome("api/settings", settings);
    if (unsaved === settings) unsaved = null;
    // The notes before a round say how many questions it will have.
    if (state.screen === "study") await updateStudy("api/study");
  } catch (error) {
    // A newer click is on its way, with all five settings again.
    if (unsaved !== null && unsaved !== settings) return;
    unsaved = null;
    showSettings(); // what is saved
    showError(error, allInputs().length > 0);
  }
}
