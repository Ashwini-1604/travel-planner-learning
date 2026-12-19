"""Run with:  python demo_stage6.py
Give the orchestrator a budget, destination and dates; it runs the whole team."""
from datetime import date

from travel_planner.agents.orchestrator import plan_trip
from travel_planner.models import TripRequest, money

req = TripRequest("Delhi", "Goa", date(2026, 12, 20), date(2026, 12, 25),
                  budget=120000, travelers=2, interests=["beach", "food", "adventure"])

plan = plan_trip(req, verbose=True)        # verbose=True shows the agents talking

print("\n" + "=" * 60)
print(plan.summary)
print()
for label, f in (("Outbound", plan.outbound), ("Return", plan.inbound)):
    print(f"{label}: {f.airline}, {f.depart:%d %b %H:%M} -> {f.arrive:%H:%M}, "
          f"{f.stops} stops, {money(f.price)} per person")
s = plan.stay
print(f"Stay:     {s.name} ({s.kind}, {s.rating} stars), {money(s.price_per_night)}/night")
print()
for day in plan.days:
    print(day.day.strftime("%a %d %b"))
    for item in day.items:
        print(f"   {item.slot:>10}  {item.title}")
print()
for name, cost in plan.costs.items():
    print(f"{name:<25}{money(cost):>12}")
print(f"{'TOTAL':<25}{money(plan.total):>12}")
print(f"{'BUDGET':<25}{money(req.budget):>12}")
print()
for note in plan.notes:
    print("-", note)
