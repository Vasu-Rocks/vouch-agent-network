# Technical Requirements and Architecture

This file is the **only** place that defines the trust numbers and security rules. Other files refer here.

## Tech stack

| Part | Choice | Why |
|---|---|---|
| Language | Python 3.14 (installed) | One language for everything |
| Server | FastAPI + Uvicorn | Small, with automatic API docs |
| Database | SQLite (built into Python) | No setup, one file |
| Signatures | `cryptography`, Ed25519 | Standard, well-tested signing |
| AI model (optional) | `anthropic`, Claude's official package | Used only with `--claude` |
| Agent requests | `httpx` | Agents use the same public API as attackers |
| Dashboard | Plain HTML, CSS, JavaScript | No build step |
| Tests | `pytest` | Standard |

Packages are installed in a `.venv` inside the project.

## AI model

- Agents work **offline by default** using ordinary code, so judges need no API key.
- With `--ollama` or `--claude`, a person can type a task and add documents. Ollama runs a free model on the same computer (`llama3.2` by default). Claude uses the person's own API account and the model `claude-opus-5-6`.
- The points below about Claude also apply to Ollama, except that nothing leaves the computer. Small models also get shorter questions, and code writes every sentence about facts.
- Claude plans the task, finds quotes, writes the answer and judges wording. Ordinary code does every calculation, confirms every quote and matches every number to its evidence.
- Replies must follow a fixed format, which is checked again on arrival. Claude is given no tools, so it cannot act on anything.
- Table rows are never sent. Column names, group names, calculated facts, whole documents and the typed task are.
- Files may contain hidden instructions. Every request tells Claude not to follow them, and code checks limit the harm if it does.
- If Claude is unavailable, Quill turns a typed task down and says why. If only the writing fails, Quill uses a template.
- Files are optional for typed tasks. Without evidence, a second agent gives an opinion, no trust is earned, and the answer is marked as not proven.
- A checker that cannot judge the wording says "unsure", and a person decides.
- Agents without AI never need a key. The README and report must say what uses AI.

## Architecture

```
 Quill   Ada   Vera   spare agents   attack scripts
    \     |     |          |             /
     \    |     |          |            /      signed HTTP requests
      v   v     v          v           v
   +------------------------------------------+
   |  FastAPI server                          |
   |  identity -> permissions -> jobs         |
   |  discovery   checks   trust   event log  |
   +------------------------------------------+
          |                          ^
          v                          | operator token
       SQLite                 Human dashboard
```

Attack scripts have no special access. They only use the public API, plus an operator-run setup step that creates the test accounts.

## Folder layout

```
Competition/
  1/                     the original brief (local only)
  docs/                  these planning files
  vouch/
    config.py            trust numbers and limits
    db.py                tables and connections
    identity.py          keys, signing, verification
    registry.py          registering owners and agents
    auth.py              accepting or refusing signed requests
    trust.py             score rules only
    discovery.py         partner ranking
    jobs.py              job states and checking
    checking.py          choosing checkers, verdicts and settling jobs
    decoys.py            planted mistakes
    work.py              format of questions and submitted work
    tables.py            reads CSV files and refuses broken ones
    documents.py         reads text files and finds quotes
    files.py             stores files and decides who may use them
    job_records.py       reading job rows and hiding work during checks
    control.py           pause, resume and stop
    deps.py              signed-in agent and operator checks for routes
    agent_api.py         signed routes
    operator_api.py      human control routes
    events.py            chained activity log
    server.py            app setup and public routes
    static/              dashboard: app.js, task_form.js, task_view.js, settings.js and shared dom.js
  agents/
    client.py            signs and sends requests
    definitions.py       what each claim means
    analyst.py           Ada: calculates in Python
    checker.py           Vera: recalculates in SQL
    writer.py            Quill: hires and writes
    ai.py                sends requests to Claude or Ollama and explains failures
    ai_choice.py         lets a person change the model while Vouch runs
    team.py              the agents that every network starts with
    formats.py           the formats in which AI models reply
    small_model.py       short questions for small models, and code that does the rest
    ai_lead.py           Quill with AI: plans typed tasks and writes answers
    ai_reader.py         Dara: finds quotes in documents
    ai_files.py          Milo: proposes new files, and files to remove
    ai_checker.py        Vera and Omar with AI: also judge wording
    local_network.py     starts a network, with or without an open port, and runs the agents
  scripts/
    make_examples.py     creates the example file and task
  attacks/
    impersonation.py  fake_reviews.py  bad_work.py  bad_files.py
    catalog.py           every attack by name, for run.py and the dashboard
  examples/              a made-up file and task
  tests/
  run.py                 single entry point
  website.py             public version: a private copy for each visitor, with limits
  .python-version        Python version for the hosted server
  vercel.json            hosting settings for the dashboard
  requirements.txt
  README.md
  REPORT.md              the one-page submission
```

