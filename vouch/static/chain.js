// Who did what for one request, in order, with an arrow for every hand-over.
// It is built from the activity log, so it shows what really happened.

import { active, el, stateOf, status } from "./dom.js";

const isLead = (job) => ["task.plan", "task.lead"].includes(job.skill);
const list = (files) => files.map((file) => file.name ?? file).join(", ");

// What an agent does in a job: while it works, and once it has finished.
function deed(job) {
  const from = list(job.files);
  if (isLead(job)) return ["is planning the work", "planned the work"];
  if (job.skill === "table.analyze") return [`is working out numbers from ${from}`, `worked out numbers from ${from}`];
  if (job.skill === "document.read") return [`is reading ${from}`, `looked for the answer in ${from}`];
  if (job.skill === "file.change") {
    const { new_files: made = [], remove_files: removed = [] } = job.result ?? {};
    const parts = [made.length ? `prepared ${list(made)}` : "", removed.length ? `asked to remove ${list(removed)}` : ""];
    return ["is preparing the files", parts.filter(Boolean).join(" and ") || "prepared the files"];
  }
  return ["is working", "did the work"];
}

const VERDICTS = {
  pass: ["checked it and agreed", "done"], fail: ["found a mistake", "bad"], unsure: ["was not sure about it", "unsure"],
};

export function chainOf(root, data) {
  const jobs = new Map(data.jobs.filter((job) => job.id === root.id || job.parent_id === root.id).map((job) => [job.id, job]));
  const nameOf = (id) => data.agents.find((agent) => agent.id === id)?.name ?? "Someone";
  const client = root.client.id ? root.client.name : "You";
  const steps = [];
  const current = new Map(); // The latest step of each job.
  const add = (job, step) => { steps.push(step); current.set(job.id, step); return step; };
  const finish = (job, state, text) => {
    const step = current.get(job.id);
    if (step?.state === "now") Object.assign(step, { state, text });
  };
  let planned = false;

  const on = {
    "job.offered": (job, event) => {
      const name = nameOf(event.details.worker_id);
      if (job === root) {
        if (!steps.length) steps.push({ who: client, state: "done", text: "asked for this" });
        add(job, { who: name, id: event.details.worker_id, job, state: "now", text: deed(job)[0], arrow: `${client} → ${name}` });
        return;
      }
      if (!planned) finish(root, "done", deed(root)[1]);
      planned = true;
      add(job, { who: name, id: event.details.worker_id, job, state: "now", text: deed(job)[0], arrow: `${root.worker.name} asks ${name} for help` });
    },
    "job.declined": (job, event) => finish(job, "bad", `could not do it. ${event.reason}`),
    "job.submitted": (job) => {
      if (job !== root || !isLead(root)) return finish(job, "done", deed(job)[1]);
      if (!planned) return finish(job, "done", "planned the work and wrote the answer");
      add(job, { who: root.worker.name, state: "done", text: "wrote the answer", arrow: `The work goes back to ${root.worker.name}` });
    },
    "check.assigned": (job, event) => {
      endCheck(job);
      const id = event.details.checker_id;
      add(job, {
        who: nameOf(id), id, state: "now", text: "is checking the work", round: event.details.round,
        arrow: `${nameOf(id)} checks ${job.worker.name}'s work`,
      });
    },
    "job.needs_human": (job) => {
      endCheck(job);
      add(job, { who: "You", state: "now", text: "need to say yes or no", arrow: `${job.worker.name}'s work needs your OK` });
    },
    "job.verified": (job, event) => (event.actor === "operator" ? decide(job, "said yes", "done") : endCheck(job)),
    "job.failed": (job, event) => {
      if (event.actor === "operator") return decide(job, "said no", "bad");
      endCheck(job);
      const last = current.get(job.id);
      if (last) last.text += ", so the work was rejected";
    },
    "job.cancelled": (job, event) => {
      finish(job, "stopped", "stopped before finishing");
      if (job === root && event.actor === "operator") {
        steps.push({ who: "You", state: "stopped", text: "stopped this request", arrow: "Stopped" });
      }
    },
  };

  function endCheck(job) {
    const step = current.get(job.id);
    if (!step?.round) return finish(job, "done", deed(job)[1]);
    const check = job.checks.find((item) => !item.is_decoy && item.round === step.round);
    const planted = job.checks.find((item) => item.is_decoy && item.round === step.round);
    if (["pass", "fail", "unsure"].includes(planted?.verdict) && !planted.wrong_claims.includes(planted.planted_claim)) {
      return finish(job, "bad", "missed the mistake we planted as a test, so this check did not count");
    }
    const [text, state] = VERDICTS[check?.verdict] ?? ["was replaced by another checker", "stopped"];
    finish(job, state, text);
  }

  function decide(job, text, state) {
    if (current.get(job.id)?.who === "You") return finish(job, state, text);
    endCheck(job);
    add(job, { who: "You", state, text, arrow: `You decide about ${job.worker.name}'s work` });
  }

  const events = data.events.filter((event) => jobs.has(event.subject)).reverse(); // Now oldest first.
  const complete = events[0]?.action === "job.offered" && events[0].subject === root.id;
  if (!complete) return null;
  for (const event of events) on[event.action]?.(jobs.get(event.subject), event);

  const waiting = steps.some((step) => step.state === "now");
  if (root.state === "accepted" && !waiting) {
    steps.push({ who: root.worker.name, id: root.worker.id, state: "now", text: "is deciding what to do next, or writing the answer", arrow: `The work goes back to ${root.worker.name}` });
  }
  if (root.state === "verified") {
    steps.push({ who: client, state: "done", text: root.client.id ? "got the work" : "got the answer", arrow: `${root.worker.name} → ${client}` });
  }
  for (const step of steps) {
    const isPaused = data.agents.some((agent) => agent.id === step.id && agent.status === "paused");
    if (step.state === "now" && data.network === "stopped") step.text = "is waiting, because everything is stopped";
    else if (step.state === "now" && isPaused) step.text = "is paused, so this is waiting";
  }
  return steps;
}

