// The Question screen. The functions return HTML or text, made from Study of api.md.

import { esc, nameHtml, plural } from "./basics.js";
import { when } from "./home.js";
import { noticeHtml, noticeText, withoutNumbers } from "./model.js";

const RUN_NAMES = { practice: "Practice", round: "Question", review: "Review" };

const WAITING = {
  question: "The coach is writing your question. The first one can take a minute.",
  grade: "The coach is reading your answer.",
};

const STOP = `<button id="stop" class="link" data-do="stop">Stop</button>`;

/** `topic` is the one to go on with if nothing is open. Without any notes there is none. */
export function studyScreen(study, topic) {
  const stages = { notes: notesHtml, question: questionHtml, result: resultHtml };
  const html = study.stage === "none" ? nothingOpenHtml(topic) : stages[study.stage](study);
  return `<div class="study">${html}</div>`;
}

function nothingOpenHtml(topic) {
  const part = topic?.parts.find((one) => one.id === topic.next_part);
  if (!part) {
    return `
      <h1>No question open</h1>
      <p class="below-title soft">Add notes first, or pick a topic.</p>
      <button id="main-button" class="button yellow" data-do="show-screen"
        data-screen="topics">To your topics</button>`;
  }
  return `
    <h1>No question open</h1>
    <p class="below-title soft">The coach would go on with ${nameHtml(part.name)} in
      ${nameHtml(topic.name)}.</p>
    <button id="main-button" class="button yellow" data-do="open-part" data-id="${part.id}">Go
      on</button>`;
}

/** The card of a part. `right` stands at its top right, and up to two cards lie behind it. */
function cardHtml(part, right, cardsBehind, body) {
  const look = ["none", "one"][cardsBehind] ?? "";
  return `
    <section class="card stack ${look}" aria-labelledby="part-name">
      <div class="card-head">
        <h1 id="part-name">${nameHtml(part.name)}</h1><span>${right}</span>
      </div>
      <div class="card-body">${body}</div>
    </section>`;
}

/* ---------- Notes before a round ---------- */

function notesHtml({ part, notes }) {
  const { blocks, missed, practice, size, needed } = notes;
  const isAgain = missed.length > 0;
  const startRound = (look, text) => `
    <button id="${look ? "start-round" : "main-button"}" class="button ${look}" data-do="start-run"
      data-part="${part.id}" data-type="round">${text}</button>`;
  const startPractice = `
    <button id="main-button" class="button" data-do="start-run" data-part="${part.id}"
      data-type="practice">Practice first</button>`;
  return `
    <div class="run-head">${STOP}</div>
    ${cardHtml(part, nameHtml(part.topic), 1, `
      ${isAgain ? `<h2>What went wrong</h2>${missedHtml(missed, true)}` : ""}
      <h2>Your notes</h2>
      ${blocksHtml(blocks)}
      <div class="row">
        ${practice
          ? startPractice + startRound("second", "Start the round")
          : startRound("", isAgain ? "Start a fresh round" : "Start the round")}
      </div>
      <p class="soft small">${practice ? "Practice is 4 questions and does not count. " : ""}The
        round has ${plural(size, "question")}. ${needed} right means mastered.</p>`)}`;
}

/** The notes of a part, in the blocks that the program has found. */
function blocksHtml(blocks) {
  const tags = { item: "li", text: "p", heading: "h3", table: "pre", code: "pre" };
  let html = "";
  let isInList = false;
  for (const { kind, text } of blocks) {
    const isItem = kind === "item";
    if (isItem && !isInList) html += `<ul class="points">`;
    if (!isItem && isInList) html += "</ul>";
    isInList = isItem;
    html += `<${tags[kind]} dir="auto">${esc(text)}</${tags[kind]}>`;
  }
  return isInList ? `${html}</ul>` : html;
}

/** The questions with a wrong answer. `isExplained`: also what the student has answered, and why
 * that was not right. */
function missedHtml(missed, isExplained = false) {
  const rows = missed.map(({
    question, given, why, answer, sentence, same_text: isSameText,
  }) => {
    const right = `<mark dir="auto">${esc(isSameText ? sentence : answer)}</mark>`;
    return `
      <li>
        <p dir="auto">${esc(question)}</p>
        ${isExplained && given !== null ? `
          <p class="given"><b>Your answer:</b> <bdi>${esc(given)}</bdi></p>
          ${why === null ? "" : `<p class="small" dir="auto">${esc(why)}</p>`}
          <p><b>Right answer:</b> ${right}</p>` : `<p dir="auto">${right}</p>`}
        ${isSameText ? "" : `<p class="soft" dir="auto">${esc(sentence)}</p>`}
      </li>`;
  });
  return `<ul class="missed">${rows.join("")}</ul>`;
}

/* ---------- A question ---------- */

