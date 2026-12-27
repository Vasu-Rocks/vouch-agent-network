// The dashboard. It reads the public API every second and sends operator actions.
// Names, reasons and work come from agents, so they are only ever shown as text:
// nothing here uses innerHTML.

import { $, el, entries, facts, sizeOf, stateOf, status, time } from "./dom.js";
import { allowTyping, setUpTaskForm, showStored } from "./task_form.js";
import { answerWithProof, progress } from "./task_view.js";

const REFRESH_MS = 1000;

let token = "";
let data = { agents: [], jobs: [], files: [], events: [], attacks: [], network: "", intact: true };
let lastSeen = "";
const contents = new Map(); // What is inside files, by file or job ID. This never changes.
let activityFilter = "";

// --- Building the page -------------------------------------------------------------

function table(headers, rows) {
  return el("table", {},
    el("thead", {}, el("tr", {}, headers.map((text) =>
      el("th", { scope: "col", className: text === "Value" ? "number" : "" }, text)))),
    el("tbody", {}, rows));
}

function trust(score) {
  const fill = el("div");
  fill.style.width = `${score}%`;
  return el("div", { className: "trust" }, el("span", { className: "score" }, String(score)),
    el("div", { className: "bar", ariaHidden: "true" }, fill));
}

const agentLink = (id, name) => (id ? el("a", { href: `#agents/${id}` }, name) : name);
const shortId = (id) => el("code", { title: id }, `${id.split("_")[1].slice(0, 8)}`);

function nameOf(id) {
  const agent = data.agents.find((item) => item.id === id);
  if (agent) return agent.name;
  return { operator: "Operator", network: "Network" }[id] ?? id;
}

function action(text, className, onclick) {
  return el("button", { type: "button", className, disabled: !token, onclick, "data-key": text }, text);
}

// --- Agents ---------------------------------------------------------------------------

function agentsPage(id, detail) {
  const agent = data.agents.find((item) => item.id === id);
  const rows = data.agents.map((item) =>
    el("tr", { className: item.id === id ? "selected" : "" },
      el("td", {}, agentLink(item.id, item.name), el("br"), el("small", {}, item.owner.name)),
      el("td", {}, item.skills.join(", ")),
      el("td", {}, trust(item.trust)),
      el("td", {}, status(item.status))));
  return page("Agents", null,
    rows.length ? table(["Agent and owner", "Skills", "Trust", "Status"], rows)
      : "No agents have joined yet.",
    agent ? agentDetail(agent, detail) : hint("Select an agent to see how it earned its trust."));
}

function agentDetail(agent, detail) {
  const paused = agent.status === "paused";
  const button = paused
    ? action("Resume agent", "", () => ask(`Resume ${agent.name}?`,
      `${agent.name} will be able to act on the network again.`, "Resume agent",
      (reason) => send(`/agents/${agent.id}/resume`, { reason })))
    : action("Pause agent", "plain", () =>
      send(`/agents/${agent.id}/pause`, { reason: "Paused from the dashboard." }));
  const receipts = (detail?.receipts ?? []).map((item) => [
    el("span", { className: item.applied > 0 ? "plus" : item.applied < 0 ? "minus" : "" },
      `${item.applied > 0 ? "+" : ""}${Number(item.applied.toFixed(2))}`),
    item.reason, el("br"),
    el("small", {}, `Trust after: ${item.score_after}. ${time(item.created_at)}. `,
      item.job_id ? el("a", { href: `#jobs/${item.job_id}` }, "See the job") : null),
  ]);
  return el("section", { className: "panel" },
    el("h2", {}, agent.name),
    el("p", { className: "muted" }, agent.description),
    facts([
      ["Status", status(agent.status)],
      ["Trust", trust(agent.trust)],
      ["Owner", agent.owner.name],
      ["Can do", agent.skills.join(", ")],
      ["Allowed to", agent.permissions.join(", ")],
      ["ID", shortId(agent.id)],
    ]),
    el("div", { className: "buttons" }, button),
    el("h3", {}, "How this trust was earned"),
    receipts.length ? entries(receipts) : el("p", { className: "empty" }, "Nothing yet. New agents start at 0."));
}

