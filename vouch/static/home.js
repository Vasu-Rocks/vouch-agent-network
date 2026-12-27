// The Home page: ask for something, approve what needs approval, and read the answers.
// It uses everyday words. The other pages show the same work in full detail.

import { chainView } from "./chain.js";
import { $, active, el, ROLES, sizeOf, trustWords } from "./dom.js";
import { addFiles, MAX_FILES } from "./task_form.js";
import { ATTEMPTS, CITATION, OPINION } from "./task_view.js";

const SHOWN_TASKS = 5;
const EXAMPLES = [
  "Write a short thank-you note to a customer",
  "Create a table of 5 made-up students with marks",
  "Give 3 tips to sleep better",
];

let tools = {};
let files = [];
let canType = false;

const isTask = (job) => !job.parent_id && ["task.plan", "task.lead"].includes(job.skill);
const canDownload = (file) => file && !file.removed;

// --- Asking ------------------------------------------------------------------------------

export function setUpHome(given) {
  tools = given;
  $("home-examples").append(...EXAMPLES.map((text) => el("button", {
    type: "button", className: "plain", onclick: () => { $("home-words").value = text; $("home-words").focus(); },
  }, text)));

  $("home-files").addEventListener("change", async () => {
    const chosen = [...$("home-files").files];
    $("home-files").value = ""; // So that a corrected file can be chosen again.
    await addFiles(chosen, files, tools);
    showFiles();
  });

  $("home-example").addEventListener("click", async () => {
    const example = await tools.example().catch(() => null);
    if (!example) return tools.complain("The example could not be opened.");
    await addFiles([new File([example.content], example.name, { type: "text/csv" })], files, tools);
    showFiles();
    if (canType && !$("home-words").value) $("home-words").value = "Which product do customers like least?";
    $("home-submit").focus();
  });

  $("home-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const words = canType ? $("home-words").value.trim() : "";
    if (canType && words.length < 3) return tools.complain("Type what you need first.");
    const document = files.find((file) => file.type === "document");
    if (!canType && (!files.length || document)) {
      return tools.complain("Add a table first. It must be a .csv file, which Excel and Google Sheets can save.");
    }
    $("home-submit").disabled = true;
    const title = words.split("\n")[0] || `Main facts from ${files.map((file) => file.name).join(", ")}`;
    const job = await tools.send("/jobs", {
      skill: canType ? "task.plan" : "task.lead", instructions: words, title: title.slice(0, 120),
      reason: "Asked on the Home page.", files: files.map((file) => file.id), questions: [], value: 15,
    });
    $("home-submit").disabled = false;
    if (!job) return $("problem").scrollIntoView({ block: "center" });
    files = [];
    $("home-form").reset();
    showFiles();
    $("page").scrollIntoView({ block: "start" });
  });
  showFiles();
}

// Typing works only while an agent that can plan a task is active.
export function showAsk(visible, allowed, token) {
  canType = allowed;
  $("home-ask").hidden = !visible;
  $("home-typing").hidden = !allowed;
  $("home-no-ai").hidden = allowed;
  $("home-submit").disabled = $("home-files").disabled = $("home-example").disabled = !token;
}

// Start a new request about a file that is already in Vouch.
export async function askAbout(file) {
  if (!files.some((other) => other.id === file.id)) {
    if (files.length === MAX_FILES) return tools.complain(`You can add at most ${MAX_FILES} files.`);
    if (files.some((other) => other.name === file.name)) {
      return tools.complain(`Another file called ${file.name} is already added.`);
    }
    files.push(file);
    showFiles();
  }
  location.hash = "#home";
  $("home-ask").hidden = false; // It must be visible to take the focus.
  $("home-words").focus();
}

function showFiles() {
  $("home-file-list").hidden = !files.length;
  $("home-file-list").replaceChildren(...files.map((file) => el("li", {},
    el("div", {}, el("strong", {}, file.name), ` ${sizeOf(file)}`),
    button("Take out", () => {
      files = files.filter((other) => other !== file);
      showFiles();
    }, `take-${file.id}`, "plain", `Take out ${file.name}`))));
}

// --- The page ------------------------------------------------------------------------------

