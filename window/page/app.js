// The screens. So far each one is only its title, inside the frame of header and navigation.

import { applyTheme } from "./theme.js";

const TITLES = {
  topics: "What do you want to study?",
  study: "No question open",
  progress: "Your progress",
};

const title = document.querySelector("main h1");
const tabs = document.querySelectorAll("nav button");

function show(screen) {
  title.textContent = TITLES[screen];
  for (const tab of tabs) {
    if (tab.dataset.screen === screen) tab.setAttribute("aria-current", "page");
    else tab.removeAttribute("aria-current");
  }
}

for (const tab of tabs) tab.addEventListener("click", () => show(tab.dataset.screen));

// A file that is dropped on the window would open there and replace the page.
for (const event of ["dragover", "drop"]) {
  document.addEventListener(event, (e) => e.preventDefault());
}

let resizeTimer;
window.addEventListener("resize", () => {
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(applyTheme, 200);
});

applyTheme();
show("topics");