function questionHtml({ part, model, run }) {
  const { type, size, position, waiting, stuck, question } = run;
  const place = `${RUN_NAMES[type]} ${position + 1} of ${size}`;
  const label = type === "practice" ? `${place}, does not count` : place;
  const wait = waiting ? noticeHtml(model, stuck) || waitingHtml(waiting) : "";
  return `
    <div class="run-head">${STOP}${marksHtml(run, place)}</div>
    ${cardHtml(part, label, size - position - 1, `
      ${question ? `
        <h2 id="question" class="question" dir="auto" tabindex="-1">${esc(question.text)}</h2>
        ${question.kind === "choice" ? choiceHtml(question, run) : typedHtml(question, run)}` : ""}
      ${wait}`)}`;
}

function waitingHtml(waiting) {
  return `<p class="waiting"><i></i><span>${WAITING[waiting]}</span></p>`;
}

function marksHtml({ marks, position }, place) {
  const count = (mark) => marks.filter((one) => one === mark).length;
  const fields = marks.map(
    (mark, number) => `<i class="${mark ?? ""} ${number === position ? "now" : ""}"></i>`,
  );
  return `
    <div class="marks" role="img"
      aria-label="${place}, ${count("right")} right, ${count("wrong")} wrong">${fields.join("")}
    </div>`;
}

function choiceHtml(question, run) {
  const options = question.options.map((_, number) => `<li>${optionHtml(question, number)}</li>`);
  const list = `<ul class="options">${options.join("")}</ul>`;
  if (question.state === "open") return `${list}<div class="row">${dontKnowButton(question)}</div>`;
  const proof = question.dont_know ? verdictHtml(question) : proofHtml(question);
  return `
    ${list}
    ${question.same_text ? "" : proof}
    <div class="row">
      ${nextButton(question, run)}
      <button id="misclick" class="link" data-do="undo" data-question="${question.id}">That was a
        misclick</button>
    </div>`;
}

function optionHtml(question, number) {
  const option = esc(question.options[number]);
  const text = `<b dir="auto">${option}</b>`;
  const letter = `<span class="letter">${"ABCD"[number]}</span>`;
  if (question.state === "open") {
    return `
      <button id="option-${number}" class="option" data-do="pick" data-question="${question.id}"
        data-option="${number}">${letter}${text}</button>`;
  }
  if (number === question.right_option) {
    return `
      <div class="option right">
        <span class="letter" role="img" aria-label="Right">✓</span>${question.same_text
          ? `<span dir="auto"><b>${option}</b><small>From your notes</small></span>`
          : text}
      </div>`;
  }
  if (number === question.picked) {
    const reason = `<small dir="auto">${esc(question.reason)}</small>`;
    return `
      <div class="option wrong">
        <span class="letter" role="img" aria-label="Wrong">✕</span>
        <span dir="auto"><b>${option}</b> (your answer)${reason}</span>
      </div>`;
  }
  return `<div class="option">${letter}${text}</div>`;
}

function typedHtml(question, run) {
  const written = question.written === null
    ? ""
    : `<p class="written" dir="auto">${esc(question.written)}</p>`;
  if (question.state === "grading") return written;
  if (question.state === "graded") {
    return `
      ${written}
      ${verdictHtml(question)}
      <div class="row">${nextButton(question, run)}${changeGradeButton(question)}</div>`;
  }
  return `
    <label for="answer" class="soft">Answer in your own words</label>
    <textarea id="answer" rows="3" dir="auto" autocomplete="off" spellcheck="false"
      aria-describedby="question" data-question="${question.id}"></textarea>
    <div class="row">
      <button id="main-button" class="button" data-do="send-answer"
        data-question="${question.id}">Check my answer</button>
      ${dontKnowButton(question)}
    </div>`;
}

/** The grade of a typed answer, or the answer for somebody who does not know it. */
function verdictHtml(question) {
  const title = question.correct ? "Correct" : "Not correct";
  const answer = question.correct || question.same_text
    ? ""
    : `<p dir="auto"><b>${esc(question.answer)}</b></p>`;
  return `
    <div class="verdict ${question.correct ? "right" : ""}">
      <h3>${question.dont_know ? "Here is the answer" : title}</h3>
      ${answer}
      ${proofHtml(question)}
      ${question.feedback ? `<p class="small" dir="auto">${esc(question.feedback)}</p>` : ""}
    </div>`;
}

function proofHtml({ sentence }) {
  return `
    <div class="proof">
      <h3 class="small">From your notes</h3>
      <p dir="auto">${esc(sentence)}</p>
    </div>`;
}

function dontKnowButton({ id }) {
  return `<button id="dont-know" class="link" data-do="dont-know" data-question="${id}">I don't
    know</button>`;
}

