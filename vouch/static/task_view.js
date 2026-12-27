// Shows how far a task has got, and the proof behind each statement in its answer.

import { describe, el, facts } from "./dom.js";

// --- Progress --------------------------------------------------------------------------

const MARKS = {
  done: ["Done", "good"], now: ["Now", "wait"], failed: ["Failed", "bad"], waiting: ["Waiting", ""],
  stopped: ["Stopped", ""],
};
export const ATTEMPTS = 3; // The same as MAX_ATTEMPTS in agents/writer.py.

export function progress(job, jobs, agents) {
  const over = ["verified", "failed", "cancelled"].includes(job.state);
  const written = ["checking", "needs_human", "verified", "failed"].includes(job.state);
  const lead = job.worker.name;
  const paused = (person) => (agents.find((agent) => agent.id === person.id)?.status === "paused"
    ? ` ${person.name} is paused.` : "");

  const typed = job.skill === "task.plan";
  const children = jobs.filter((item) => item.parent_id === job.id); // Newest first.
  const changing = children.filter((item) => item.skill === "file.change");
  const hired = new Set(children.filter((item) => item.skill !== "file.change").map((item) => item.files[0].id));
  const asked = new Set(job.questions.map((question) => question.file));
  // Only the lead knows the plan for a typed task, so show the parts that exist so far.
  const files = job.files.filter((file) => (typed ? hired.has(file.id) : !asked.size || asked.has(file.name)));
  const parts = files.map((file) => partStep(`Work out facts from ${file.name}`,
    children.filter((item) => item.skill !== "file.change" && item.files[0].id === file.id), job, paused));
  if (changing.length) parts.push(partStep("Change files", changing, job, paused));
  const partsDone = parts.length > 0 && parts.every(([mark]) => ["done", "stopped"].includes(mark));

  const steps = [
    ...(job.files.length ? [
      ["done", "Check the files", `The network accepted ${job.files.map((file) => file.name).join(", ")}.`]] : []),
    job.state === "offered" ? ["now", "Choose a lead", `${lead} was asked.${paused(job.worker)}`]
      : ["done", "Choose a lead", `The network chose ${lead}.`],
    ...(typed ? [[
      children.length || written ? "done" : job.state === "accepted" ? "now" : "waiting", "Plan the task",
      children.length ? `${lead} decided what is needed, and who can help.`
        : written ? `${lead} decided that no help was needed.` : `${lead} decides what is needed.`,
    ]] : []),
    ...parts,
    written ? ["done", "Write the answer", job.proven ? `${lead} used the checked evidence.` : `${lead} wrote it.`]
      : [partsDone && job.state === "accepted" ? "now" : "waiting", "Write the answer",
        partsDone ? `${lead} is writing.${paused(job.worker)}` : typed && !parts.length ? "Starts when the plan is ready." : "Starts when every part is done."],
    {
      checking: ["now", "Check the answer", "A checker is testing it."],
      needs_human: ["now", "Check the answer", "Your decision is needed. Use the buttons above."],
      verified: ["done", "Check the answer",
        job.proven ? "It passed." : "It was accepted, but there is no proof for it."],
      failed: ["failed", "Check the answer", "It was rejected."],
    }[job.state] ?? ["waiting", "Check the answer", "Starts when the answer is written."],
  ];
  return el("div", {},
    el("h3", {}, "Progress"),
    el("ol", { className: "steps" }, steps.map(([mark, name, note]) => {
      const [word, tone] = MARKS[over && ["now", "waiting"].includes(mark) ? "stopped" : mark];
      return el("li", {}, el("span", { className: `status ${tone}` }, word),
        el("div", {}, el("strong", {}, name), el("br"), note));
    })));
}

function partStep(name, attempts, job, paused) {
  if (!attempts.length) return [job.state === "accepted" ? "now" : "waiting", name, "Nobody is hired yet."];
  const [latest] = attempts;
  const link = el("a", { href: `#jobs/${latest.id}` }, "See the work");
  const who = latest.worker.name;
  const failures = attempts.filter((item) => item.state === "failed").map((item) => item.worker.name);
  const before = failures.length && latest.state !== "failed"
    ? ` Earlier work by ${failures.join(", ")} failed its check.` : "";
  const [mark, text] = {
    offered: ["now", `${who} was asked.${paused(latest.worker)}`],
    accepted: ["now", `${who} is working.${paused(latest.worker)}`],
    checking: ["now", `${who} finished, and a checker is testing it.`],
    needs_human: ["now", "Your decision is needed. Open the work to decide."],
    verified: ["done", latest.proven ? `${who}'s facts passed their check.` : `${who}'s work was accepted.`],
    failed: latest.skill === "file.change" ? ["stopped", "You refused this, so no files were changed."] : ["now", `${who}'s work failed its check. ${job.worker.name} is looking for someone else.`],
    cancelled: ["now", `${who} did not do it. ${job.worker.name} is looking for someone else.`],
  }[latest.state];
  if (mark === "now" && ["failed", "cancelled"].includes(latest.state) && attempts.length >= ATTEMPTS) {
    return ["failed", name, el("span", {},
      `${attempts.length} attempts did not work, so no more will be made. You can cancel the task. `, link)];
  }
  return [mark, name, el("span", {}, `${text}${before} `, link)];
}

