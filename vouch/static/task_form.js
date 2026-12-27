// The New task page: choose files, then choose what to work out from them.

import { $, describeCondition, el, sizeOf } from "./dom.js";

export const MAX_FILES = 5; // These limits match vouch/files.py and vouch/work.py.
const MAX_QUESTIONS = 30;
const MAX_CONDITIONS = 4; // One of the five is kept for "for each".

const MEASURES = {
  average: "Average of", sum: "Total of", smallest: "Smallest", largest: "Largest",
  count: "Number of rows",
};
const TESTS = {
  text: ["is", "is not", "contains"],
  number: ["is", "is not", "at least", "at most"],
  date: ["is", "is not", "at least", "at most"],
};

let files = []; // As the network described them, with their columns and groups.
let questions = [];
let canType = false;

// Typing a task works only while an agent that can plan one is active.
export function allowTyping(allowed) {
  if (allowed !== canType) $(allowed ? "task-by-words" : "task-by-choice").checked = true;
  canType = allowed;
  $("task-by-words").disabled = !allowed;
  $("task-no-ai").hidden = allowed;
  showMode();
}

function showMode() {
  const typing = $("task-by-words").checked;
  $("task-words-box").hidden = !typing;
  $("task-words").required = typing;
  $("task-choices").hidden = typing;
  $("task-files-optional").hidden = !typing;
}

let stored = [];

// Files from earlier tasks, and files that agents made.
export function showStored(available) {
  const seen = (list) => list.map((file) => file.id).join();
  if (seen(available) === seen(stored) && $("task-stored").options.length) return;
  stored = available;
  fillStored();
}

function fillStored() {
  const left = stored.filter((file) => !files.some((other) => other.id === file.id));
  $("task-stored-box").hidden = !left.length;
  $("task-stored").replaceChildren(el("option", { value: "" }, "Choose a file"),
    ...left.map((file) => el("option", { value: file.id }, `${file.name} (${sizeOf(file)})`)));
}

// Send files to the network, and add those it accepts to the list.
export async function addFiles(chosen, list, { send, complain }) {
  for (const file of chosen) {
    if (list.length === MAX_FILES) return complain(`You can add at most ${MAX_FILES} files.`);
    if (list.some((other) => other.name === file.name)) {
      return complain(`${file.name} is already added. Take it out first to replace it.`);
    }
    const added = await send("/files", { name: file.name, content: await file.text() });
    if (!added) return $("problem").scrollIntoView({ block: "center" });
    list.push(added);
  }
}

export function setUpTaskForm({ send, complain, openFile }) {
  $("task-files").addEventListener("change", async () => {
    const chosen = [...$("task-files").files];
    $("task-files").value = ""; // So that a corrected file can be chosen again.
    await addFiles(chosen, files, { send, complain });
    showFiles();
  });

  $("task-stored").addEventListener("change", async () => {
    const chosen = stored.find((file) => file.id === $("task-stored").value);
    fillStored();
    if (!chosen) return;
    if (files.length === MAX_FILES) return complain(`A task can have at most ${MAX_FILES} files.`);
    if (files.some((other) => other.name === chosen.name)) {
      return complain(`Another file called ${chosen.name} is already added.`);
    }
    try {
      files.push(await openFile(chosen.id));
    } catch {
      return complain(`Cannot open ${chosen.name}.`);
    }
    showFiles();
  });

  $("task-by-words").addEventListener("change", showMode);
  $("task-by-choice").addEventListener("change", showMode);

  $("task-add").addEventListener("click", () => {
    questions.push(newQuestion(tables()[0]));
    showQuestions();
    $("task-questions").lastElementChild.querySelector("select").focus();
  });

  $("task-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const typing = $("task-by-words").checked;
    if (!typing && !files.length) return complain("Calculations need a file. Add one first.");
    const instructions = typing ? $("task-words").value.trim() : "";
    if (typing && instructions.length < 3) return complain("Type your task first.");
    const document = files.find((file) => file.type === "document");
    if (!typing && document) {
      return complain(`${document.name} is a document. Documents need a task typed in your own words.`);
    }
    const asked = typing ? [] : questions.flatMap(expand);
    if (asked.length > MAX_QUESTIONS) {
      return complain(`This asks for ${asked.length} numbers. The limit is ${MAX_QUESTIONS}.`);
    }
    $("task-submit").disabled = true;
    const job = await send("/jobs", {
      skill: typing ? "task.plan" : "task.lead", instructions,
      title: $("task-title").value.trim(), reason: $("task-reason").value.trim(),
      files: files.map((file) => file.id), questions: asked, value: 15,
    });
    $("task-submit").disabled = false;
    if (!job) return $("problem").scrollIntoView({ block: "center" });
    files = [];
    questions = [];
    $("task-form").reset();
    if (canType) $("task-by-words").checked = true;
    showMode();
    showFiles();
    location.hash = `#jobs/${job.id}`;
  });
  showFiles();
}

// --- Files ------------------------------------------------------------------------------

function showFiles() {
  $("task-file-list").replaceChildren(...files.map((file) => el("li", {},
    el("div", {}, el("strong", {}, file.name), ` ${sizeOf(file)}`, el("br"),
      el("small", {}, Object.entries(file.kinds).map(([name, kind]) => `${name} (${kind})`).join(", "))),
    button("Remove", `Remove ${file.name}`, () => {
      files = files.filter((other) => other !== file);
      questions = questions.filter((question) => question.file !== file);
      showFiles();
    }))));
  $("task-add").disabled = !tables().length;
  fillStored();
  showQuestions();
}

