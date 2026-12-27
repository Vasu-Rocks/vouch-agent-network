"""Lets a person choose the AI model while Vouch is running, on the Settings page."""

from typing import Any

import anthropic
from pydantic import BaseModel

from agents.ai import AI, MODEL, AIUnavailable, Claude, Format, Ollama, find_ollama


class NoModel:
    """Used until a person chooses a model. Work on tables does not need one."""

    name = "No AI model"
    small = True

    def ask(self, instructions: str, message: str, reply_format: type[BaseModel]) -> Any:
        raise AIUnavailable("no AI model is switched on. A person can choose one in Settings")


class AIChoice:
    """Agents use this as their model. It passes each question to the one chosen now."""

    def __init__(self, ai: AI | None = None, allow_ollama: bool = True) -> None:
        """Turn `allow_ollama` off on a public website, which has no Ollama of its own."""
        self._ai: AI = ai or NoModel()
        self.allow_ollama = allow_ollama

    @property
    def name(self) -> str:
        return self._ai.name

    @property
    def small(self) -> bool:
        return self._ai.small

    def ask(self, instructions: str, message: str, reply_format: type[Format]) -> Format:
        return self._ai.ask(instructions, message, reply_format)

    def shown(self) -> dict[str, Any]:
        """What the dashboard may know. A key is never part of it."""
        is_on = not isinstance(self._ai, NoModel)
        return {"model": self.name if is_on else None, "allow_ollama": self.allow_ollama}

    def use_nothing(self) -> None:
        self._ai = NoModel()

    def use_ollama(self) -> None:
        if not self.allow_ollama:
            raise AIUnavailable("this website cannot use Ollama. Run Vouch on your computer for that")
        self._ai = Ollama(find_ollama())

    def use_claude(self, key: str, client: anthropic.Anthropic | None = None) -> None:
        """Try the key first. The key stays in this object only, and is never saved or logged."""
        client = client or anthropic.Anthropic(api_key=key, timeout=120, max_retries=1)
        try:
            client.models.retrieve(MODEL, timeout=20)  # Free. It asks the model nothing.
        except anthropic.AuthenticationError as error:
            raise AIUnavailable("Claude did not accept this key") from error
        except (anthropic.PermissionDeniedError, anthropic.NotFoundError) as error:
            raise AIUnavailable(f"this key cannot use {MODEL}") from error
        except anthropic.APIStatusError as error:
            raise AIUnavailable(f"the Claude API returned error {error.status_code}") from error
        except anthropic.APIConnectionError as error:
            raise AIUnavailable("the Claude API could not be reached") from error
        self._ai = Claude(client)
