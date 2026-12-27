// The dashboard. It reads the public API every second and sends operator actions.
// Names, reasons and work come from agents, so they are only ever shown as text:
// nothing here uses innerHTML.

const REFRESH_MS = 1000;
const $ = (id) => document.getElementById(id);

let token = "";
let data = { agents: [], jobs: [], events: [], attacks: [], network: "", intact: true };
let lastSeen = "";
let activityFilter = "";

// --- Building the page -------------------------------------------------------------

function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(props)) {
    if (name in node) node[name] = value;
    else node.setAttribute(name, value);
  }
  node.append(...children.flat().filter((child) => child !== null && child !== undefined));
  return node;
}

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

const STATUS = {
  active: ["Active", "good"],
  paused: ["Paused", "wait"],
  offered: ["Offered", ""],
  accepted: ["In progress", ""],
  checking: ["Being checked", ""],
  needs_human: ["Needs a person", "wait"],
  verified: ["Verified", "good"],
  failed: ["Failed", "bad"],
  cancelled: ["Cancelled", ""],
};

function status(key) {
  const [text, tone] = STATUS[key] ?? [key, ""];
  return el("span", { className: `status ${tone}` }, text);
}

const time = (text) => new Date(text).toLocaleTimeString([], { hour12: false });
const agentLink = (id, name) => (id ? el("a", { href: `#agents/${id}` }, name) : name);
const shortId = (id) => el("code", { title: id }, `${id.split("_")[1].slice(0, 8)}`);

function nameOf(id) {
  const agent = data.agents.find((item) => item.id === id);
  if (agent) return agent.name;
  return { operator: "Operator", network: "Network" }[id] ?? id;
}

function facts(pairs) {
  return el("dl", {}, pairs.flatMap(([name, value]) => [el("dt", {}, name), el("dd", {}, value)]));
}

function entries(items) {
  return el("ul", { className: "entries" }, items.map(([lead, ...rest]) =>
    el("li", {}, el("div", { className: "lead" }, lead), el("div", {}, rest))));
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
      el("td", {}, status(item.state))));
  const newTask = action("New task", "", () => $("task").showModal());
  return page("Jobs", newTask,
    rows.length ? table(["Job", "Value", "State"], rows)
      : "No jobs yet. Select “New task” to start one.",
    job ? jobDetail(job) : hint("Select a job to see who did it and how it was checked."));
}

function jobDetail(job) {
  const finished = ["verified", "failed", "cancelled"].includes(job.state);
  const decide = (accept) => () => ask(accept ? "Accept this work?" : "Reject this work?",
    accept ? `${job.worker.name} will gain trust.` : `${job.worker.name} will lose trust.`,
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

  return el("section", { className: "panel" },
    el("h2", {}, job.title),
    facts([
      ["State", status(job.state)],
      ["Client", agentLink(job.client.id, job.client.name)],
      ["Worker", agentLink(job.worker.id, job.worker.name)],
      ["Value", String(job.value)],
      ["Files", job.files.map((file) => `${file.name} (${file.rows} rows)`).join(", ")],
      ...(job.parent_id ? [["Part of", el("a", { href: `#jobs/${job.parent_id}` }, "a larger job")]] : []),
      ...(job.retry_of ? [["Replaces", el("a", { href: `#jobs/${job.retry_of}` }, "a failed job")]] : []),
      ...(job.review ? [["Review", `${job.review.stars} out of 5. ${job.review.comment}`]] : []),
    ]),
    buttons.length ? el("div", { className: "buttons" }, buttons) : null,
    el("h3", {}, "Submitted work"),
    job.result ? el("p", { className: "work" }, job.result.text)
      : el("p", { className: "empty" }, job.state === "checking"
        ? "Hidden until checking ends, so that checkers cannot look up the answer."
        : "Nothing submitted."),
    el("h3", {}, "Checks"),
    job.checks.length ? entries(job.checks.map((check) => [
      el("strong", {}, { pass: "Pass", fail: "Fail" }[check.verdict] ?? "Unused"),
      `${check.checker} on ${check.is_decoy ? "the copy with a planted mistake" : "the real work"}: `,
      check.reason ?? "", el("br"),
      check.is_decoy && check.verdict !== "void" ? decoyResult(check) : null,
    ])) : el("p", { className: "empty" }, ["verified", "failed", "needs_human"].includes(job.state)
      ? "No checker was available, so a person decides." : "None to show yet."),
    el("h3", {}, "Who was considered"),
    entries(considered),
    el("h3", {}, "What happened"),
    entries(story));
}

function decoyResult(check) {
  const caught = check.wrong_claims.includes(check.planted_claim);
  return el("span", { className: `status ${caught ? "good" : "bad"}` },
    `${caught ? "Caught" : "Missed"} the planted mistake in ${check.planted_claim}`);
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
  return { tab: ["agents", "jobs", "activity", "attacks"].includes(tab) ? tab : "agents", id };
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
    agents: () => agentsPage(id, data.detail), jobs: () => jobsPage(id),
    activity: activityPage, attacks: attacksPage,
  };
  $("main").replaceChildren(...pages[tab]().filter(Boolean));
  if (key && !document.contains(active)) {
    [...$("main").querySelectorAll("a, button, select")]
      .find((node) => (node.dataset.key ?? node.getAttribute("href")) === key)?.focus();
  }
}

// --- Talking to the server ---------------------------------------------------------------------

async function get(path) {
  const response = await fetch(path);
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
    const latest = { agents, jobs, attacks, detail, ...log };
    if ($("problem").dataset.kind === "connection") showProblem("");
    const seen = JSON.stringify([latest, tab, id]);
    if (seen !== lastSeen) {
      lastSeen = seen;
      data = latest;
      render();
    }
  } catch {
    showProblem("Cannot reach the server. Check that run.py is still running. Showing the last known data.", "connection");
  }
}

function showProblem(text, kind = "action") {
  $("problem").textContent = text;
  $("problem").dataset.kind = kind;
  $("problem").hidden = !text;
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
      showProblem(`Nothing was changed. ${typeof detail === "string" ? detail.replace(/\.$/, "") : "The server refused the request"}.`);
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

// --- Giving a task ---------------------------------------------------------------------------------

$("task-form").addEventListener("submit", async () => {
  const [title, reason] = [$("task-title").value.trim(), $("task-reason").value.trim()];
  const files = [];
  for (const file of $("task-files").files) {
    const added = await send("/files", { name: file.name, content: await file.text() });
    if (!added) return;
    files.push(added.id);
  }
  const job = await send("/jobs", { skill: "task.lead", title, files, value: 15, reason });
  if (job) {
    $("task-form").reset();
    location.hash = `#jobs/${job.id}`;
  }
});
$("task-cancel").addEventListener("click", () => $("task").close());

$("stop").addEventListener("click", () => ask("Stop everything?",
  "Every agent request will be refused until you resume the network.", "Stop everything",
  (reason) => send("/network/stop", { reason })));
$("resume").addEventListener("click", () => ask("Resume the network?",
  "Agents can act again. Paused agents stay paused.", "Resume network",
  (reason) => send("/network/resume", { reason })));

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
