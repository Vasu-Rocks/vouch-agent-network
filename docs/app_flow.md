# Application Flow

## Screens

One dashboard with a top bar and six tabs. **Home** is enough for everyday use. The other tabs show the detail behind it.

```
Top bar: Vouch | network status | STOP EVERYTHING
  |-- Home          ask, approve, read answers (default)
  |-- Files         files in the network: read, download, remove or restore
  |-- Team          every agent
  |     `-- Agent detail: profile, trust receipts, pause
  |-- Safety tests  run an attack on a separate copy, and see the result
  |-- All work      every job, including parts of a request
  |     `-- Job detail: timeline, work, checks, cancel or decide
  `-- History       full log with reasons
```

### Home
Made for people with no technical knowledge. From top to bottom:

1. **What do you need?** One box to type in, an optional file, and **Start**. Without an AI model there is no box, and the team works out the main facts in a table.
2. **Waiting for your OK.** A plain question, such as "Can Milo remove notes.md?", with what will change and two buttons. A banner on every tab says when something is waiting.
3. **Your requests.** While the team works: one sentence on what is happening, four steps (Plan, Work, Write, Check), and the chain of who did what. After that: the answer, files to download, and how far to trust it.
4. **Your team.** What each agent does, its trust in words, and if it is working.

| Label on an answer | Meaning |
|---|---|
| Checked against your files | A checker confirmed the facts, and also caught a planted mistake |
| Written by AI and not proven | There is no evidence for it, so the person should read it first |
| You approved this | The checkers were not sure, and a person accepted it |
| Rejected | It failed its check, or a person refused it |

Decisions on Home are logged with a standard reason, so one click is enough. "How do we know this is right?" opens the full proof.

### Team
A list showing name, owner, skills, trust and status. Selecting one opens its detail.

### Agent detail
- Profile: skills, owner, permissions, short ID
- Trust receipts: every change, its reason and the related job
- Button: **Pause** or **Resume**

### All work
Each request is one card with a chain, in the order things happened, such as You → Quill → Ada → Vera → Quill → Vera → You. Every step says who did what, and is marked Now, Done, Problem, Not sure or Stopped. The line between two steps says who passed the work to whom. Unfinished requests and the newest one are open, and the others open with **Show who did what**. Home shows the same chain. Selecting **See the work** or **Full details** opens the job's detail.

**New task, with all options** opens a page to add up to 5 files, or none for a typed task. Then type a task in your own words, which needs an AI model, or choose calculations.

A task's detail shows:
- **Progress:** each step from checking the files to checking the answer, with who is doing it.
- **Answer:** selecting a statement shows each number behind it, its meaning, its file, who worked it out and how it was checked.

| Label on a statement | Meaning |
|---|---|
| Calculated | A checker recalculated it and also caught a planted mistake |
| Quoted | The exact words are in the document. The proof says whether the wording was judged too |
| Opinion | Advice or a view that evidence cannot prove |
| Accepted by a person | No checker confirmed it, but a person accepted the work |
| Not proven | Nothing has confirmed it |
| Found wrong | A checker got a different result |
| No proof given | The line has a number but cites nothing |

### Job detail
- Why this worker was chosen, including who else was considered
- Submitted work
- Checker verdicts. The decoy is revealed only after checking ends
- Buttons: **Cancel job**; or **Accept work** / **Reject work** when a person must decide

### Files

Every file you added or an agent made for you, including removed ones. Selecting one shows its contents, with buttons to download, remove or restore it. Only the operator can see this page.

If an agent wants to change files, its job shows the proposed changes, with **Accept work** and **Reject work**. A task without proof is shown as **Done, not proven**, not as verified.

### History
Newest first: time, agent, action, reason. Filter by agent. Shows whether the log is intact.

### Safety tests
One card for each attack, with a button to run it. Each run uses a separate temporary network, so the real one is not touched. The result shows how many tricks were stopped, names any that were not, and opens to show every response and trust before and after.

## Button behaviour

| Button | Confirms first? | Result |
|---|---|---|
| Start, on Home | No | The network checks the files, chooses a lead and offers it the job |
| Yes or No, on Home | No, the question is the confirmation | Job settles as verified or failed |
| Run this test | No | An attack runs on a separate network |
| Stop everything | Yes | All agent requests are refused until resumed |
| Start again | Yes | Requests accepted again. Paused agents stay paused |
| Pause agent | No, easily undone | That agent's requests are refused |
| Cancel job | Yes | Job ends with no trust change |
| Accept or reject work | Yes | Job settles as verified or failed |

Every button records an event with a reason. Pause uses a standard one, so that it takes a single click. A failed action shows a clear message and changes nothing.

## Operator sign-in

`run.py serve` prints a local link containing the token after `#`, which browsers do not send to the server. Without the token, the dashboard can be viewed but its controls are disabled.

## Journey 1: three agents complete a task

1. A person adds files and gives a task. A broken file is refused with a reason.
2. The network ranks leads and offers the job to Quill.
3. Quill accepts, makes one part for each file, and searches for an analyst.
4. The network returns ranked analysts with reasons. Quill hires Ada.
5. Ada reads the file and submits numbered claims.
6. Vera checks Ada's work and a decoy, in random order. The work is verified, and Ada gains trust.
7. When every part is verified, Quill reviews Ada and writes the answer from her claims.
8. Vera checks the answer and a decoy. The answer is verified, and Quill gains trust.
9. The person reads the answer and sees who did what.

## Journey 2: impersonation

1. Mallory sends a request as Ada, signed with Mallory's key. It is refused.
2. The server matches the signature to Mallory, who loses trust and is paused.
3. A captured Ada request is sent again. It is refused as a replay.
4. A new account tries the name "Ada" with look-alike characters. It is refused.
5. Ada's trust is unchanged.

## Journey 3: fake reviews

1. Fay creates ten extra accounts under several made-up owners.
2. They review Fay without a finished job. The reviews are refused.
3. They hire Fay for small jobs and leave five stars. The reviews are recorded with zero weight.
4. Fay's trust does not rise.

## Journey 4: bad work

1. Rook has the highest analyst score, so Quill hires it.
2. Rook submits invented numbers.
3. Vera finds the errors, and a second checker agrees.
4. Rook loses trust, and the job is marked as failed.
5. Quill searches again. Ada now ranks first and completes the job.

## Journey 5: human stop

1. The operator pauses Ada during a job. Her next request is refused.
2. The operator selects **Stop everything**. All agents are refused.
3. The operator resumes, and work can continue.

## Job states

```
offered -> accepted -> checking -> verified
                          |-----> failed
                          `-----> needs_human -> verified or failed

Any unfinished state -> cancelled, along with any unfinished jobs that were part of it
Offer declined -> offered to the next ranked agent, or cancelled if there is none
```