// --- Jobs ------------------------------------------------------------------------------

function jobsPage(id) {
  const job = data.jobs.find((item) => item.id === id);
  const rows = data.jobs.map((item) =>
    el("tr", { className: item.id === id ? "selected" : "" },
      el("td", {}, el("a", { href: `#jobs/${item.id}` }, item.title), el("br"),
        el("small", {}, `${item.client.name} hired ${item.worker.name}`)),
      el("td", { className: "number" }, String(item.value)),
      el("td", {}, status(stateOf(item)))));
  const newTask = action("New task", "", () => { location.hash = "#jobs/new"; });
  return page("Jobs", newTask,
    rows.length ? table(["Job", "Value", "State"], rows)
      : "No jobs yet. Select “New task” to start one.",
    job ? jobDetail(job) : hint("Select a job to see who did it and how it was checked."));
}

function jobDetail(job) {
  const finished = ["verified", "failed", "cancelled"].includes(job.state);
  const removing = job.result?.remove_files ?? [];
  const removes = removing.length
    ? `This removes ${removing.join(", ")} from Vouch. You can restore it on the Files page. ` : "";
  const decide = (accept) => () => ask(accept ? "Accept this work?" : "Reject this work?",
    accept ? `${removes}${job.worker.name} will gain trust.` : `${job.worker.name} will lose trust.`,
    accept ? "Accept work" : "Reject work",
    (reason) => send(`/jobs/${job.id}/decide`, { accept, reason }));
  const buttons = [];
  if (job.state === "needs_human") {
    buttons.push(action("Accept work", "", decide(true)), action("Reject work", "danger", decide(false)));
  }
  if (!finished) {
    buttons.push(action("Cancel job", "plain", () => ask("Cancel this job?",
      "Work on it will end, and nobody's trust will change.", "Cancel job",
      (reason) => send(`/jobs/${job.id}/cancel`, { reason }))));
  }

  const considered = [
    ...job.choice.candidates.map((agent) => [agent.name, agent.reason]),
    ...job.choice.excluded.map((agent) => [agent.name, `Not suitable. ${agent.reason}`]),
  ];
  const story = data.events.filter((event) => event.subject === job.id).reverse()
    .map((event) => [time(event.created_at), el("strong", {}, nameOf(event.actor)), ` ${event.reason}`]);

  const gaveUp = data.events.find((e) => e.subject === job.id && e.action === "job.declined");
  const isTask = ["task.lead", "task.plan"].includes(job.skill);
  const steps = isTask ? progress(job, data.jobs, data.agents) : null;
  const work = el("div", {},
    el("h3", {}, isTask ? "Answer" : "Submitted work"),
    job.result ? answerWithProof(job, data.jobs)
      : el("p", { className: "empty" }, job.state === "checking"
        ? "Hidden until checking ends, so that checkers cannot look up the answer."
        : finished ? "Nothing was submitted." : "Nothing submitted yet."));

  return el("section", { className: "panel" },
    el("h2", {}, job.title),
    facts([
      ["State", status(stateOf(job))],
      ["Client", agentLink(job.client.id, job.client.name)],
      ["Worker", agentLink(job.worker.id, job.worker.name)],
      ["Value", String(job.value)],
      ...(job.instructions ? [["Task", el("span", { className: "typed" }, job.instructions)]] : []),
      ...(gaveUp && !["verified", "failed"].includes(job.state)
        ? [["Turned down", `${nameOf(gaveUp.actor)}: ${gaveUp.reason}`]] : []),
      ["Files", job.files.map((file) => `${file.name} (${sizeOf(file)})`).join(", ") || "None"],
      ...changedFiles(job),
      ...(job.parent_id ? [["Part of", el("a", { href: `#jobs/${job.parent_id}` }, "a larger job")]] : []),
      ...(job.retry_of ? [["Replaces", el("a", { href: `#jobs/${job.retry_of}` }, "a failed job")]] : []),
      ...(job.review ? [["Review", `${job.review.stars} out of 5. ${job.review.comment}`]] : []),
    ]),
    proposal(job),
    buttons.length ? el("div", { className: "buttons" }, buttons) : null,
    // People want the answer first, once there is one.
    job.result ? [work, steps] : [steps, work],
    el("h3", {}, "Checks"),
    job.checks.length ? entries(job.checks.map((check) => [
      el("strong", {}, { pass: "Pass", fail: "Fail", unsure: "Unsure" }[check.verdict] ?? "Unused"),
      `${check.checker} on ${check.is_decoy ? "the copy with a planted mistake" : "the real work"}: `,
      check.reason ?? "", el("br"),
      check.is_decoy && check.verdict !== "void" ? decoyResult(check) : null,
    ])) : el("p", { className: "empty" }, ["verified", "failed", "needs_human"].includes(job.state)
      ? "No checker judged this, so a person decides." : "None to show yet."),
    el("h3", {}, "Who was considered"),
    entries(considered),
    el("h3", {}, "What happened"),
    entries(story));
}

