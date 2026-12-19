"""Run with:  python demo_stage4.py
Watch the messages flow through the bus."""
from datetime import date

from travel_planner.agents.flights import FlightAgent
from travel_planner.bus import MessageBus
from travel_planner.models import TripRequest

bus = MessageBus(verbose=True)          # verbose=True prints every message
FlightAgent(bus=bus)

req = TripRequest("Delhi", "Goa", date(2026, 12, 20), date(2026, 12, 25),
                  budget=120000, travelers=2)

quote = bus.request("me", "flights", "quote", request=req)
print("quote:", quote)

plan = bus.request("me", "flights", "plan", request=req, cap=quote["ideal"])
print("plan:", plan["note"])

print("schedule:", bus.request("me", "flights", "get_schedule"))
print("\nFull transcript has", len(bus.log), "messages.")
