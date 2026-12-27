"""Limits and allowed values. The reasons are explained in docs/trd.md."""

from typing import Literal

# A signed request is refused when its timestamp is further than this from now.
REQUEST_MAX_AGE_SECONDS = 60

# A request can be dated up to 60 seconds ahead, so it can stay valid for up to
# 120 seconds. Nonces must be remembered for longer than that.
NONCE_KEEP_SECONDS = REQUEST_MAX_AGE_SECONDS * 3

Skill = Literal[
    "table.analyze", "document.read", "file.change", "task.lead", "task.plan", "work.check"
]
Permission = Literal["data.read", "files.change", "job.hire", "job.work", "job.check"]

# Names the network uses for itself in the activity log.
RESERVED_NAMES = ("network", "operator", "vouch")

# --- Trust -----------------------------------------------------------------

MAX_TRUST = 100
MAX_JOB_VALUE = 20

VERIFIED_RATE = 0.2  # Points earned per point of job value, before weighting.
FAILED_RATE = -2  # Points lost per point of job value. Never weighted.
REVIEW_RATE = 0.5  # Points per star above or below 3.
MISSED_DECOY_PENALTY = -20
IMPERSONATION_PENALTY = -30

# A client below this trust has no influence on anyone's score.
MIN_CLIENT_TRUST = 20

# Jobs up to this value are open to everyone. Larger ones need trust of at
# least TRUST_PER_JOB_VALUE x value.
OPEN_JOB_VALUE = 5
TRUST_PER_JOB_VALUE = 2

# --- Discovery ---------------------------------------------------------------

# What an agent must be allowed to do before it can be hired for a skill.
# "work.check" is missing on purpose: the network picks checkers, not clients.
HIREABLE_SKILLS: dict[str, set[str]] = {
    "table.analyze": {"job.work", "data.read"},
    "document.read": {"job.work", "data.read"},
    "file.change": {"job.work", "data.read", "files.change"},  # Creates or removes files.
    "task.lead": {"job.work", "job.hire"},  # Leads a task with set questions.
    "task.plan": {"job.work", "job.hire", "data.read"},  # Plans a task typed in words.
}

# --- Checking ------------------------------------------------------------------

MIN_CHECKER_TRUST = 40

# Work of these kinds may come without evidence, such as a poem or a new file. A checker
# then only gives an opinion, so the work earns no trust.
UNPROVEN_SKILLS = ("task.plan", "file.change")
CHECKER_PERMISSIONS = {"job.check", "data.read"}