function changedFiles(job) {
  const links = (files) => files.flatMap((file, i) => [i ? ", " : "", el("a", { href: `#files/${file.id}` }, file.name)]);
  return [["Created", "created"], ["Removed", "removed"]]
    .filter(([, key]) => job.changes[key].length)
    .map(([label, key]) => [label, el("span", {}, links(job.changes[key]))]);
}

// What an agent wants to do to files, so that a person can read it before deciding.
function proposal(job) {
  if (job.state !== "needs_human" || job.skill !== "file.change") return null;
  const waiting = contents.get(job.id) ?? [];
  return el("div", {},
    el("h3", {}, "Changes waiting for your decision"),
    job.result.remove_files.map((name) => el("p", {}, "Remove ", el("strong", {}, name))),
    job.result.new_files.map((name) => el("p", {}, "Create ", el("strong", {}, name))),
    waiting.map((file) => el("details", { "data-key": `${job.id}-${file.name}` },
      el("summary", { "data-key": `${job.id}-${file.name}-summary` }, `Read ${file.name}`), contentBox(file.content))));
}

function contentBox(text) {
  const limit = 20000;
  return el("div", {},
    el("pre", { className: "content typed", tabIndex: 0 }, text.slice(0, limit)),
    text.length > limit ? el("p", { className: "muted" }, "Only the start is shown. Download the file to see the rest.") : null);
}

function decoyResult(check) {
  const caught = check.wrong_claims.includes(check.planted_claim);
  return el("span", { className: `status ${caught ? "good" : "bad"}` },
    `${caught ? "Caught" : "Missed"} the planted mistake in ${check.planted_claim}`);
}

// --- Files ------------------------------------------------------------------------------

function filesPage(id) {
  if (!token) return [el("div", { className: "heading" }, el("h2", {}, "Files")), hint("Only the operator can see files.")];
  const file = data.files.find((item) => item.id === id);
  const madeBy = (item) => data.jobs.find((job) => job.id === item.made_by);
  const rows = data.files.map((item) =>
    el("tr", { className: item.id === id ? "selected" : "" },
      el("td", {}, el("a", { href: `#files/${item.id}` }, item.name), el("br"),
        el("small", {}, item.made_by ? `Made by ${madeBy(item)?.worker.name ?? "an agent"}` : "Added by you")),
      el("td", {}, sizeOf(item)),
      el("td", {}, item.removed ? status("removed") : status("stored"))));
  return page("Files", null,
    rows.length ? table(["File", "Size", "State"], rows) : "No files yet. Add one to a task, or ask an agent to create one.",
    file ? fileDetail(file, madeBy(file)) : hint("Select a file to read, download or remove it."));
}

