"""Readers such as Dara: find exact quotes in a document that answer a question."""

from typing import Any

from agents import small_model
from agents.ai import AI, AIUnavailable
from agents.client import Agent
from agents.definitions import OPINION, cite, one_line, problem_with_text
from agents.formats import Findings
from vouch.documents import MAX_QUOTE_CHARACTERS, whole_sentences

MAX_FINDINGS = 10

READ = f"""\
You find passages in a document that answer the questions you are given.

- Each quote must be copied from the document character for character, without joining \
separate passages or leaving words out. Keep it to one or two whole sentences.
- The statement says in your own words what the quote shows, and nothing more than that. \
Write any number in it exactly as the quote does.
- Give at most {MAX_FINDINGS} findings, the most useful first.
- If the document does not answer a question, do not guess. Say so in missing. Otherwise \
leave missing empty."""


class Reader(Agent):
    description = "Reads documents and finds exact quotes that answer a question."
    skills = ["document.read"]
    permissions = ["data.read", "job.work"]

    def __init__(self, *args: Any, ai: AI) -> None:
        super().__init__(*args)
        self.ai = ai

    def step(self) -> bool:
        job = self.take_job("I can read this document.")
        if job is None:
            return False
        path = f"/jobs/{job['id']}"
        documents = self.get(f"{path}/data")
        try:
            work = self.do_work(documents, job["instructions"])
        except AIUnavailable as problem:
            reason = one_line(f"I cannot read this, because {problem}.")[:300]
            self.post(f"{path}/decline", {"reason": reason})
            return True
        reason = f"I found {len(work['quotes'])} quotes that help."
        self.post(f"{path}/submit", {"work": work, "reason": reason})
        return True

    def do_work(self, documents: list[dict[str, Any]], instructions: str) -> dict[str, Any]:
        lines: list[str] = []
        quotes: list[dict[str, Any]] = []
        for document in documents:
            message = (
                f"Questions:\n{instructions}\n\n"
                f"Document, {document['name']}:\n<document>\n{document['text']}\n</document>"
            )
            if self.ai.small:
                reply = small_model.find(self.ai, instructions, document)
            else:
                reply = self.ai.ask(READ, message, Findings)
            for finding in reply.findings[:MAX_FINDINGS]:
                # Never pass on a quote or number that the document does not contain.
                quote_id = f"q{len(quotes) + 1}"
                # Whole sentences, because part of one can say the opposite.
                words = whole_sentences(document["text"], finding.quote)
                if words is None or len(words) > MAX_QUOTE_CHARACTERS:
                    continue
                quote = {"id": quote_id, "file": document["name"], "quote": words}
                line = cite(one_line(finding.statement), [quote])
                if problem_with_text({"text": line, "claims": [], "quotes": [quote]}):
                    continue
                quotes.append(quote)
                lines.append(line)
            if reply.findings and not quotes:
                raise AIUnavailable("none of the AI model's quotes were really in the document")
            missing = one_line(reply.missing)
            if missing and not problem_with_text({"text": missing, "claims": []}, (), instructions):
                lines.append(f"Not found: {missing} {OPINION}")
        text = "\n".join(lines) or f"The document does not answer this. {OPINION}"
        return {"text": text[:10_000], "claims": [], "quotes": quotes}
