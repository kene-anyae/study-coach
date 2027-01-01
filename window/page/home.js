// The screens Topics and Progress. Each function returns HTML, made from Home of api.md.

import { nameHtml, plural } from "./basics.js";

const PLUS = `
  <svg width="20" height="20" viewBox="0 0 20 20" stroke="currentColor" stroke-width="3"
    stroke-linecap="round" aria-hidden="true"><path d="M10 3v14M3 10h14"/></svg>`;

const FIRST_STEPS = `
  <h1>Study from your own notes</h1>
  <div class="home">
    <div class="card stack">
      <p class="card-head"><span>Start here</span><span>About a minute</span></p>
      <div class="card-body">
        <h2>Add your notes, and the coach asks you about them</h2>
        <ol class="points">
          <li>Pick a file with your notes, or paste them.</li>
          <li>Read the part once, then answer one question at a time.</li>
          <li>Get at least 90 % right, and that part is mastered. It comes back a few days later, so
            you keep it.</li>
        </ol>
        <div class="row">
          <button id="main-button" class="button" data-do="add-notes">Add my notes</button>
          <button id="sample" class="button second" data-do="add-sample">Try it with sample
            notes</button>
        </div>
        <p class="soft small">Everything stays on this computer. No account.</p>
      </div>
    </div>
  </div>`;

/* ---------- Parts ---------- */

/** 0 is "today", 1 is "tomorrow", 3 is "in 3 days". */
export function when(days) {
  if (days === 0) return "today";
  return days === 1 ? "tomorrow" : `in ${days} days`;
}

/** The line next to the name of a part. The first one that fits. */
function statusOf(part) {
  const run = part.open_run;
  if (run) {
    return `${run.type === "practice" ? "Practice" : "Question"} ${run.position + 1} of ${run.size}`;
  }
  if (part.comes_back_in === 0) return "Comes back today";
  if (part.comes_back_in !== null) return `Mastered, back ${when(part.comes_back_in)}`;
  if (part.mastered) return "Mastered";
  if (part.last_total !== null) return `${part.last_right} of ${part.last_total} last time`;
  return "Not started";
}

/** What the main button of a topic says before the name of the part. */
function nextStep(part) {
  if (part.open_run) return "Continue with";
  if (part.comes_back_in === 0) return "Review";
  return part.last_total === null ? "Start" : "Continue with";
}

/** The share of right answers in the last result, from 0 to 1. */
function shareOf(part) {
  return part.last_total === null ? 0 : part.last_right / part.last_total;
}

/** A bar with a line at 90 %. `text` says the same to a screen reader. */
function barHtml(share, text, look = "") {
  return `
    <span class="bar ${look}" role="img" aria-label="${text}">
      <i style="width: ${share * 100}%"></i>
    </span>`;
}

function resultBarHtml(part) {
  const text = part.last_total === null
    ? "No result yet"
    : `Last result: ${part.last_right} of ${part.last_total} right`;
  return barHtml(shareOf(part), text, part.mastered ? "done" : "");
}

/** The open round of a part. Without one, the last result: a practice does not count, and a review
 * belongs to a part that is still mastered. */
function newestBarHtml(part) {
  const run = part.open_run;
  if (run?.type !== "round") return resultBarHtml(part);
  return barHtml(run.right / run.size, `This round: ${run.right} of ${run.size} right so far`);
}

/** "1 of 3 mastered" */
function masteredOf(parts) {
  return `${parts.filter((part) => part.mastered).length} of ${parts.length} mastered`;
}

/* ---------- Topics ---------- */

/** `topic` is the one on the large card. At the first start there is none. */
export function topicsScreen(home, topic) {
  if (!topic) return FIRST_STEPS;
  const due = home.topics.filter(comesBackToday).length;
  return `
    <h1>What do you want to study?</h1>
    <div class="home">
      ${topicCard(topic)}
      <section class="topics" aria-labelledby="all-topics">
        <h2 id="all-topics" class="h3">
          ${due ? `${plural(due, "topic")} to review today` : "Your topics"}
        </h2>
        <ul class="topics plain">
          ${home.topics.map((one) => `<li>${topicButton(one, one === topic)}</li>`).join("")}
        </ul>
        <div class="stays">
          <button id="add-notes" class="add-notes" data-do="add-notes">${PLUS}Add notes</button>
        </div>
      </section>
    </div>`;
}

export function comesBackToday(topic) {
  return topic.parts.some((part) => part.comes_back_in === 0);
}

