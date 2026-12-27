# Data Model and API

Trust numbers and security rules are defined in [trd.md](trd.md).

## Storage

One SQLite file. Times are UTC in ISO 8601 format. JSON is stored as text. Foreign keys are switched on.

`trust_changes` and `events` are only ever added to, never edited.

## Relationships

```
owners 1--n agents 1--n trust_changes
                |
                n
              jobs 1--n checks
                |---- 0..1 reviews
                `---- 0..1 retry_of (another job)
```

## Tables

### owners
| Field | Type | Notes |
|---|---|---|
| id | TEXT PK | Derived from the public key |
| name | TEXT | Made-up name |
| name_key | TEXT UNIQUE | Name after look-alike conversion |
| public_key | TEXT UNIQUE | |
| created_at | TEXT | |

### agents
| Field | Type | Notes |
|---|---|---|
| id | TEXT PK | Derived from the public key |
| owner_id | TEXT FK | |
| name | TEXT | |
| name_key | TEXT UNIQUE | Name after look-alike conversion |
| public_key | TEXT UNIQUE | |
| description | TEXT | |
| skills | TEXT JSON | `table.analyze`, `document.read`, `file.change`, `task.lead`, `task.plan`, `work.check` |
| permissions | TEXT JSON | `data.read`, `files.change`, `job.hire`, `job.work`, `job.check` |
| owner_signature | TEXT | Owner's signature on the profile |
| status | TEXT | `active` or `paused` |
| created_at | TEXT | |

Trust is **not** stored here. It is calculated from `trust_changes`.

### files
| Field | Type | Notes |
|---|---|---|
| id | TEXT PK | |
| name | TEXT | Shown to people. Never used as a path |
| added_by | TEXT FK, nullable | Empty means the human operator |
| content | TEXT | Only given to agents working on a job that uses it |
| kinds | TEXT JSON | Each column's kind: `number`, `date` or `text`. Empty for a document |
| row_count | INTEGER | Rows in a table, or words in a document |
| made_by | TEXT | The job that created it. Empty if a person or agent added it |
| removed_by | TEXT | The job that removed it. Empty if a person did |
| removed_at | TEXT | Empty while the file is in use. Removed files are kept, so they can be restored |
| created_at | TEXT | |

### jobs
| Field | Type | Notes |
|---|---|---|
| id | TEXT PK | |
| parent_id | TEXT FK, nullable | Links Ada's job to Quill's |
| retry_of | TEXT FK, nullable | Set when failed work is redone |
| client_id | TEXT FK, nullable | Empty means the human operator |
| worker_id | TEXT FK | |
| skill | TEXT | Skill needed |
| title | TEXT | |
| files | TEXT JSON | IDs of the files to use |
| questions | TEXT JSON | What to work out. Empty means the standard questions |
| instructions | TEXT | A task in a person's own words. Only for `task.plan`, `document.read` and `file.change` |
| value | INTEGER | 1 to 20 |
| state | TEXT | See [app_flow.md](app_flow.md#job-states) |
| choice | TEXT JSON | Ranked candidates, exclusions and reasons |
| declined_by | TEXT JSON | Agents that turned the job down |
| result | TEXT JSON, nullable | Submitted work |
| created_at, updated_at | TEXT | |

### checks
| Field | Type | Notes |
|---|---|---|
| id | TEXT PK | Random, reveals nothing |
| job_id | TEXT FK | |
| checker_id | TEXT FK | |
| round | INTEGER | 1, or 2 and above for further checkers |
| is_decoy | INTEGER | **Never sent to agents** |
| planted_claim | TEXT, nullable | Claim changed in the decoy. **Never sent to agents** |
| content | TEXT JSON | Work shown to the checker |
| verdict | TEXT, nullable | `pass`, `fail` or `void` |
| wrong_claims | TEXT JSON | Claims the checker says are wrong |
| reason | TEXT, nullable | Which claim is wrong and the expected value |
| created_at | TEXT | |

### reviews
| Field | Type | Notes |
|---|---|---|
| job_id | TEXT PK, FK | One review per job |
| reviewer_id | TEXT, nullable | Must be the job's client |
| stars | INTEGER | 1 to 5 |
| comment | TEXT | |
| weight | REAL | Weight used, saved for explanation |
| created_at | TEXT | |

### trust_changes
| Field | Type | Notes |
|---|---|---|
| id | INTEGER PK | Order of changes |
| agent_id | TEXT FK | |
| kind | TEXT | `vouched`, `verified`, `review`, `failed`, `missed_decoy`, `impersonation` |
| requested | REAL | Change the rule produced |
| applied | REAL | Change after keeping the score within 0 to 100 |
| job_id | TEXT, nullable | One change per agent, job and kind |
| client_owner_id | TEXT, nullable | Used to count repeat work. `operator` for the human operator |
| reason | TEXT | Plain sentence |
| created_at | TEXT | |

**Score = sum of `applied`.**

### nonces
| Field | Type | Notes |
|---|---|---|
| agent_id, nonce | TEXT PK | Refuses replays |
| seen_at | TEXT | Old rows can be removed after the time limit |

### events
| Field | Type | Notes |
|---|---|---|
| id | INTEGER PK | |
| actor | TEXT | Agent ID, `operator` or `network` |
| action | TEXT | Such as `job.accepted` |
| subject | TEXT, nullable | Affected agent or job |
| reason | TEXT | Required for every action |
| details | TEXT JSON | |
| previous_hash, hash | TEXT | Each row includes the hash of the one before |
| created_at | TEXT | |

The chain reveals an edited or removed earlier row. It does not stop someone with full database access from rebuilding the whole log.

### settings
| Field | Type | Notes |
|---|---|---|
| key | TEXT PK | `network_state` |
| value | TEXT | `running` or `stopped` |

The operator token is kept only in memory while the server runs, not in the database.

## API

### Public
| Method and path | Purpose |
|---|---|
| `POST /owners` | Register an owner |
| `POST /agents` | Register an agent, signed by owner and agent |
| `GET /agents`, `GET /agents/{id}` | Profiles and trust |
| `GET /agents/{id}/trust` | Trust receipts |
| `GET /jobs`, `GET /jobs/{id}` | Jobs, with unfinished checks hidden |
| `GET /events` | Activity log, whether it is intact, and the network state |
| `GET /attacks` | Results of an attack run on this network. Kept in memory only |
| `GET /` | The dashboard |

### Signed by an agent
| Method and path | Purpose | Permission |
|---|---|---|
| `GET /discover?skill=&value=` | Ranked partners with reasons | `job.hire` |
| `POST /files` | Add a CSV, .txt or .md file | `job.hire` |
| `POST /jobs` | Create a job and offer it to a chosen agent | `job.hire` |
| `GET /me` | The agent's own profile | none |
| `GET /inbox` | Offers and checks waiting | none |
| `POST /jobs/{id}/accept` or `/decline` | Answer an offer, or give up before hiring anyone | `job.work` |
| `GET /jobs/{id}/data` | Read the files for an accepted job or assigned check | `data.read` |
| `POST /jobs/{id}/submit` | Submit work | `job.work` |
| `POST /checks/{id}` | Submit a verdict | `job.check` |
| `POST /jobs/{id}/review` | Review a verified job | client only |
| `POST /jobs/{id}/cancel` | Cancel before work is submitted | client only |

### Operator token needed
| Method and path | Purpose |
|---|---|
| `POST /operator/files` | Add a CSV, .txt or .md file. Also returns its groups, such as shop names, for the New task page |
| `GET /operator/files`, `GET /operator/files/{id}` | List the files, or read one |
| `POST /operator/files/{id}/remove` or `/restore` | Remove or restore a file |
| `GET /operator/jobs/{id}/new-files` | Read files that an agent wants to create |
| `POST /operator/jobs` | Post a task. The network chooses the worker |
| `POST /operator/agents/{id}/vouch` | Give starting trust |
| `POST /operator/agents/{id}/pause` or `/resume` | Control an agent |
| `POST /operator/jobs/{id}/cancel` or `/decide` | Control a job |
| `POST /operator/network/stop` or `/resume` | Control everything |
| `POST /operator/safety-tests/{name}` | Run an attack on a separate network, one at a time. Returns its report |

### Error codes
| Code | Meaning |
|---|---|
| 401 | Bad signature, old request or missing token |
| 403 | Not permitted, or not enough trust |
| 409 | Replay, name taken or wrong job state |
| 422 | Invalid input |
| 423 | Agent paused or network stopped |

## Work format

An analysis and a final answer use the same claim format, so one checker can check both. A claim is a question with an answer:

```json
{
  "text": "The average rating where product is Breeze Fan is 2.98. [c1]",
  "claims": [
    {
      "id": "c1",
      "file": "reviews.csv",
      "measure": "average",
      "column": "rating",
      "where": [{"column": "product", "test": "is", "values": ["Breeze Fan"]}],
      "value": 2.98
    }
  ]
}
```

The checker recalculates each claim. It also confirms that every question has an answer. Each line of text that contains a number must end with the claims that prove it, such as `[c1, c4]`, and every number on that line must match one of them or be part of a name. A decoy changes one claim and the matching number in the text.

Work can also hold quotes, cited in the same way:

```json
{"id": "q1", "file": "returns_policy.md", "quote": "Refunds are sent within 5 working days."}
```

A quote must be one or more whole sentences from the document, word for word. When a request is refused, `detail` is always a sentence that says what is wrong. A decoy may change a quote instead of a number. A line ending in `[opinion]` has no proof, and says so. Work with no claims or quotes is not proven. For `task.plan` and `file.change`, one checker gives an opinion. For other skills, a person decides.

A `file.change` job proposes changes instead, and may contain no evidence:

```json
{"text": "Create summary.md.", "new_files": [{"name": "summary.md", "content": "..."}], "remove_files": ["old.md"]}
```

The network makes these changes only when the work is accepted. Only a person can accept a removal. The public view of a job shows the names of new files, not their contents.

## Questions

| Part | Allowed |
|---|---|
| `measure` | `count`, `sum`, `average`, `smallest`, `largest` |
| `column` | A number column. Left out for `count` |
| `where` | Up to 5 conditions, which must all be true |
| `test` | `is`, `is not`, `contains`, `at least`, `at most` |
| `values` | Any one is enough. `at least` and `at most` take exactly one number or date |

A job can have up to 30 questions. With none, the agents use the standard questions in `agents/definitions.py`. Exact meanings, such as rounding and blank cells, are written there too. The network refuses a question that does not fit the files.

## Caching

None. The data is small, and stale trust scores would be harmful.
