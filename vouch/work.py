"""The format of submitted work: text, plus the numbered claims behind it."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, model_validator

# Used in a verdict when the text itself is wrong, not one of the claims.
TEXT = "text"

Reason = Annotated[str, Field(min_length=3, max_length=300)]
Number = Annotated[float, Field(ge=-1e9, le=1e9, strict=True)]
WholeNumber = Annotated[int, Field(ge=-(10**9), le=10**9, strict=True)]


class Claim(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: Annotated[str, Field(pattern=r"^c[0-9]{1,3}$")]
    metric: Annotated[str, Field(pattern=r"^[a-z_]{1,40}$")]
    filter: dict[str, str] = {}
    value: WholeNumber | Number


class Work(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: Annotated[str, Field(min_length=1, max_length=5000)]
    claims: Annotated[list[Claim], Field(min_length=1, max_length=30)]

    @model_validator(mode="after")
    def _unique_ids(self) -> "Work":
        if len({claim.id for claim in self.claims}) != len(self.claims):
            raise ValueError("Claim IDs must be unique")
        return self