function topicCard(topic) {
  const parts = topic.parts.map((part) => `
    <li>
      <button id="part-${part.id}" class="part" data-do="open-part" data-id="${part.id}">
        <b>${nameHtml(part.name)}</b>
        <span class="small soft">${statusOf(part)}</span>
        ${newestBarHtml(part)}
      </button>
    </li>`);
  return `
    <section class="card stack" aria-labelledby="topic-name">
      <p class="card-head">
        <span>${masteredOf(topic.parts)}</span><span>${nameHtml(topic.source)}</span>
      </p>
      <div class="card-body">
        <h2 id="topic-name">${nameHtml(topic.name)}</h2>
        <ul class="plain">${parts.join("")}</ul>
        ${mainButton(topic)}
        <p><button id="delete-topic" class="link small" data-do="ask-to-delete"
          data-id="${topic.id}">Delete this topic</button></p>
      </div>
    </section>`;
}

function mainButton(topic) {
  const part = topic.parts.find((one) => one.id === topic.next_part);
  if (part) {
    return `
      <div class="stays">
        <button id="main-button" class="button" data-do="open-part" data-id="${part.id}">
          <span>${nextStep(part)} ${nameHtml(part.name)}</span>
        </button>
      </div>`;
  }
  const days = topic.parts.map((one) => one.comes_back_in).filter((day) => day !== null);
  const first = days.length ? ` The first one comes back ${when(Math.min(...days))}.` : "";
  return `<p>All parts are mastered.${first}</p>`;
}

function topicButton(topic, isChosen) {
  return `
    <button id="topic-${topic.id}" class="topic" aria-pressed="${isChosen}" data-do="choose-topic"
      data-id="${topic.id}">
      <b>${nameHtml(topic.name)}</b>
      ${comesBackToday(topic) ? `<span class="pill">Review</span>` : "<span></span>"}
      <span class="soft small">${masteredOf(topic.parts)}</span>
    </button>`;
}

/* ---------- Progress ---------- */

export function progressScreen(home) {
  if (home.topics.length === 0) {
    return `
      <h1>Your progress</h1>
      <p class="below-title soft">Nothing here yet. It fills up after your first round.</p>`;
  }

  // Each part also needs the name of its topic here.
  const parts = home.topics.flatMap(
    (topic) => topic.parts.map((part) => ({ ...part, topic: topic.name })),
  );
  const mastered = parts.filter((part) => part.mastered).length;
  return `
    <h1>${mastered} of ${parts.length} parts mastered</h1>
    <div class="progress">
      <section class="card stack one" aria-label="All topics">
        <p class="card-head"><span>All topics</span><span>Line: 90 % needed</span></p>
        <div class="card-body">${home.topics.map(topicResults).join("")}</div>
      </section>
      <div class="topics">${weakestHtml(parts)}${comingBackHtml(parts, home.settings)}</div>
    </div>`;
}

function topicResults(topic) {
  const rows = topic.parts.map((part) => `
    <li class="part">
      <span>${nameHtml(part.name)}</span>
      <b>${part.last_total === null ? "New" : `${part.last_right} of ${part.last_total}`}</b>
      ${resultBarHtml(part)}
    </li>`);
  return `<div><h2 class="h3">${nameHtml(topic.name)}</h2><ul class="plain">${rows.join("")}</ul></div>`;
}

function weakestHtml(parts) {
  const weak = parts.filter((part) => !part.mastered && part.last_total !== null);
  if (weak.length === 0) return "";
  weak.sort((one, two) => shareOf(one) - shareOf(two));
  const right = (part) => `<span>${part.last_right} of ${part.last_total}</span>`;
  return `<h2 class="h3">Weakest now</h2>${partButtons(weak, right)}`;
}

function comingBackHtml(parts, settings) {
  if (!settings.reviews) {
    return `<p class="soft">Reviews are off. You can turn them on in the settings.</p>`;
  }
  const back = parts.filter((part) => part.comes_back_in !== null);
  back.sort((one, two) => one.comes_back_in - two.comes_back_in);
  const day = ({ comes_back_in: days }) => days === 0
    ? `<span class="pill">Today</span>`
    : `<span>${when(days)}</span>`;
  const list = back.length ? partButtons(back, day) : `<p class="soft">Nothing yet.</p>`;
  return `<h2 class="h3">Coming back</h2>${list}`;
}

/** A list of parts to click on. `makeRight(part)` returns what stands on the right side. */
function partButtons(parts, makeRight) {
  const rows = parts.map((part) => `
    <li>
      <button id="part-${part.id}" class="topic" data-do="open-part" data-id="${part.id}">
        <b>${nameHtml(part.name)}</b>
        ${makeRight(part)}
        <span class="soft small">${nameHtml(part.topic)}</span>
      </button>
    </li>`);
  return `<ul class="topics plain">${rows.join("")}</ul>`;
}
