"""Reading text documents, and finding quotes in them."""

import re
from dataclasses import dataclass
from typing import Any

from vouch.tables import BadFile

# Whole documents are sent to an AI model, so this also limits what a task can cost.
MAX_DOCUMENT_CHARACTERS = 100_000
MAX_QUOTE_CHARACTERS = 1000

LIST_NUMBER = re.compile(r"\s*\d+[.)]\s+")
LIST_ITEM = re.compile(rf"\s*[-*+>|#]|{LIST_NUMBER.pattern}")
# "Rs. 500" and "e.g. this" are not the end of a sentence, so a small letter or digit cannot follow.
SENTENCE_END = re.compile(r"(?:(?<=[.!?\u0964])|(?<=[.!?\u0964][\"')\]\u201d]))\s+(?=[^a-z0-9\s])")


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


def sentences(text: str) -> list[str]:
    """Split a document into sentences, headings and list items, each on one line."""
    blocks: list[list[str]] = [[]]
    for line in text.splitlines():
        if not line.strip() or LIST_ITEM.match(line) or (blocks[-1] and is_heading(blocks[-1][0])):
            blocks.append([])
        blocks[-1].append(line)
    found = []
    for block in blocks:
        text = "\n".join(block)
        number = LIST_NUMBER.match(text)  # The full stop in "1. Call us" ends nothing.
        rest = number.end() if number else 0
        first, *others = SENTENCE_END.split(text[rest:])
        for sentence in (text[:rest] + first, *others):
            # Very long "sentences" are usually lists without full stops.
            whole = len(sentence) <= MAX_QUOTE_CHARACTERS
            found += [sentence] if whole else sentence.splitlines()
    return [" ".join(sentence.split()) for sentence in found if sentence.strip()]


def is_heading(line: str) -> bool:
    return line.lstrip().startswith("#")


def whole_sentences(text: str, quote: str) -> str | None:
    """The full sentences around a quote, or None if it is not in the text word for word.

    Part of a sentence can say the opposite of the whole: "accept returns" is also found in
    "We cannot accept returns". Line breaks do not matter.
    """
    words = " ".join(quote.split())
    parts = sentences(text)
    # The two ends make sure that "art" is not found inside "party".
    matches = re.finditer(rf"(?<!\w){re.escape(words)}(?!\w)", " ".join(parts)) if words else ()
    first = None
    for match in matches:
        start, around = 0, []
        for part in parts:
            if start < match.end() and start + len(part) > match.start():
                around.append(part)
            start += len(part) + 1
        found = " ".join(around)
        if found == words:
            return found
        first = first or found
    return first
