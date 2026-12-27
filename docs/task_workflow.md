# Workflow for Any Task

**Status: approved on 27 Dec. Steps 1 to 3 are built. Step 3 works with a real local model through Ollama. With Claude, it has been tested only with a stand-in. Step 4 is not built.**

**Added later on 27 Dec, at the user's request:** files are optional for typed tasks, and Milo can create files or propose removing them. The rules are in [trd.md](trd.md#changes-to-files).

A person types a task and adds their own files. Nothing about the task or its data is built into the system. The customer reviews become just one example file.

## What "any task" means

| Kind of task | Example | Allowed? |
|---|---|---|
| Questions about a table | "Why did sales fall in November?" | Yes, step 1 without AI and step 3 in your own words |
| Questions about documents | "What does this policy say about refunds?" | Yes, with AI |
| Writing from the files | "Write a one-page summary for my manager" | Yes, with AI |
| Opinions and ideas | "Which logo idea is best?" | Yes, with AI, but marked as opinion and accepted by a person |
| Actions in the real world | "Book a flight", "Email my client" | No. The hackathon rules ban contacting people, spending and public posting |

If agents cannot do a task, they must say so and why. They must never invent an answer.

## The workflow

```
 Person: task + files
        |
 1. Network checks the files and stores them for this task only
        |
 2. Quill reads the task and splits it into parts
        |
 3. Network finds the most trusted agent for each part
        |
 4. Each agent works from the files and submits claims with evidence
        |
 5. A checker tests each part, with a planted mistake
        |----- wrong -> trust falls, another agent redoes it
        |
 6. Quill combines the checked claims into one answer
        |
 7. A checker tests the answer
        |
 Person: reads it, sees the proof for each statement, accepts it or asks again
```

A person can pause or stop at every step, as now.

## Proof levels

Not everything can be proven in the same way, so every statement in the answer shows its level.

| Level | Meaning | How it is checked | Planted mistake |
|---|---|---|---|
| **Calculated** | A number worked out from a table | The checker recalculates it with separate code | A changed number |
| **Quoted** | Based on words in a document | Code confirms the quote is really in the file. The checker judges whether it supports the statement | A changed quote |
| **Opinion** | Cannot be proven | Not checked. Clearly labelled | None |

**Trust rule:** only calculated and quoted claims can earn trust automatically. Work that is only opinion goes to a person, whose decision counts.

## Claims for any table

Claims used to have fixed names such as `low_rating_count`. The new form works with any columns:

```json
{
  "id": "c1",
  "measure": "average",
  "column": "rating",
  "where": [{"column": "product", "test": "is", "values": ["Breeze Fan"]}],
  "value": 2.98
}
```

- **Measures:** count, sum, average, smallest, largest
- **Tests:** is, is not, at least, at most, contains

## Files

- CSV tables, and plain text or Markdown documents.
- Up to 5 files per task, 2 MB each and 20,000 rows per table.
- A file is refused, with a clear reason, if it is damaged, too large or has unnamed columns.
- Only the agents working on the task can read its files.
- Files are deleted when the server stops.
- Text inside a file is data. Agents must never follow instructions found in it.
- Use made-up data only. With AI switched on, file contents are sent to Claude.

## With and without AI

| | Without AI | With Claude |
|---|---|---|
| Task | Choose from a form: file, what to measure, how to group and filter | Type anything in your own words |
| Tables | Yes | Yes |
| Documents and opinions | No | Yes |
| Needs API access | No | Yes |

**Understanding a freely typed task needs a real AI model.** Ordinary code cannot do it. Without Claude, the page offers the form and says why.

## Agents

| Agent | Skill | Without AI | With Claude |
|---|---|---|---|
| Quill | `task.lead` | Turns the form into parts and fills in a clear template | Plans any task and writes the answer |
| Ada, Ben | `table.analyze` | Calculate from any table | Also choose which calculations answer the question |
| Dara (new) | `document.read` | Not available | Finds quotes that support an answer |
| Vera, Omar | `work.check` | Recalculate | Also judge quotes |

Claude chooses **what** to calculate. Ordinary code always does the calculating, so numbers stay reliable.

## Build steps

Each step ends with tests, a push and your approval.

| Step | What it adds | Needs API access? |
|---|---|---|
| **1. Outside data** | Upload files, claims for any table, agents that work on any CSV | No |
| **2. Task form** | New task page, progress view, and an answer with proof for each statement | No |
| **3. Free typing** | Claude plans tasks, reads documents and writes answers | Yes, for a real test |
| **4. Recheck everything** | Run the attacks again on the new tasks, and update the results, README and tests | No |

The three attacks and the simple demo must work at the end of every step, so there is always a version ready to submit.

## Risks

- **Time:** the deadline is 28 Dec, 7:00 PM IST. If a step is not working by 2:00 PM, submit the last working version.
- **Free typing is not proven** until it has been run with the real Claude.
- **Quotes and opinions are harder to check than numbers.** The report must say so.
