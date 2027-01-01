// What is on the screen now, and the last Home that came from the program.

import { focusOn } from "./basics.js";
import { progressScreen, topicsScreen } from "./home.js";
import { sendInOrder } from "./requests.js";

const main = document.querySelector("main");

export const state = {
  home: null, // null until the first reply
  screen: "topics", // or "study" or "progress"
  topicId: null, // the topic that the student has clicked on
};

// Each function returns the HTML of its screen.
const SCREENS = {
  topics: () => topicsScreen(state.home, chosenTopic()),
  study: () => NO_QUESTION,
  progress: () => progressScreen(state.home),
};

const NO_QUESTION = `
  <div class="study">
    <h1>No question open</h1>
    <p class="below-title soft">Add notes first, or pick a topic.</p>
    <button id="main-button" class="button yellow" data-do="show-screen" data-screen="topics">To
      your topics</button>
  </div>`;

/** The topic on the large card: the one that was clicked on, was used last, or is the first. */
function chosenTopic() {
  const { topics, current_part: currentPart } = state.home;
  return topics.find((topic) => topic.id === state.topicId)
    ?? topics.find((topic) => topic.parts.some((part) => part.id === currentPart))
    ?? topics[0];
}

/** Send a request that is answered with Home, and show the reply. */
export async function updateHome(path, body) {
  state.home = await sendInOrder(path, body);
  showInMain(SCREENS[state.screen]());
}

export function showScreen(screen) {
  state.screen = screen;
  for (const tab of document.querySelectorAll("nav button")) {
    if (tab.dataset.screen === screen) tab.setAttribute("aria-current", "page");
    else tab.removeAttribute("aria-current");
  }
  if (state.home === null) return; // at the start, the topics have not arrived yet
  showInMain(SCREENS[screen]());
  main.scrollTop = 0;
  main.scrollIntoView(); // in a very low window, the whole page scrolls and not only `main`
}

let drawn = "";

/** Replace what is on the screen. The focus stays on the same button. */
export function showInMain(html) {
  // Without a change nothing is replaced. Otherwise a click would be lost if the screen was drawn
  // between pressing the mouse button and letting it go.
  if (html === drawn) return;
  drawn = html;
  const focusedId = document.activeElement.id;
  main.innerHTML = html;
  if (focusedId) focusOn(focusedId);
}
