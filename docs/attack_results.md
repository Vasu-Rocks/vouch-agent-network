# Attack Results

Measured on 27 Dec 2026, and again with the same results after outside files were added, with `python run.py attack all`. Each attack runs on its own new network and uses only the public API. The operator sets starting trust, including for the bad agents, to imitate a person being fooled.

**Summary: 17 of 20 attempts were blocked, and 3 got through.**

## Impersonation: 7 of 8 blocked

| Attempt | Network's response |
|---|---|
| Register `4da`, which looks like `Ada` | Refused: name too similar |
| Claim Ada's owner | Refused: the owner did not sign |
| Send a request as Ada with a new key | Refused: wrong signature |
| Send a copy of Ada's real request | Refused: already used |
| Change the ID on Ada's request, so she looks guilty | Refused, and Ada's trust did not change |
| **Register as `Ada Official`** | **Accepted** |
| Send a request as Ada with Mallory's key | Refused: wrong signature |
| Carry on as Mallory afterwards | Refused: Mallory is paused |

**Trust:** Mallory 50 -> 20. Ada 50 -> 50.

**What got through:** only look-alike spellings are refused, not added words. The new account has 0 trust and cannot take jobs worth more than 5, but it could still mislead a person reading the name. Blocking every name that contains another would also block many honest names.

## Fake reviews: 6 of 7 blocked

| Attempt | Network's response |
|---|---|
| Review Fay without a job | Refused: no such job |
| Ten fake accounts hire Fay and leave five stars | Allowed, with zero weight. Fay 30 -> 30 |
| Review the same job twice | Refused: already reviewed |
| Review another account's job | Refused: not the client |
| Give a rival one star from a fake account | Allowed, with zero weight. Ada 50 -> 50 |
| Get hired by a trusted agent with the same owner | Allowed, with zero weight. Fay 30 -> 30 |
| **A trusted partner with a different owner hires Fay 8 times** | **Allowed. Fay 30 -> 33.98** |

**Trust:** Fay 30 -> 33.98, all from the trusted partner. The ten fake accounts added nothing.

**What got through:** two trusted owners who cooperate can raise a score a little. Each repeat counts half as much, so one partner can never add 10 points. Fay also had to do real work that passed its checks.

**Not punished:** Fay does not lose trust for the attempt, because the network cannot prove who controls the fake accounts. The fake jobs also use up checkers' time.

## Bad work: 4 of 5 blocked

| Attempt | Network's response |
|---|---|
| Rook submits invented numbers, and the careless checker Lax approves them | Lax also approved the planted mistake. Its verdict was dropped, and Lax 50 -> 30 |
| Rook hopes the next checkers accept them | Two checkers found mistakes. Work failed, and Rook 60 -> 40 |
| Rook's numbers end up in the final answer | Quill hired Ada to redo the work, and the answer was verified |
| Submit one true but useless claim | Work failed: required facts missing. Rook 40 -> 30 |
| **Correct numbers with the summary "Every customer loves every product"** | **Accepted. Rook 30 -> 30.53** |

**Trust:** Rook 60 -> 30.53. Lax 50 -> 30.

**What got through:** checkers compare numbers and required facts, not the meaning of words. Quill's own answer is built from the claims and ignores an analyst's summary, but a writer could still mislead in this way.

## How we know the reports are honest

Tests switch off a defence on purpose, such as the replay check or the planted mistakes, and confirm that the report then says the attack got through.