export function homePage(data, contents) {
  const tasks = data.jobs.filter(isTask); // Newest first.
  const waiting = data.jobs.filter((job) => job.state === "needs_human");
  return [
    waiting.length ? section("Waiting for your OK", waiting.map((job) => decisionCard(job, data, contents))) : null,
    section("Your requests", tasks.length
      ? tasks.slice(0, SHOWN_TASKS).map((job) => taskCard(job, data))
      : [el("p", { className: "card empty" }, "Nothing yet. Your answers will appear here.")],
    tasks.length > SHOWN_TASKS ? el("a", { href: "#jobs" }, `See all ${tasks.length}`) : null),
    section("Your team", [el("ul", { className: "team" }, data.agents.map((agent) => teamCard(agent, data)))],
      el("a", { href: "#agents" }, "How trust is earned")),
  ];
}

function section(title, cards, more = null) {
  return el("section", { className: "home-section" }, el("h2", {}, title), cards, more);
}

function button(text, onclick, key, className = "", label = null) {
  return el("button", { type: "button", className, onclick, disabled: !tools.token(), ariaLabel: label, "data-key": key }, text);
}

// --- Things only a person may decide -----------------------------------------------------------

function decisionCard(job, data, contents) {
  const parent = data.jobs.find((item) => item.id === job.parent_id);
  const { new_files: created, remove_files: removed } = job.result;
  const decide = (accept, reason) => () => tools.send(`/jobs/${job.id}/decide`, { accept, reason });
  const why = data.events.find((event) => event.subject === job.id && event.action === "job.needs_human");
  let question = "Is this answer good enough?";
  let yes = "Yes, use it";
  let no = "No, reject it";
  if (removed.length || created.length) {
    const changes = [removed.length ? `remove ${removed.join(", ")}` : "", created.length ? `create ${created.join(", ")}` : ""];
    question = `Can ${job.worker.name} ${changes.filter(Boolean).join(" and ")}?`;
    [yes, no] = removed.length ? ["Yes, go ahead", "No, keep it"] : ["Yes, create it", "No, do not create it"];
  }
  return el("article", { className: "card decision" },
    el("h3", {}, question),
    el("p", { className: "muted" }, `You asked: ${parent?.title ?? job.title}`),
    removed.length ? el("p", {}, "You can bring it back later from the Files page. Nothing on your computer changes.") : null,
    removed.length || created.length ? null : [answer(job),
      el("div", { className: "buttons" }, fileLinks(filesMadeFor(job, data)))],
    (contents.get(job.id) ?? []).map((file) => el("div", {},
      el("p", {}, el("strong", {}, `${file.name} will say:`)),
      el("pre", { className: "content typed", tabIndex: 0 }, file.content))),
    removed.length || !why ? null : el("p", { className: "muted" }, `Why you are asked: ${why.reason}`),
    el("div", { className: "buttons" },
      button(yes, decide(true, "Approved on the Home page."), `yes-${job.id}`),
      button(no, decide(false, "Refused on the Home page."), `no-${job.id}`, "plain"),
      el("a", { href: `#jobs/${job.id}` }, "Show the details")));
}

// Files that agents made for this request, unless they were removed since.
function filesMadeFor(job, data) {
  return job.changes.created
    .map((file) => data.files.find((item) => item.id === file.id)).filter(canDownload);
}

function fileLinks(files) {
  return files.map((file) => [
    button(`Download ${file.name}`, () => tools.save(file.id), `save-${file.id}`, "plain"),
    el("a", { href: `#files/${file.id}` }, `Read ${file.name}`),
  ]);
}

// --- Requests -------------------------------------------------------------------------------------

const STAGES = ["Plan", "Work", "Write", "Check"];

function taskCard(job, data) {
  const heading = el("h3", { className: "typed" }, job.instructions || job.title);
  if (active(job)) {
    const { stage, text } = whatIsHappening(job, data);
    return el("article", { className: "card" }, heading,
      el("p", { role: "status" }, text),
      el("ol", { className: "stages", ariaLabel: `Step ${stage + 1} of ${STAGES.length}` },
        STAGES.map((name, index) => el("li", { className: index < stage ? "done" : index === stage ? "now" : "" }, name))),
      chainView(job, data),
      el("div", { className: "buttons" },
        button("Stop this request", () => tools.send(`/jobs/${job.id}/cancel`, { reason: "Stopped on the Home page." }),
          `stop-${job.id}`, "plain")));
  }
  return el("article", { className: "card" }, heading, badge(job, data),
    job.state === "verified" ? answer(job) : null,
    el("details", { "data-key": `who-${job.id}` },
      el("summary", { "data-key": `who-${job.id}-summary` }, "Show who did what"), chainView(job, data)),
    el("div", { className: "buttons" },
      fileLinks(filesMadeFor(job, data)),
      el("a", { href: `#jobs/${job.id}` }, job.proven && job.state === "verified" ? "How do we know this is right?" : "Show the details")));
}