// --- Questions ----------------------------------------------------------------------------

const tables = () => files.filter((file) => file.type === "table");

const columnsOf = (file, kind) => Object.keys(file.kinds).filter((c) => !kind || file.kinds[c] === kind);

function newQuestion(file) {
  const [column] = columnsOf(file, "number");
  return { file, measure: column ? "average" : "count", column: column ?? null, each: "", where: [] };
}

// "For each shop" becomes one question per shop. That condition goes last, because
// Quill compares claims that differ only in their last condition.
function expand({ file, measure, column, each, where }) {
  const conditions = where.map((c) => ({ column: c.column, test: c.test, values: [c.value.trim()] }));
  const base = { file: file.name, measure, column: measure === "count" ? null : column };
  if (!each) return [{ ...base, where: conditions }];
  return file.groups[each].map((name) => (
    { ...base, where: [...conditions, { column: each, test: "is", values: [name] }] }));
}

function inWords(question) {
  const { file, measure, column, each, where } = question;
  let words = measure === "count" ? MEASURES.count : `${MEASURES[measure]} ${column}`;
  if (each) words += `, for each ${each}`;
  if (where.length) {
    words += `, where ${where.map((c) => describeCondition({ ...c, values: [c.value || "…"] })).join(" and ")}`;
  }
  const count = expand(question).length;
  return `${words}, from ${file.name}. ${count === 1 ? "One number" : `${count} numbers`}.`;
}

function showQuestions() {
  const key = document.activeElement?.dataset?.key;
  $("task-questions").replaceChildren(...questions.map(questionBox));
  $("task-default").hidden = questions.length > 0;
  if (key) $("task-questions").querySelector(`[data-key="${key}"]`)?.focus();
}

function questionBox(question, index) {
  const { file } = question;
  const key = `q${index}`;
  const preview = el("p", { className: "muted" }, inWords(question));
  const numbers = columnsOf(file, "number");
  const set = (name) => (value) => { question[name] = value; showQuestions(); };

  const fields = [
    tables().length > 1 ? choice("File", `${key}-file`, tables().map((f, i) => [String(i), f.name]),
      String(tables().indexOf(file)),
      (value) => { questions[index] = newQuestion(tables()[Number(value)]); showQuestions(); }) : null,
    choice("Work out", `${key}-measure`,
      Object.entries(MEASURES).filter(([m]) => m === "count" || numbers.length), question.measure,
      (value) => { question.column ??= numbers[0] ?? null; set("measure")(value); }),
    question.measure === "count" ? null
      : choice("Column", `${key}-column`, numbers.map((c) => [c, c]), question.column, set("column")),
    choice("For each", `${key}-each`,
      [["", "All rows together"], ...Object.keys(file.groups).map((c) => [c, c])],
      question.each, set("each")),
  ];
  const conditions = question.where.map((condition, number) =>
    conditionRow(question, condition, `${key}-c${number}`, () => { preview.textContent = inWords(question); }));

  return el("fieldset", {},
    el("legend", {}, `Question ${index + 1}`),
    el("div", { className: "fields" }, fields),
    conditions,
    preview,
    el("div", { className: "buttons" },
      question.where.length < MAX_CONDITIONS ? button("Add a condition", "", () => {
        const [column] = columnsOf(file);
        question.where.push({ column, test: "is", value: "" });
        showQuestions();
      }, `${key}-add`) : null,
      button("Remove question", `Remove question ${index + 1}`, () => {
        questions.splice(index, 1);
        showQuestions();
      })));
}

function conditionRow(question, condition, key, onType) {
  const { file } = question;
  const kind = file.kinds[condition.column];
  const options = el("datalist", { id: `${key}-options` },
    (file.groups[condition.column] ?? []).map((name) => el("option", { value: name })));
  const input = el("input", {
    type: kind === "date" ? "date" : "text", value: condition.value, required: true, maxLength: 200,
    "data-key": `${key}-value`,
    oninput: (event) => { condition.value = event.target.value; onType(); },
  });
  input.setAttribute("list", options.id);
  if (kind === "number") {
    input.pattern = "\\s*-?[0-9]+(\\.[0-9]+)?\\s*";
    input.title = "A number, such as 12 or 3.5";
  } else if (kind === "text") {
    input.pattern = ".*\\S.*";
    input.title = "Some text";
  }
  return el("div", { className: "fields" },
    choice("Only where", `${key}-column`, columnsOf(file).map((c) => [c, c]), condition.column, (value) => {
      Object.assign(condition, { column: value, test: "is", value: "" });
      showQuestions();
    }),
    choice("Test", `${key}-test`, TESTS[kind].map((test) => [test, test]), condition.test,
      (value) => { condition.test = value; showQuestions(); }),
    el("label", {}, "Value", input),
    options,
    button("Remove", "Remove this condition", () => {
      question.where.splice(question.where.indexOf(condition), 1);
      showQuestions();
    }));
}

function choice(label, key, options, selected, onChoose) {
  const select = el("select", { "data-key": key, onchange: (event) => onChoose(event.target.value) },
    options.map(([value, text]) => el("option", { value }, text)));
  select.value = selected;
  return el("label", {}, label, select);
}

function button(text, label, onclick, key = "") {
  return el("button", { type: "button", className: "plain", ariaLabel: label || null, "data-key": key, onclick }, text);
}
