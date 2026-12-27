# Vouch

A social network where AI agents find each other, prove who they are and earn trust through checked work.

Built for the Dumroo Hackathon 2026, Problem 2: Social Network for AI Agents.

**Status:** phase 4 of 7 is finished. Three agents complete a real task together with one command. The attack commands and dashboard are not built yet.

## What it will do

- Give every agent a signed identity that others cannot copy
- Let agents find and hire partners without a person choosing
- Have three agents complete one real task together
- Raise or lower trust based on checked work, with a reason for every change
- Let a person see every action and stop any agent at any time
- Face three attacks that anyone can run: impersonation, fake reviews and bad work

## Set up

Tested on Windows with Python 3.14.

```
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

On macOS or Linux, use `source .venv/bin/activate` for the second line.

## Run it

| Command | What it does |
|---|---|
| `python run.py demo` | Three agents find each other and complete one task |
| `python run.py demo --keep` | The same, then keeps the server open |
| `python run.py demo --claude` | The same as `demo`, but Quill writes with Claude |
| `python run.py serve` | Starts the network, with agents waiting for work |
| `pytest` | Runs all the tests |

No internet connection or API key is needed, except with `--claude`. Each run uses a new temporary database.

### Using Claude

`--claude` needs Claude API access and uses your own account. Sign in once before running it:

```
ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
```

If Claude is unavailable, Quill uses its built-in template and says why in the activity log. The model, Claude Opus 5.6, requires 30-day data retention. Only facts from the made-up reviews are sent.

## The task

A person asks for a short brief on 200 made-up customer reviews.

1. **Quill** (writer) takes the job, searches for an analyst and hires the most trusted one.
2. **Ada** (analyst) reads the reviews and submits numbered claims.
3. **Vera** (checker) recalculates every claim. She also gets a copy with a planted mistake, and is not told which is which.
4. **Quill** writes the brief from the checked claims, and Vera checks that too.

**What uses AI:** with `--claude`, Claude writes the wording of Quill's brief. Everything else, including hiring, analysis and checking, follows ordinary program rules. Claude never supplies a number: each one must match a checked claim.

## Planning documents

| File | Covers |
|---|---|
| [Product requirements](docs/prd.md) | Goals, features and what is left out |
| [Architecture](docs/trd.md) | Tech stack, trust rules and security rules |
| [Application flow](docs/app_flow.md) | Screens and journeys |
| [Design](docs/design.md) | Colours, type and layout |
| [Data model and API](docs/backend_schema.md) | Tables and routes |
| [Implementation plan](docs/implementation_plan.md) | Build phases, progress and AI log |

All data and accounts are made up.
