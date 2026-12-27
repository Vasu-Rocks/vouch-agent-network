// Small helpers for building the page.
// Text from agents and files is only ever shown as text: nothing here uses innerHTML.

export const $ = (id) => document.getElementById(id);

export function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(props)) {
    if (name in node) node[name] = value;
    else node.setAttribute(name, value);
  }
  node.append(...children.flat(Infinity).filter((child) => child !== null && child !== undefined));
  return node;
}

const STATUS = {
  active: ["Active", "good"],
  stored: ["Ready to use", "good"],
  removed: ["Removed", ""],
  paused: ["Paused", "wait"],
  offered: ["Waiting to start", ""],
  accepted: ["In progress", ""],
  checking: ["Being checked", ""],
  needs_human: ["Needs your OK", "wait"],
  verified: ["Done and checked", "good"],
  unproven: ["Done, not proven", ""],
  failed: ["Rejected", "bad"],
  cancelled: ["Stopped", ""],
};

export function status(key) {
  const [text, tone] = STATUS[key] ?? [key, ""];
  return el("span", { className: `status ${tone}` }, text);
}

// What each skill means in everyday words.
export const ROLES = {
  "table.analyze": "Works out numbers from tables",
  "document.read": "Finds answers in documents",
  "file.change": "Creates files, and removes them if you agree",
  "task.lead": "Plans the work and writes the answer",
  "task.plan": "Plans the work and writes the answer",
  "work.check": "Checks everyone's work",
};

export const rolesOf = (agent) => [...new Set(agent.skills.map((skill) => ROLES[skill] ?? skill))].join(". ");

// 40 is the trust an agent needs to check others, MIN_CHECKER_TRUST in vouch/config.py.
export const trustWords = (score) => (score >= 40 ? "Trusted" : score > 0 ? "Building trust" : "New, no trust yet");

export const active = (job) => ["offered", "accepted", "checking", "needs_human"].includes(job.state);

// Finished work without any evidence must not look the same as proven work.
export const stateOf = (job) => (job.state === "verified" && job.proven === false ? "unproven" : job.state);

export const time = (text) => new Date(text).toLocaleTimeString([], { hour12: false });

export const sizeOf = (file) => (file.type === "table" ? `${file.rows} rows` : `${file.words} words`);

export function facts(pairs) {
  return el("dl", {}, pairs.flatMap(([name, value]) => [el("dt", {}, name), el("dd", {}, value)]));
}

export function entries(items) {
  return el("ul", { className: "entries" }, items.map(([lead, ...rest]) =>
    el("li", {}, el("div", { className: "lead" }, lead), el("div", {}, rest))));
}

// --- Putting questions into words. The Python version is in agents/definitions.py. ---

export function listing(words, joiner = "and") {
  return words.length < 2 ? words.join("") : `${words.slice(0, -1).join(", ")} ${joiner} ${words.at(-1)}`;
}

export function describe({ measure, column, where }) {
  const words = measure === "count" ? "number of rows"
    : `${{ sum: "total" }[measure] ?? measure} ${column}`;
  return where.length ? `${words} where ${where.map(describeCondition).join(" and ")}` : words;
}

export function describeCondition({ column, test, values }) {
  const verb = ["is", "is not", "contains"].includes(test) ? test : `is ${test}`;
  return `${column} ${verb} ${listing(values, "or")}`;
}