function badge(job, data) {
  if (job.state === "verified" && job.proven) {
    const passed = job.checks.some((check) => !check.is_decoy && check.verdict === "pass");
    return el("p", { className: "badge good" }, passed
      ? "Checked against your files" : "You approved this. The checkers were not sure");
  }
  if (job.state === "verified") {
    return el("p", { className: "badge wait" }, "Written by AI and not proven. Please read it before you use it");
  }
  if (job.state === "failed") return el("p", { className: "badge bad" }, "Rejected, because it was not good enough. Try asking again");
  const refused = data.events.find((event) => event.subject === job.id && event.action === "job.declined");
  return refused ? el("p", { className: "badge bad" }, refused.reason) : el("p", { className: "badge" }, "Stopped");
}

// The answer as plain text. The proof behind each line is on the details page.
function answer(job) {
  return el("div", { className: "plain-answer" }, job.result.text.split(/\r?\n/).filter((line) => line.trim())
    .map((line) => el("p", { className: /^From .+:$/.test(line) && job.proven ? "muted" : "" },
      line.replace(CITATION, "").replace(OPINION, ""))));
}

function whatIsHappening(job, data) {
  const lead = job.worker;
  const isPaused = (person) => data.agents.some((agent) => agent.id === person.id && agent.status === "paused");
  const paused = (person) => `${person.name} is paused, so this is waiting. Open the Team page to let ${person.name} continue.`;
  if (data.network === "stopped") return { stage: 0, text: "Everything is stopped, so this is waiting." };
  if (job.state === "needs_human") return { stage: 3, text: "Waiting for your OK. See above." };
  if (job.state === "checking") return { stage: 3, text: "A checker is testing the answer." };
  if (isPaused(lead)) return { stage: 0, text: paused(lead) };
  if (job.state === "offered") return { stage: 0, text: `Asking ${lead.name} to lead this.` };

  const parts = data.jobs.filter((item) => item.parent_id === job.id); // Newest first.
  const busy = parts.find(active);
  if (busy) {
    const who = busy.worker;
    if (busy.state === "needs_human") return { stage: 1, text: "Waiting for your OK. See above." };
    if (busy.state === "checking") return { stage: 1, text: `A checker is testing ${who.name}'s work.` };
    if (isPaused(who)) return { stage: 1, text: paused(who) };
    const names = busy.files.map((file) => file.name).join(", ");
    return { stage: 1, text: busy.skill === "file.change" ? `${who.name} is preparing the files.` : `${who.name} is reading ${names}.` };
  }
  const [latest] = parts;
  // A file change that failed was refused by a person, so the lead goes on without it.
  const isRefusal = latest?.skill === "file.change" && latest.state === "failed";
  if (latest && latest.state !== "verified" && !isRefusal) {
    const tries = parts.filter((item) => item.skill === latest.skill && item.files[0]?.id === latest.files[0]?.id);
    const why = data.events.find((event) => event.subject === latest.id && event.action === "job.declined");
    return { stage: 1, text: tries.length >= ATTEMPTS
      ? `${latest.worker.name} could not finish this. ${why?.reason ?? ""} Stop it, then ask again in other words.`
      : `${latest.worker.name} could not finish. ${lead.name} is asking someone else.` };
  }
  if (!latest) return { stage: 0, text: `${lead.name} is working out what to do.` };
  return { stage: 2, text: `${lead.name} is writing the answer.` };
}

// --- Team -------------------------------------------------------------------------------------------

const NEEDS_AI = ["document.read", "file.change"];

function teamCard(agent, { jobs, ai }) {
  const idle = !ai?.model && agent.skills.some((skill) => NEEDS_AI.includes(skill));
  const busy = jobs.some((job) => job.worker.id === agent.id && ["offered", "accepted"].includes(job.state));
  const now = agent.status === "paused" ? ["Paused", "wait"] : busy ? ["Working now", "good"] : [idle ? "Needs an AI model" : "Ready", ""];
  return el("li", { className: "card" },
    el("a", { href: `#agents/${agent.id}` }, agent.name),
    el("p", {}, ROLES[agent.skills.at(-1)] ?? agent.description),
    el("p", { className: "muted" }, `${trustWords(agent.trust)} (${agent.trust} of 100)`),
    el("p", { className: `status ${now[1]}` }, now[0]));
}