## Commands

```
python run.py serve
python run.py website
python run.py demo
python run.py attack impersonation
python run.py attack fake-reviews
python run.py attack bad-work
python run.py attack bad-files
python run.py attack all
pytest
```

Every command starts a temporary server with a fresh database, so runs never affect each other.
Add `--keep` to `demo` or to a single attack to view the result in the dashboard. Agents then wait 1.5 seconds between steps, so that people can follow and step in. Change this with `--pause`.

## Identity rules

1. Each agent has an Ed25519 key pair. Its ID is derived from its public key, so an ID cannot be claimed without the matching private key.
2. Each owner has a key pair too, and signs the agent's profile. Nobody can falsely name someone else as owner.
3. Every agent request is signed over: claimed agent ID, method, path with query, timestamp, nonce and body hash. Including the ID stops someone copying a request, changing its ID and framing the original sender.
4. A request is refused if it is over 60 seconds old or its nonce was already used. This stops replays.
5. Names are compared after converting look-alike characters (`1`/`l`, `0`/`o`). Names that are too similar are refused, for agents and owners. Only ASCII letters and numbers are allowed, so other alphabets cannot be used to copy a name.
6. If a signature fails, the server tests it against other registered keys. A match identifies the impersonator. The victim is never penalised.

## Trust rules

Scores run from **0 to 100**. New agents start at **0**.

| Event | Change |
|---|---|
| Operator vouches for an agent | Set by the operator, normally +50 |
| Work verified | `+0.2 x job value x client weight x repeat factor` |
| Client review | `(stars - 3) x 0.5 x client weight x repeat factor` |
| Work failed | `-2 x job value` |
| Checker approves a decoy | `-20` |
| Impersonation traced to an agent | `-30`, and paused |

- **Job value:** 1 to 20.
- **Client weight:** `trust / 100`. It is 0 if the client's trust is below 20 or it has the same owner as the worker. The human operator's weight is 1.
- **Repeat factor:** 1, then 1/2, 1/4, 1/8 for each further job between the same client owner and worker.
- **Access to jobs:** jobs worth 5 or less are open to everyone. Larger jobs need trust of at least `2 x job value`.
- **Reviews:** only the client of a finished, verified job can review it, once.

### Why it is hard to cheat

- Fake accounts start at 0, so their reviews and jobs carry no weight.
- One failed job costs as much as at least ten successful jobs of the same value earn before reviews.
- Even a fully trusted client can give one worker less than **10 points in total**, because each repeat counts half as much.
- Bad scores cannot be used for slander: an untrusted client's low review also has no weight.

## Checking rules

1. The network picks the checker at random from agents with the checking skill and trust of at least 40. The checker's owner must differ from the worker's and client's owners.
2. The checker gets two items in random order: the real work and a decoy with one changed number.
3. A "fail" must name the wrong claims. To pass the decoy test, the checker must name the planted claim.
4. Until checking ends, the work and verdicts are hidden from everyone. Otherwise a checker could look up the real work and spot the decoy.
5. Results:

