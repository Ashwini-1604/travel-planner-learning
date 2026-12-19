"""Run with:  python demo_stage7.py

With an ANTHROPIC_API_KEY set, Claude ranks the activities and writes the summary.
Without one, the same code runs on the rule-based agents."""
from datetime import date

from travel_planner.agents.orchestrator import plan_trip
from travel_planner.llm import LLM
from travel_planner.models import TripRequest, money

llm = LLM.from_env()
if llm.available:
    print(f"Claude is ON ({llm.model})\n")
else:
    print("Claude is OFF - using the rule-based agents.")
    print("To turn it on:  pip install anthropic   then set ANTHROPIC_API_KEY\n")
    if llm.last_error:
        print("(reason:", llm.last_error, ")\n")

req = TripRequest("Delhi", "Goa", date(2026, 12, 20), date(2026, 12, 25),
                  budget=120000, travelers=2, interests=["beach", "food", "adventure"])
plan = plan_trip(req, llm=llm)

print(plan.summary, "\n")
for day in plan.days:
    print(day.day.strftime("%a %d %b"))
    for item in day.items:
        print(f"   {item.slot:>10}  {item.title}")
print(f"\nTotal {money(plan.total)} of {money(req.budget)}")
for note in plan.notes:
    print("-", note)

if llm.last_error:
    print("\nClaude had a problem, so the plan used its fallback rules:", llm.last_error)
