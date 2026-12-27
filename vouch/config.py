"""Limits and allowed values. The reasons are explained in docs/trd.md."""

from typing import Literal

# A signed request is refused when its timestamp is further than this from now.
REQUEST_MAX_AGE_SECONDS = 60

# A request can be dated up to 60 seconds ahead, so it can stay valid for up to
# 120 seconds. Nonces must be remembered for longer than that.
NONCE_KEEP_SECONDS = REQUEST_MAX_AGE_SECONDS * 3

Skill = Literal["reviews.analyze", "brief.write", "work.check"]
Permission = Literal["data.read", "job.hire", "job.work", "job.check"]

# Names the network uses for itself in the activity log.
RESERVED_NAMES = ("network", "operator", "vouch")