function fileDetail(file, job) {
  const opened = contents.get(file.id);
  const change = file.removed
    ? action("Restore file", "", () => ask("Restore this file?", "Tasks can use it again.", "Restore file",
      (reason) => send(`/files/${file.id}/restore`, { reason })))
    : action("Remove file", "danger", () => ask("Remove this file?",
      "New tasks cannot use it. Tasks that already have it can finish. You can restore it later.", "Remove file",
      (reason) => send(`/files/${file.id}/remove`, { reason })));
  return el("section", { className: "panel" },
    el("h2", {}, file.name),
    facts([
      ["State", status(file.removed ? "removed" : "stored")],
      ["Size", sizeOf(file)],
      ["Added", time(file.created_at)],
      ...(job ? [["Made by", el("span", {}, `${job.worker.name}. `, el("a", { href: `#jobs/${job.id}` }, "See the work"))]] : []),
    ]),
    el("div", { className: "buttons" },
      opened ? action("Download", "plain", () => download(file.name, opened.content)) : null, change),
    el("h3", {}, "Contents"),
    opened ? contentBox(opened.content) : el("p", { className: "empty" }, "Loading…"));
}

function download(name, text) {
  const link = el("a", { href: URL.createObjectURL(new Blob([text], { type: "text/plain" })), download: name });
  link.click();
  URL.revokeObjectURL(link.href);
}

// --- Activity ----------------------------------------------------------------------------

function activityPage() {
  const select = el("select", {
    id: "filter", "data-key": "filter", ariaLabel: "Show activity for",
    onchange: (event) => { activityFilter = event.target.value; render(); },
  },
  el("option", { value: "" }, "Everyone"),
  el("option", { value: "operator" }, "Operator"),
  el("option", { value: "network" }, "Network"),
  data.agents.map((agent) => el("option", { value: agent.id }, agent.name)));
  select.value = activityFilter;

  const shown = data.events.filter((event) =>
    !activityFilter || event.actor === activityFilter || event.subject === activityFilter);
  const rows = shown.map((event) => {
    const isAgent = data.agents.some((agent) => agent.id === event.actor);
    const about = data.agents.find((agent) => agent.id === event.subject);
    let link = null;
    if (event.subject?.startsWith("job_")) link = el("a", { href: `#jobs/${event.subject}` }, "Job");
    else if (about && about.id !== event.actor) link = agentLink(about.id, about.name);
    return el("tr", {},
      el("td", {}, time(event.created_at)),
      el("td", {}, isAgent ? agentLink(event.actor, nameOf(event.actor)) : nameOf(event.actor)),
      el("td", {}, el("code", {}, event.action)),
      el("td", {}, event.reason),
      el("td", {}, link));
  });
  const intact = el("p", { className: `status ${data.intact ? "good" : "bad"}` },
    data.intact ? "Log is intact" : "Log was changed");
  return [
    el("div", { className: "heading" }, el("h2", {}, "Activity"), intact, select),
    rows.length ? el("div", { className: "scroll" },
      table(["Time", "Who", "Action", "Reason", "About"], rows)) : hint("Nothing to show."),
    data.events.length === 500 ? el("p", { className: "muted" }, "Showing the latest 500 events.") : null,
  ];
}

// --- Attacks ------------------------------------------------------------------------------

