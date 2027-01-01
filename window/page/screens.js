// What is on the screen now, and the last replies of the program.

import { esc, focusOn, hideToast, showError, showToast, speak } from "./basics.js";
import { comesBackToday, progressScreen, topicsScreen } from "./home.js";
import { noticeHtml, noticeText, showDownload, withoutNumbers } from "./model.js";
import { sendInOrder } from "./requests.js";
import {
  focusOf, placeOf, shortMessage, spokenText, stepOf, studyScreen,
} from "./study.js";

const main = document.querySelector("main");

// The three objects of api.md are null until the first reply.
export const state = {
  home: null,
  study: null,
  model: null,
  screen: "topics", // or "study" or "progress"
  topicId: null, // the topic that the student has clicked on
};

// Each function returns the HTML of its screen.
const SCREENS = {
  topics: () => noticeHtml(state.model) + topicsScreen(state.home, chosenTopic()),
  study: () => studyScreen(state.study, state.home.topics.find(comesBackToday) ?? chosenTopic()),
  progress: () => progressScreen(state.home),
};

/** The topic on the large card: the one that was clicked on, was used last, or is the first. */
function chosenTopic() {
  const { topics, current_part: currentPart } = state.home;
  return topics.find((topic) => topic.id === state.topicId)
    ?? topics.find((topic) => topic.parts.some((part) => part.id === currentPart))
    ?? topics[0];
}

/* ---------- Requests ---------- */

/** Send a request that is answered with Home, and show the reply. */
export async function updateHome(path, body) {
  state.home = await sendInOrder(path, body);
  state.model = state.home.model;
  draw();
}

/** The same for a request that is answered with Study. */
export async function updateStudy(path, body) {
  const study = await sendInOrder(path, body);
  state.model = study.model;
  // The program does not know that the student looks at a result. So "what is there now?" has
  // another answer, and the result stays until the student goes on.
  const isQuestion = body === undefined;
  if (!(isQuestion && state.study?.stage === "result")) state.study = study;
  draw();
}

/** The same for a request that is answered with Model. */
export async function updateModel(path, body) {
  state.model = await sendInOrder(path, body);
  draw();
  if (state.model.state === "ready") await refresh();
}

/** Ask for everything on this screen. If it has nothing to show yet, it shows an error itself. */
export async function refresh() {
  try {
    await updateHome("api/home");
    if (state.screen === "study") await updateStudy("api/study");
  } catch (error) {
    if (hasContent()) throw error;
    showInMain(`
      <h1>Your ${state.home === null ? "topics" : "question"} cannot be shown</h1>
      <p class="below-title">${esc(error.message)}</p>
      <button id="main-button" class="button" data-do="refresh">Try again</button>`);
  }
}

/* ---------- Asking again ---------- */

let timer;
let isAsking = false; // so there is never more than one such request, also if the program is slow
let hasFailed = false;

/** Ask again after a moment, as long as the coach works or something is wrong with the model. */
function askLater() {
  clearTimeout(timer);
  if (isAsking || state.model === null) return;
  if (state.screen === "study" && state.study?.run?.waiting) {
    timer = setTimeout(ask, 500, updateStudy, "api/study");
  } else if (state.model.state !== "ready") {
    timer = setTimeout(ask, 1000, updateModel, "api/model");
  }
}

async function ask(update, path) {
  isAsking = true;
  try {
    await update(path);
    hasFailed = false;
  } catch (error) {
    if (!hasFailed) showError(error); // once, and not every half second
    hasFailed = true;
  } finally {
    isAsking = false;
    askLater();
  }
}

/* ---------- Drawing ---------- */

export function showScreen(screen) {
  // The student has seen the result, and the next time the screen goes on with what comes then.
  const isLeaving = state.screen === "study" && screen !== "study";
  if (isLeaving && state.study?.stage === "result") state.study = null;
  if (state.screen !== screen) hideToast(); // before draw(), which can bring a new one

  state.screen = screen;
  shownStep = "";
  for (const tab of document.querySelectorAll("nav button")) {
    if (tab.dataset.screen === screen) tab.setAttribute("aria-current", "page");
    else tab.removeAttribute("aria-current");
  }
  draw(); // without a reply to show, the old screen stays until it comes. So nothing flickers
  if (state.home === null) return; // at the start, the header stays in view
  scrollToTop();
}

function scrollToTop() {
  main.scrollTop = 0;
  main.scrollIntoView(); // in a very low window, the whole page scrolls and not only `main`
}

function hasContent() {
  return state.home !== null && (state.screen !== "study" || state.study !== null);
}

function draw() {
  if (hasContent()) {
    if (state.screen === "study") drawStudy();
    else showInMain(SCREENS[state.screen]());
    if (state.screen === "topics") announceModel();
    showDownload(state.model);
  }
  askLater();
}

let drawn = "";

/** Replace what is on the screen. The focus stays on the same button. */
function showInMain(html) {
  // Without a change nothing is replaced. Otherwise a click would be lost if the screen was drawn
  // between pressing the mouse button and letting it go.
  if (html === drawn) return;
  drawn = html;
  const focusedId = document.activeElement.id;
  main.innerHTML = html;
  if (focusedId) focusOn(focusedId);
}

let lastNotice = "";

/** Tell a screen reader what is new about the model on Topics. */
function announceModel() {
  const notice = noticeText(state.model);
  if (withoutNumbers(notice) === withoutNumbers(lastNotice)) return;
  speak(notice || "The coach is ready.");
  lastNotice = notice;
}

/* ---------- The Question screen ---------- */

// What the student has typed, by the id of the question. It is still there after the screen was
// drawn again, and after a look at another screen.
const drafts = {};

main.addEventListener("input", ({ target }) => {
  if (target.id === "answer") drafts[target.dataset.question] = target.value;
});

let shownStep = ""; // see stepOf(). "" while another screen is shown
let lastStudy = null; // what the Question screen has shown last

function drawStudy() {
  const before = lastStudy;
  const now = state.study;
  const isNewPlace = before === null || placeOf(before) !== placeOf(now);
  // Without this, the focus would jump away from the navigation or a button of the header.
  const isFocusHere = document.activeElement === document.body
    || main.contains(document.activeElement);

  showInMain(SCREENS.study());
  lastStudy = now;
  const field = document.getElementById("answer");
  const draft = drafts[field?.dataset.question] ?? "";
  if (field && field.value !== draft) field.value = draft;

  const step = stepOf(now);
  if (step === shownStep) return;
  const isOpened = shownStep === "";
  shownStep = step;
  if (isNewPlace) scrollToTop();
  if (isNewPlace && !isOpened) hideToast(); // showScreen() has done it before the screen was opened
  if (isFocusHere && focusOf(now) !== null) {
    focusOn(focusOf(now));
    // The button below a long answer can be out of view.
    if (!isNewPlace && !isOpened) document.activeElement.scrollIntoView({ block: "nearest" });
  }

  if (before !== null && stepOf(before) === step) return; // it was announced already
  const message = shortMessage(before, now);
  const spoken = spokenText(before, now);
  if (message) showToast(message);
  if (spoken) speak(spoken);
}
