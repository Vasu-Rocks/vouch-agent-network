"""Reading text documents, and finding quotes in them."""

import re
from dataclasses import dataclass
from typing import Any

from vouch.tables import BadFile

# Whole documents are sent to an AI model, so this also limits what a task can cost.
MAX_DOCUMENT_CHARACTERS = 100_000


@dataclass
class Document:
    name: str
    text: str

    def as_dict(self) -> dict[str, Any]:
        return {"name": self.name, "kinds": {}, "text": self.text}


def read_document(name: str, content: str) -> Document:
    if len(content) > MAX_DOCUMENT_CHARACTERS:
        raise BadFile(f"{name} is too long. The limit is {MAX_DOCUMENT_CHARACTERS:,} characters.")
    if "\0" in content:
        raise BadFile(f"{name} is not a text file.")
    if not content.strip():
        raise BadFile(f"{name} is empty.")
    return Document(name, content.removeprefix("\ufeff"))


def has_quote(text: str, quote: str) -> bool:
    """Is the quote really in the text, word for word? Line breaks do not matter."""
    words = " ".join(quote.split())
    # The two ends make sure that "art" is not found inside "party".
    whole_words = rf"(?<!\w){re.escape(words)}(?!\w)"
    return bool(words) and re.search(whole_words, " ".join(text.split())) is not None