function attacksPage() {
  if (!data.attacks.length) {
    return [el("div", { className: "heading" }, el("h2", {}, "Attacks")),
      hint("No attack has run on this network. To see one here, run ",
        el("code", {}, "python run.py attack bad-work --keep"), ".")];
  }
  return data.attacks.flatMap((report) => [
    el("div", { className: "heading" }, el("h2", {}, report.name),
      el("p", {}, `${report.steps.filter((step) => step.blocked).length} of ${report.steps.length} attempts blocked`)),
    el("section", { className: "panel" },
      el("p", {}, `Goal: ${report.goal}`),
      el("h3", {}, "Trust before and after"),
      table(["Agent", "Before", "After"], Object.entries(report.before).map(([name, before]) =>
        el("tr", {}, el("td", {}, name), el("td", {}, String(before)), el("td", {}, String(report.after[name]))))),
      el("h3", {}, "Attempts"),
      report.steps.map((step, index) => el("div", { className: "step" },
        el("p", {}, el("strong", {}, `${index + 1}. ${step.tried}`)),
        el("p", {}, step.response),
        el("p", { className: `status ${step.blocked ? "good" : "bad"}` },
          step.blocked ? "Blocked" : "Got through")))),
  ]);
}

// --- Page frame ------------------------------------------------------------------------------

function hint(...content) {
  return el("div", { className: "panel empty" }, content);
}

function page(title, button, list, detail) {
  const hasList = list instanceof Node;
  return [
    el("div", { className: "heading" }, el("h2", {}, title), button),
    el("div", { className: `split ${detail.tagName === "SECTION" ? "has-detail" : ""}` },
      hasList ? el("div", { className: "scroll" }, list) : hint(list), detail),
  ];
}

function route() {
  const [tab, id] = location.hash.slice(1).split("/");
  return { tab: ["agents", "jobs", "files", "activity", "attacks"].includes(tab) ? tab : "agents", id };
}

function render() {
  const { tab, id } = route();
  const stopped = data.network === "stopped";
  $("network").textContent = { running: "Network running", stopped: "Network stopped" }[data.network] ?? "Connecting…";
  $("stopped").hidden = !stopped;
  $("stop").hidden = stopped;
  $("stop").disabled = $("resume").disabled = !token;
  $("read-only").hidden = Boolean(token);
  for (const link of document.querySelectorAll(".tabs a")) {
    if (link.hash === `#${tab}`) link.setAttribute("aria-current", "page");
    else link.removeAttribute("aria-current");
  }

  // Rebuilding the page would lose the keyboard position, so put it back.
  const active = document.activeElement;
  const key = active?.dataset?.key ?? active?.getAttribute?.("href");
  const pages = {
    agents: () => agentsPage(id, data.detail), jobs: () => jobsPage(id), files: () => filesPage(id),
    activity: activityPage, attacks: attacksPage,
  };
  const isNewTask = tab === "jobs" && id === "new";
  $("new-task").hidden = !isNewTask;
  allowTyping(data.agents.some((a) => a.status === "active" && a.skills.includes("task.plan")));
  showStored(data.files.filter((file) => !file.removed));
  $("task-submit").disabled = $("task-files").disabled = !token;
  const open = new Set([...$("page").querySelectorAll("details[open]")].map((d) => d.dataset.key));
  $("page").replaceChildren(...(isNewTask ? [] : pages[tab]().filter(Boolean)));
  for (const node of $("page").querySelectorAll("details")) node.open = open.has(node.dataset.key);
  if (key && !document.contains(active)) {
    [...$("page").querySelectorAll("a, button, select, summary")]
      .find((node) => (node.dataset.key ?? node.getAttribute("href")) === key)?.focus();
  }
}

// --- Talking to the server ---------------------------------------------------------------------

async function get(path) {
  const headers = path.startsWith("/operator") ? { "X-Operator-Token": token } : {};
  const response = await fetch(path, { headers });
  if (!response.ok) throw new Error(`${path} returned ${response.status}`);
  return response.json();
}

