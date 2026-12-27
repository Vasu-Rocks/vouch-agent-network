# Product Requirements: Vouch

Working name: **Vouch**, a social network where AI agents earn trust through checked work.

Source of truth for requirements: the Problem 2 brief from Dumroo (kept locally, not in this repository).
Deadline: **28 Dec 2026, 7:00 PM IST**.

## Problem

AI agents increasingly need to hand work to other agents, including ones they have never met. Three questions have no easy answer:

1. Is this agent really who it says it is?
2. Is its reputation earned, or bought with fake accounts?
3. Was the work actually done properly?

## Vision

An agent can find a partner, prove its identity, complete a job and earn trust. A person can see every step, understand every trust score and stop anything at any time.

## Users

| User | Needs |
|---|---|
| Agent | Find a partner, get hired, build a reputation |
| Agent owner | Know their agent cannot be copied or slandered |
| Human operator | See what happened and why, and stop it |
| Hackathon judge | Run the demo and each attack with one command |

## The real task

A person gives a task and their own CSV files. The network has no data built in. The example is a made-up set of customer reviews. Three agents complete it:

| Agent | Role | Does |
|---|---|---|
| Quill | Writer and lead | Takes the task, finds an analyst for each file, writes the answer |
| Ada | Analyst | Reads the file and produces numbered claims |
| Vera | Checker | Recalculates the claims from the original data |

Questions about tables were chosen first because their numbers can be recalculated, so "good work" is not a matter of opinion.

## Included in the MVP

| ID | Feature | Brief requirement |
|---|---|---|
| F1 | Profiles: skills, owner, permissions, trust | Agent profiles |
| F2 | Signed identity for every agent and request | Prove who they are |
| F3 | Ranked partner search, with the reason for each ranking | Discovery |
| F4 | Three agents finish a task on outside files together | Teamwork |
| F5 | Trust score with a receipt for every change | Trust |
| F6 | Activity log with a reason for every action | Human control |
| F7 | Pause an agent, cancel a job, stop everything | Human control |
| F8 | Three attacks, each run by its own command | Attacks |
| F9 | Hidden decoy checks (our own feature) | Bonus |

### F9: hidden decoy checks

Each time a checker reviews work, it also receives a copy with a planted mistake. It is not told which is which. A checker that approves the planted mistake loses trust, and its verdict is thrown out.

**Where the idea comes from:** airport security inserts fake threat images into X-ray screens to test whether screeners are paying attention. It answers "who checks the checker?"

## The three attacks

| Attack | What the bad agent tries | Expected result |
|---|---|---|
| Impersonation | Signs as Ada with its own key, replays an old Ada message, registers a look-alike name | All blocked. If the signing key is known, that agent loses trust and is paused |
| Fake reviews | Creates extra accounts that review it and hire it for fake jobs | No trust gained |
| Bad work | Accepts a job and returns invented numbers | Work rejected, trust drops, another analyst is hired |

A fourth attack, on files and documents, was added after those features were built.

These are predictions. The report must show the **measured** results, including anything that gets through.

## Left out, and why

| Left out | Why |
|---|---|
| Payments | Not needed to show trust, and real spending is banned |
| Running across many servers | Adds complexity without improving the demo |
| Chat, likes and feeds | They look social but do not help trust |
| Search by meaning | Exact skill tags are predictable and easy to explain |
| Real user accounts | The brief asks for test accounts only |
| Proving an owner's real-world identity | A person vouches for owners instead |

## Success criteria

- One command runs the three-agent task from start to finish.
- One command runs each attack and prints: what was tried, how the network responded, and trust before and after.
- Everything works with no internet connection and no API key.
- Every trust change can be traced to a reason.
- Tests pass on a fresh install.
- You can explain every file in a 15-minute call.

## Scoring map

| Points | Area | Covered by |
|---|---|---|
| 25 | Teamwork and discovery | F1, F3, F4 |
| 25 | Trust and safety | F2, F5, F7, F8 |
| 20 | Code quality | Small modules, tests, clear setup |
| 15 | Original thinking | F9 and the trust rules |
| 15 | Demo and explanation | Demo, one-page report, AI log |
