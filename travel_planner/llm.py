"""Stage 7: optional Claude integration.

The rule of this file: Claude is a bonus, never a requirement.
  * No API key, no `anthropic` package, a network error, a bad reply:
    every method just returns None and the caller falls back to its own rules.
  * The reason for the last failure is kept in `last_error`, so a silent
    fallback is easy to debug.
"""
import json
import os
import re

DEFAULT_MODEL = os.environ.get("TRAVEL_PLANNER_MODEL", "claude-sonnet-5-5")


class LLM:
    def __init__(self, enabled: bool = False, model: str = None):
        self.model = model or DEFAULT_MODEL
        self.last_error = None
        self._client = None
        if enabled:
            try:
                import anthropic              # pip install anthropic
                self._client = anthropic.Anthropic()    # reads ANTHROPIC_API_KEY
            except Exception as e:             # package missing, bad setup, ...
                self.last_error = repr(e)

    @classmethod
    def from_env(cls, model: str = None) -> "LLM":
        """Turn Claude on only if an API key is present in the environment."""
        return cls(enabled=bool(os.environ.get("ANTHROPIC_API_KEY")), model=model)

    @property
    def available(self) -> bool:
        return self._client is not None

    def complete(self, system: str, prompt: str, max_tokens: int = 1200):
        """Ask Claude something. Returns the reply text, or None if anything goes wrong."""
        if not self._client:
            return None
        try:
            response = self._client.messages.create(
                model=self.model,
                max_tokens=max_tokens,
                system=system,
                messages=[{"role": "user", "content": prompt}],
            )
            parts = [b.text for b in response.content if getattr(b, "type", "") == "text"]
            return "".join(parts).strip() or None
        except Exception as e:                 # never let an API hiccup break the plan
            self.last_error = repr(e)
            return None

    def complete_json(self, system: str, prompt: str, max_tokens: int = 1200):
        """Like complete(), but parses a JSON object or array out of the reply."""
        text = self.complete(system + "\nRespond with JSON only, no other text.",
                             prompt, max_tokens)
        if not text:
            return None
        match = re.search(r"(\{.*\}|\[.*\])", text, re.S)   # tolerate chatty replies
        if not match:
            self.last_error = "reply contained no JSON"
            return None
        try:
            return json.loads(match.group(1))
        except json.JSONDecodeError as e:
            self.last_error = repr(e)
            return None
