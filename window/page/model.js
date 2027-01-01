// What the page says about Ollama and the model. Each function gets the object `model` of api.md.

import { esc } from "./basics.js";

const GET_OLLAMA = `
  <a id="get-ollama" class="button" href="https://ollama.com/download" target="_blank"
    rel="noopener">Get Ollama</a>`;

const STUCK = {
  title: "The coach found no good question",
  text: "It tried several facts of this part. Short, complete sentences in the notes help.",
};

/** The only button of all states except one, so it keeps the focus when the state changes. */
function button(action, text) {
  return `<button id="model-button" class="button" data-do="${action}">${text}</button>`;
}

function buttonsFor(model) {
  if (model.state === "downloading") return button("stop-download", "Stop the download");
  if (model.state === "trouble") return button("check-model", "Try again");
  if (model.state === "missing") {
    // The program knows a number here if a download was stopped or broke off.
    return button("download-model",
      model.done === null ? "Download 3.3 GB" : "Go on with the download");
  }
  const check = button("check-model", "Check again");
  return model.state === "not_installed" ? GET_OLLAMA + check : check;
}

/** What is wrong, or "" if the model is ready. `isStuck` is about the part that is open. */
export function noticeHtml(model, isStuck = false) {
  const { title, text } = isStuck ? STUCK : model;
  if (title === null) return "";
  const isDownloading = !isStuck && model.state === "downloading";
  return `
    <section class="model-notice" aria-labelledby="model-title">
      <p id="model-title" class="big">${esc(title)}</p>
      ${isDownloading ? `<progress id="download" aria-labelledby="model-title"></progress>` : ""}
      <p>${isDownloading ? `<b id="downloaded"></b> ` : ""}${esc(text)}</p>
      <div class="row">${isStuck ? button("check-model", "Try again") : buttonsFor(model)}</div>
    </section>`;
}

/** The same for a screen reader. */
export function noticeText(model, isStuck = false) {
  const { title, text } = isStuck ? STUCK : model;
  return title === null ? "" : `${title}. ${text}`;
}

/** Ollama's own words can have a number that changes each time, such as how much memory is free. */
export function withoutNumbers(notice) {
  return notice.replace(/\d+/g, "");
}

/**
 * Show how far the download is. These numbers are not in the HTML above, because it would be
 * replaced each second then, and a click in that moment would be lost.
 */
export function showDownload({ done, total }) {
  const bar = document.getElementById("download");
  if (!bar) return;
  const gigabytes = (bytes) => (bytes / 1e9).toFixed(1);
  bar.value = total ? done / total : 0;
  document.getElementById("downloaded").textContent = total
    ? `${gigabytes(done)} of ${gigabytes(total)} GB.`
    : "";
}
