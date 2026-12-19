"""Run with:  python demo_stage5.py
Three agents plan a trip while you watch them talk (indented lines are
agent-to-agent messages)."""
from datetime import date

from travel_planner.agents.activities import ActivityAgent
from travel_planner.agents.flights import FlightAgent
from travel_planner.agents.stay import StayAgent
from travel_planner.bus import MessageBus
from travel_planner.models import TripRequest

bus = MessageBus(verbose=True)
FlightAgent(bus=bus)
StayAgent(bus=bus)
ActivityAgent(bus=bus)

req = TripRequest("Delhi", "Goa", date(2026, 12, 20), date(2026, 12, 25),
                  budget=120000, travelers=2, interests=["beach", "food", "adventure"])

# For now WE decide each agent's budget. In Stage 6 the orchestrator will.
flights = bus.request("me", "flights", "plan", request=req, cap=40000)
stay = bus.request("me", "stay", "plan", request=req, cap=60000)
acts = bus.request("me", "activities", "plan", request=req, cap=25000)

print("\nFlights:   ", flights["note"], f"- Rs {flights['cost']:,.0f}")
print("Stay:      ", stay["note"], f"- Rs {stay['cost']:,.0f}")
print("Activities:", acts["note"], f"- Rs {acts['cost']:,.0f}\n")

for day in acts["days"]:
    print(day.day.strftime("%a %d %b"))
    for item in day.items:
        print(f"   {item.slot:>10}  {item.title}")