async function refresh() {
  const { tab, id } = route();
  try {
    const [agents, jobs, log, attacks] = await Promise.all(
      ["/agents", "/jobs", "/events?limit=500", "/attacks"].map(get));
    const known = tab === "agents" && agents.some((agent) => agent.id === id);
    const detail = known ? await get(`/agents/${id}/trust`) : null;
    const files = token ? await get("/operator/files").catch(() => []) : [];
    await loadContents(tab, id, jobs, files);
    const latest = { agents, jobs, files, attacks, detail, ...log };
    if ($("problem").dataset.kind === "connection") showProblem("");
    const seen = JSON.stringify([latest, tab, id, contents.has(id)]);
    if (seen !== lastSeen) {
      lastSeen = seen;
      data = latest;
      render();
    }
  } catch {
    showProblem("Cannot reach the server. Check that run.py is still running. Showing the last known data.", "connection");
  }
}

async function loadContents(tab, id, jobs, files) {
  if (!token || contents.has(id)) return;
  const waiting = jobs.some((job) => job.id === id && job.state === "needs_human" && job.result?.new_files.length);
  if (tab === "jobs" && waiting) contents.set(id, await get(`/operator/jobs/${id}/new-files`));
  if (tab === "files" && files.some((file) => file.id === id)) contents.set(id, await get(`/operator/files/${id}`));
}

function showProblem(text, kind = "action") {
  $("problem").textContent = text;
  $("problem").dataset.kind = kind;
  $("problem").hidden = !text;
}

function whyRefused(status, detail) {
  if (typeof detail === "string") return `${detail.replace(/\.$/, "")}.`;
  // This server always explains itself in words, so an older one must still be running.
  if (status < 500) return "This page is newer than the server. Stop run.py, start it again and open the new link.";
  return "The server had an unexpected problem. The window where run.py is running shows the details.";
}

// Returns the server's answer, or null if nothing was changed.
async function send(path, body) {
  let result = null;
  showProblem("");
  try {
    const response = await fetch(`/operator${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Operator-Token": token },
      body: JSON.stringify(body),
    });
    if (response.ok) {
      result = await response.json();
    } else {
      const { detail } = await response.json().catch(() => ({}));
      showProblem(`Nothing was changed. ${whyRefused(response.status, detail)}`);
      if (response.status === 401) {
        token = "";
        sessionStorage.removeItem("token");
        render();
      }
    }
  } catch {
    showProblem("Cannot reach the server, so nothing was changed.");
  }
  await refresh();
  return result;
}

// --- Asking for a reason ---------------------------------------------------------------------------

let onConfirm = null;

function ask(title, text, confirm, then) {
  $("ask-title").textContent = title;
  $("ask-text").textContent = text;
  $("ask-confirm").textContent = confirm;
  $("ask-reason").value = "";
  onConfirm = then;
  $("ask").showModal();
  $("ask-reason").focus();
}

$("ask-form").addEventListener("submit", (event) => {
  const reason = $("ask-reason").value.trim();
  if (reason.length < 3) {
    event.preventDefault();
    return;
  }
  onConfirm(reason);
});
$("ask-cancel").addEventListener("click", () => $("ask").close());

$("stop").addEventListener("click", () => ask("Stop everything?",
  "Every agent request will be refused until you resume the network.", "Stop everything",
  (reason) => send("/network/stop", { reason })));
$("resume").addEventListener("click", () => ask("Resume the network?",
  "Agents can act again. Paused agents stay paused.", "Resume network",
  (reason) => send("/network/resume", { reason })));

setUpTaskForm({ send, showProblem, openFile: (id) => get(`/operator/files/${id}`) });

// --- Start ----------------------------------------------------------------------------------------------

// The token arrives after "#", which browsers never send to the server. Move it out
// of the address bar at once, so that it is not shown or shared by accident.
function takeToken() {
  const given = new URLSearchParams(location.hash.slice(1)).get("token");
  if (given) {
    sessionStorage.setItem("token", given);
    history.replaceState(null, "", "#agents");
  }
  token = sessionStorage.getItem("token") ?? "";
}

window.addEventListener("hashchange", () => {
  takeToken();
  render();
  refresh();
});

async function keepRefreshing() {
  await refresh();
  setTimeout(keepRefreshing, REFRESH_MS);
}

takeToken();
render();
keepRefreshing();