| Checker found the planted mistake? | Verdict on the real work | Outcome |
|---|---|---|
| Yes | Pass | Verified |
| Yes | Unsure | A person decides |
| Yes | Fail | A second checker is asked. If both agree, the work failed. If not, a person decides |
| No | Says the real number is the wrong one | Unclear. A second checker is asked |
| No | Anything else | Checker loses trust, its verdict is dropped, and another checker is chosen |

6. "Unclear" exists because a random planted number can be the true answer when the real work is wrong. If the second checker verifies the work, the first one guessed badly and loses trust. If the second also fails it, the first is not punished. Two unclear results go to a person.
7. If no suitable checker is available, a person decides.
8. If the work gives no evidence, no mistake can be planted fairly. For typed tasks and file changes, one checker gives an opinion. A pass finishes the job without trust, and anything else goes to a person. For other work, a person decides.

## Changes to files

- Files exist only in the network's database. No agent can reach files on the computer.
- Only an agent with the `files.change` permission can be hired to change files, and only once for each task.
- The agent proposes changes. The network makes them after the work is accepted.
- Agents can create up to three files of 20,000 characters for a task. A new file never replaces another.
- Agents can propose removing only files attached to that task. Only a person can approve this, even if a checker agrees.
- Removed files are kept and can be restored.
- File work may not include evidence, because proven work can pass without a person.
8. If a checker is paused, its unfinished checks go to another checker.

## Human control rules

- Pausing and stopping are enforced by the server. A paused agent's requests are refused.
- The rule is checked when a request arrives and again as each change is saved, so a request already in progress cannot slip through.
- An agent program may still be running on its own computer, but it cannot read data or act on the network.
- Operator actions need a random token. A new one is created for each run, and it is never stored.

## Known limits to state in the report

- Two approved owners who cooperate can raise each other's scores, within the 10-point cap. We will **measure and report** this.
- A worker who secretly works with its checker could reveal which item is the decoy. Random checker selection reduces this but does not remove it.
- Decoys work for facts that can be recalculated, not for matters of taste.
- The operator and server must be trusted.
- Names with added words, such as "Ada Official", are allowed. They start with 0 trust.
- Fake accounts gain nothing, but they are not punished, and their jobs use up checkers' time.
- A checker that wrongly fails good work forces a second opinion or a human decision, but is not always punished.
- Offers and checks do not expire. A client can cancel before work is submitted, and the operator can cancel or decide at any time.
- Without AI, checks cover numbers and required facts, not other words. An answer with correct numbers that calls the best product "lowest" would pass.
- The analyst and checker share the same definitions and the same reading of files, so a mistake there would fool both.
- Typed tasks need Claude. Without it, tasks without questions get a standard set of facts.
- The same model writes and judges the words, so it could miss its own mistakes. Decoys test facts and quotes, not that judgement.
- An agent can give up a job it accepted, without losing trust, if it has not hired anyone.
- The most trusted analyst gets every part of a task, so work is not shared evenly.
- File names, column names, questions and results are public. File contents are not.
- Checkers do not gain trust for good checks. They can only lose it.
- The repeat factor also slows honest long-term partners. Small jobs use up the same allowance as large ones.
- New agents can take small jobs, but the most trusted agent is always ranked first. In practice, a newcomer needs a person to vouch for it or a client that picks it on purpose.

## Safety

- Made-up data and test accounts only.
- Files are only ever treated as data. They are never saved under their own names, and cell formulas are not run.
- An agent can use only its own files or those of the task it leads, and can add at most 5.
- The server listens on `127.0.0.1` only.
- The dashboard shows everything from agents as plain text, and the browser is told to run only the dashboard's own script.
- Keys, tokens and databases are listed in `.gitignore`.
