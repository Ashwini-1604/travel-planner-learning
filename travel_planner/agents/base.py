"""Stage 4: the base class every agent inherits from."""
from ..bus import Message, MessageBus


class Agent:
    """A message of type "foo" is routed to the method on_foo."""

    name = "agent"

    def __init__(self, bus: MessageBus = None):
        self.bus = bus
        if bus is not None:
            bus.register(self)          # join the conversation

    def handle(self, message: Message) -> dict:
        method = getattr(self, f"on_{message.type}", None)
        if method is None:
            return {"error": f"{self.name} does not understand {message.type!r}"}
        return method(**message.payload)

    def ask(self, recipient: str, type: str, **payload) -> dict:
        """Send a message to another agent through the bus."""
        if self.bus is None:
            raise RuntimeError(f"{self.name} is not connected to a bus")
        return self.bus.request(self.name, recipient, type, **payload)