const WORDS = { done: "Done", now: "Now", bad: "Problem", unsure: "Not sure", stopped: "Stopped" };

export function chainView(root, data) {
  const steps = chainOf(root, data);
  if (!steps) return el("p", { className: "muted" }, "This is too old to show step by step.");
  return el("ol", { className: "chain" }, steps.map((step) => el("li", { className: step.state },
    step.arrow ? el("p", { className: "arrow" }, el("span", { ariaHidden: "true" }, "↓ "), step.arrow) : null,
    el("div", { className: "link" },
      el("span", { className: `face ${step.who === "You" ? "you" : ""}`, ariaHidden: "true" }, step.who[0]),
      el("p", {}, el("strong", {}, step.who), ` ${step.text} `,
        step.job ? el("a", { href: `#jobs/${step.job.id}`, ariaLabel: `See ${step.who}'s work` }, "See the work") : null),
      el("span", { className: "mark" }, WORDS[step.state])))));
}

// Every request as one card. Work in progress, the newest and the chosen one are open.
export function chainCards(data, chosen) {
  const roots = data.jobs.filter((job) => !job.parent_id);
  return roots.map((root, index) => {
    const isChosen = root.id === chosen || data.jobs.some((job) => job.id === chosen && job.parent_id === root.id);
    const chain = chainView(root, data);
    return el("article", { className: `card ${isChosen ? "chosen" : ""}` },
      el("h3", { className: "typed" }, root.instructions || root.title),
      el("p", { className: "about" }, status(stateOf(root)), " ", el("a", { href: `#jobs/${root.id}` }, "Full details")),
      active(root) || !index || isChosen ? chain
        : el("details", { "data-key": `chain-${root.id}` },
          el("summary", { "data-key": `chain-${root.id}-summary` }, "Show who did what"), chain));
  });
}