function changeGradeButton({ id, correct, dont_know: dontKnow }) {
  if (dontKnow) return "";
  return `
    <button id="change-grade" class="link" data-do="change-grade" data-question="${id}"
      data-correct="${!correct}">${correct
        ? "Count it as wrong"
        : "I was right, change the grade"}</button>`;
}

function nextButton({ id }, { type, size, position }) {
  const last = type === "practice" ? "Start the round" : "See the result";
  return `
    <button id="main-button" class="button" data-do="next" data-question="${id}">${
      position + 1 < size ? "Next question" : last}</button>`;
}

/* ---------- The result ---------- */

function resultHtml({ part, result }) {
  const { right, size, passed, missed, next_part: nextPart } = result;
  const { title, text } = resultWords(result);
  const score = `${right} of ${size}`;
  const these = missed.length === 1 ? "this one" : `these ${missed.length}`;
  const toTopics = (id, look, words) => `
    <button id="${id}" class="button ${look}" data-do="show-screen"
      data-screen="topics">${words}</button>`;
  const nextStep = nextPart
    ? `<button id="main-button" class="button" data-do="open-part"
        data-id="${nextPart.id}"><span>Next: ${nameHtml(nextPart.name)}</span></button>
      ${toTopics("to-topics", "second", "Back to topics")}`
    : toTopics("main-button", "", "Back to topics");
  return cardHtml(part, nameHtml(part.topic), passed ? 2 : 1, `
    <div class="score">
      <p class="big">${passed ? `<mark>${score}</mark>` : score}</p>
      <h2>${title}</h2>
      <p>${text}</p>
    </div>
    ${missed.length ? `
      <h3>${passed ? "One to remember" : `Go over ${these}`}</h3>
      ${missedHtml(missed)}` : ""}
    <div class="stays row">
      ${passed
        ? nextStep
        : `<button id="main-button" class="button" data-do="read-again"
            data-part="${part.id}">Explain and try again</button>
          ${toTopics("to-topics", "second", "Later")}`}
    </div>`);
}

function resultWords({ type, needed, passed, comes_back_in: days }) {
  const isReview = type === "review";
  if (passed) {
    return {
      title: isReview ? "You still know it" : "Mastered",
      text: days === null
        ? "You will not be asked again, because reviews are off."
        : `It comes back ${when(days)}, with 4 questions.`,
    };
  }
  if (isReview) {
    return {
      title: "Some of it is gone",
      text: "This part goes back to learning. One good round, and it is mastered again.",
    };
  }
  return {
    title: "Not yet",
    text: `You need ${needed}. The next round starts from zero and asks in other words, so this `
      + "one does not hold you back.",
  };
}

/* ---------- What has changed ---------- */

/** The place in the notes, the run or the result. At a new one, the screen begins at its top. */
export function placeOf({ stage, part, run }) {
  return [stage, part?.id, run?.type, run?.position].join(" ");
}

/** What the student can do at this place, and what the coach does. It is the same after nothing
 * has happened, so nothing is announced twice. */
export function stepOf(study) {
  const question = study.run?.question;
  return [
    placeOf(study), withoutNumbers(waitingText(study)), question?.id, question?.state,
    question?.correct,
  ].join(" ");
}

/** What the student is told while the coach works: what it does, or why it cannot. */
function waitingText({ run, model }) {
  return run?.waiting ? noticeText(model, run.stuck) || WAITING[run.waiting] : "";
}

/** The id of the element that gets the focus at a new step. null: none that is new. */
export function focusOf({ run }) {
  if (run?.waiting) return null;
  if (run?.question.state !== "open") return "main-button";
  return run.question.kind === "choice" ? "question" : "answer";
}

/**
 * What a screen reader says when the screen changes from `before` to `now`. It reads a question
 * by itself, because the question or its field gets the focus.
 */
export function spokenText(before, now) {
  const { run, result } = now;
  if (result) {
    const { title, text } = resultWords(result);
    return `${result.right} of ${result.size}. ${title}. ${text}`;
  }
  if (!run) return "";
  if (run.waiting) return waitingText(now);
  const { state, correct, answer, dont_know: dontKnow } = run.question;
  if (state === "graded") {
    if (correct) return "Correct.";
    return `${dontKnow ? "" : "Not correct. "}The right answer is: ${answer}`;
  }
  return before?.run?.waiting === "question" ? "The question is ready." : "";
}

/** A short message about what has changed from `before` to `now`, or "". */
export function shortMessage(before, now) {
  const [old, run] = [before?.run, now.run];
  if (!old || !run || before.part.id !== now.part.id) return "";
  if (old.type === "practice" && run.type === "round") return "Now it counts.";
  const isTakenBack = old.question?.state === "graded" && run.question?.state === "open"
    && old.question.id === run.question.id;
  return isTakenBack ? "Taken back. Answer again." : "";
}
