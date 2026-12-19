"""Stage 4: a tiny message bus.

Agents never call each other's methods directly. They send a Message through
the bus, and the bus delivers it and brings back the reply. Because every
message passes through one place, we can log the whole conversation.
"""
import itertools
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional


@dataclass
class Message:
    id: int
    sender: str
    recipient: str
    type: str                                   # what is being asked, e.g. "quote"
    payload: Dict[str, Any] = field(default_factory=dict)
    reply_to: Optional[int] = None              # set on replies


class MessageBus:
    def __init__(self, verbose: bool = False, printer: Callable[[str], None] = print):
        self._agents: Dict[str, Any] = {}
        self._ids = itertools.count(1)          # 1, 2, 3, ...
        self.log: List[Message] = []
        self.verbose = verbose
        self._print = printer
        self._depth = 0                         # how deeply nested the current call is

    def register(self, agent) -> None:
        """Put an agent on the bus so others can message it by name."""
        self._agents[agent.name] = agent

    def knows(self, name: str) -> bool:
        """Is an agent with this name on the bus?"""
        return name in self._agents

    def request(self, sender: str, recipient: str, type: str, **payload) -> Dict[str, Any]:
        """Send a message and wait for the recipient's reply."""
        if recipient not in self._agents:
            raise KeyError(f"No agent named {recipient!r} on the bus")

        message = Message(next(self._ids), sender, recipient, type, payload)
        self._record(message)

        self._depth += 1
        try:
            reply_payload = self._agents[recipient].handle(message)
        finally:
            self._depth -= 1

        reply = Message(next(self._ids), recipient, sender, f"{type}.reply",
                        reply_payload, reply_to=message.id)
        self._record(reply)
        return reply_payload

    def _record(self, message: Message) -> None:
        self.log.append(message)
        if self.verbose:
            self._print("  " * self._depth + self.describe(message))

    @staticmethod
    def describe(message: Message) -> str:
        keys = ", ".join(message.payload)
        if message.reply_to:
            route = f"{message.recipient} <- {message.sender}"
        else:
            route = f"{message.sender} -> {message.recipient}"
        line = f"[{message.id:03d}] {route}: {message.type}"
        return line + (f" ({keys})" if keys else "")

    def transcript(self) -> List[str]:
        return [self.describe(m) for m in self.log]