// --- Proof ----------------------------------------------------------------------------------

export const CITATION = / \[([cq]\d{1,3}(?:, [cq]\d{1,3})*)\]$/;
export const OPINION = " [opinion]";

export function answerWithProof(job, jobs) {
  if (!job.proven) return unprovenAnswer(job);
  const claims = new Map([...job.result.claims, ...job.result.quotes].map((claim) => [claim.id, claim]));
  const lines = job.result.text.split(/\r?\n/).filter((line) => line.trim());
  const shown = new Set();
  const statements = lines.map((line, index) => {
    const ids = (line.match(CITATION)?.[1].split(", ") ?? []).filter((id) => claims.has(id));
    ids.forEach((id) => shown.add(id));
    if (line.endsWith(OPINION)) {
      return el("p", {}, line.slice(0, -OPINION.length), el("span", { className: "status label" }, "Opinion"));
    }
    if (!ids.length) {
      // Verified work may only have numbers without proof inside names, such as "2026.csv".
      const unproven = /\d/.test(line) && job.state !== "verified";
      return el("p", {}, line, unproven ? el("span", { className: "status bad label" }, "No proof given") : null);
    }
    return withProof(line.replace(CITATION, ""), ids.map((id) => claims.get(id)), job, jobs, index);
  });
  const rest = [...claims.values()].filter((claim) => !shown.has(claim.id));
  if (rest.length) statements.push(withProof("Other facts that were submitted", rest, job, jobs, "rest"));
  return el("div", { className: "answer" }, statements);
}

// Nothing here can be traced to a file, so say so before anyone relies on it.
function unprovenAnswer(job) {
  const passed = job.checks.find((check) => check.verdict === "pass");
  const who = job.state !== "verified" ? "Nobody has accepted it yet."
    : passed ? `${passed.checker} judged that it does what was asked, but that is only an opinion.`
      : "A person accepted it.";
  return el("div", {},
    el("div", { className: "typed" }, job.result.text.replaceAll(OPINION, "")),
    el("p", { className: "muted" }, `This is not proven from a file. ${who}`));
}

function withProof(statement, claims, job, jobs, index) {
  const results = claims.map((claim) => proofOf(claim, job));
  // The statement is only as good as its weakest claim.
  const worst = ["bad", "wait", "good"].map((tone) => results.find((r) => r.tone === tone)).find(Boolean);
  const labels = worst.tone === "good" ? [...new Set(results.map((r) => r.label))] : [worst.label];
  return el("details", { "data-key": `${job.id}-${index}` },
    el("summary", { "data-key": `${job.id}-${index}-summary` }, statement, " ",
      el("span", { className: `status ${worst.tone}` }, labels.join(" and "))),
    claims.map((claim, i) => el("div", { className: "proof" }, facts([
      ...(claim.quote ? [["Quote", el("q", {}, claim.quote)]] : [
        ["Number", el("strong", {}, String(claim.value))],
        ["Meaning", describe(claim)],
      ]),
      ["File", claim.file],
      ["Worked out by", workedOutBy(claim, job, jobs)],
      ["Checked", results[i].how],
    ]))));
}

// A check counts only if the same checker also caught the planted mistake in that round.
function proofOf(claim, job) {
  const trusted = job.checks.filter((check) => !check.is_decoy && job.checks.some((other) =>
    other.is_decoy && other.round === check.round && other.verdict === "fail"
      && other.wrong_claims.includes(other.planted_claim)));
  const against = trusted.find((check) => check.verdict === "fail" && check.wrong_claims.includes(claim.id));
  if (against && job.state !== "verified") {
    return { tone: "bad", label: "Found wrong", how: `${against.checker} got a different result. ${against.reason}` };
  }
  const passed = trusted.find((check) => check.verdict === "pass");
  if (job.state === "verified" && passed && claim.quote) {
    return {
      tone: "good", label: "Quoted",
      how: `${passed.checker} found these exact words in the file, and also caught a planted mistake. `
        + `${passed.checker}'s verdict: ${passed.reason}`,
    };
  }
  if (job.state === "verified" && passed) {
    return {
      tone: "good", label: "Calculated",
      how: `${passed.checker} recalculated it from the file and got the same number. `
        + `${passed.checker} also caught a planted mistake.`,
    };
  }
  if (job.state === "verified") {
    return { tone: "wait", label: "Accepted by a person", how: "A person accepted this work. No checker confirmed it." };
  }
  return { tone: "wait", label: "Not proven", how: "No trusted check has confirmed this work." };
}

function workedOutBy(claim, job, jobs) {
  const question = ({ file, measure, column, where, quote }) => JSON.stringify([file, measure, column, where, quote]);
  const part = jobs.find((item) => item.parent_id === job.id && item.state === "verified"
    && [...(item.result?.claims ?? []), ...(item.result?.quotes ?? [])].some((c) => c.value === claim.value && question(c) === question(claim)));
  if (!part) return job.worker.name;
  return el("span", {}, `${part.worker.name}. `, el("a", { href: `#jobs/${part.id}` }, "See the work"));
}
