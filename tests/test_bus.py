from datetime import date

import pytest

from travel_planner.agents.base import Agent
from travel_planner.agents.flights import FlightAgent
from travel_planner.bus import MessageBus
from travel_planner.models import TripRequest


def make_request():
    return TripRequest("Delhi", "Goa", date(2026, 12, 20), date(2026, 12, 25),
                       budget=120000, travelers=2)


class Echo(Agent):
    name = "echo"

    def on_say(self, text):
        return {"text": text}


def test_request_gets_a_reply():
    bus = MessageBus()
    Echo(bus)
    assert bus.request("me", "echo", "say", text="hi") == {"text": "hi"}


def test_every_request_is_logged_with_its_reply():
    bus = MessageBus()
    Echo(bus)
    bus.request("me", "echo", "say", text="hi")
    assert len(bus.log) == 2
    request, reply = bus.log
    assert (request.sender, request.recipient, request.type) == ("me", "echo", "say")
    assert reply.type == "say.reply"
    assert reply.reply_to == request.id


def test_unknown_recipient_raises():
    with pytest.raises(KeyError):
        MessageBus().request("me", "nobody", "say")


def test_unknown_message_type_returns_error_not_crash():
    bus = MessageBus()
    Echo(bus)
    assert "error" in bus.request("me", "echo", "dance")


def test_transcript_is_readable():
    bus = MessageBus()
    Echo(bus)
    bus.request("me", "echo", "say", text="hi")
    assert bus.transcript() == [
        "[001] me -> echo: say (text)",
        "[002] me <- echo: say.reply (text)",
    ]


def test_flight_agent_answers_messages():
    bus = MessageBus()
    FlightAgent(bus=bus)
    req = make_request()
    quote = bus.request("me", "flights", "quote", request=req)
    assert 0 < quote["min"] <= quote["ideal"]
    plan = bus.request("me", "flights", "plan", request=req, cap=quote["ideal"])
    assert plan["within_cap"]


def test_schedule_available_only_after_planning():
    bus = MessageBus()
    FlightAgent(bus=bus)
    assert "error" in bus.request("me", "flights", "get_schedule")
    bus.request("me", "flights", "plan", request=make_request(), cap=1_000_000)
    schedule = bus.request("me", "flights", "get_schedule")
    assert schedule["arrive"].date() == date(2026, 12, 20)
    assert schedule["depart"].date() == date(2026, 12, 25)
