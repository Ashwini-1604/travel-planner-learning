from datetime import date

import pytest

from travel_planner.agents.orchestrator import Orchestrator, plan_trip
from travel_planner.agents.stay import StayAgent
from travel_planner.models import TripRequest


def make(budget=120000, **kw):
    values = dict(origin="Delhi", destination="Goa", start_date=date(2026, 12, 20),
                  end_date=date(2026, 12, 25), budget=budget, travelers=2,
                  interests=["beach", "food", "adventure"])
    values.update(kw)
    return TripRequest(**values)


def talked(plan, text):
    return any(text in line for line in plan.transcript)


# ------------------------------------------------------------ the finished plan
def test_plan_is_complete_and_within_budget():
    plan = plan_trip(make())
    assert plan.within_budget
    assert len(plan.days) == 6
    assert plan.outbound.depart.date() == date(2026, 12, 20)
    assert plan.inbound.depart.date() == date(2026, 12, 25)
    assert any(i.activity for d in plan.days for i in d.items)
    assert plan.summary


def test_total_is_the_sum_of_the_parts():
    plan = plan_trip(make())
    assert set(plan.costs) == {"Flights", "Stay", "Activities", "Food & local transport"}
    assert plan.total == sum(plan.costs.values())


def test_food_and_transport_money_is_reserved():
    req = make()
    plan = plan_trip(req)
    assert plan.costs["Food & local transport"] == 1500 * 2 * 6


@pytest.mark.parametrize("budget", [60000, 90000, 120000, 250000, 600000])
def test_stays_within_budget_across_budgets(budget):
    assert plan_trip(make(budget=budget)).within_budget


def test_no_activity_scheduled_twice():
    plan = plan_trip(make(budget=400000))
    ids = [i.activity.id for d in plan.days for i in d.items if i.activity]
    assert len(ids) == len(set(ids))


def test_bigger_budget_buys_more():
    small = plan_trip(make(budget=70000))
    big = plan_trip(make(budget=400000))
    assert big.total > small.total
    assert big.costs["Stay"] >= small.costs["Stay"]


def test_interests_are_honoured():
    plan = plan_trip(make(budget=300000, interests=["adventure"]))
    categories = {i.activity.category for d in plan.days for i in d.items if i.activity}
    assert "adventure" in categories


def test_impossible_budget_is_flagged_not_crashing():
    plan = plan_trip(make(budget=15000))
    assert not plan.within_budget
    assert "over budget" in plan.notes[0]


def test_same_request_gives_same_plan():
    assert plan_trip(make()).total == plan_trip(make()).total


# ------------------------------------------------------------ the conversation
def test_orchestrator_talks_to_every_agent():
    plan = plan_trip(make())
    for agent in ("flights", "stay", "activities"):
        assert talked(plan, f"orchestrator -> {agent}: quote")
        assert talked(plan, f"orchestrator -> {agent}: plan")


def test_agents_talk_to_each_other():
    plan = plan_trip(make())
    assert talked(plan, "stay -> activities: get_hotspots")
    assert talked(plan, "activities -> flights: get_schedule")
    assert talked(plan, "activities -> stay: get_location")


def test_leftover_money_triggers_upgrades():
    plan = plan_trip(make(budget=400000))
    assert talked(plan, "orchestrator -> stay: upgrade")


# ------------------------------------------------------------ budget splitting
QUOTES = {
    "flights": {"min": 10, "ideal": 20},
    "stay": {"min": 10, "ideal": 40},
    "activities": {"min": 0, "ideal": 10},
}


def test_allocation_gives_everyone_at_least_their_minimum():
    caps = Orchestrator._allocate(60, QUOTES, [])
    assert all(caps[a] >= QUOTES[a]["min"] for a in QUOTES)


def test_allocation_never_hands_out_more_than_the_money():
    caps = Orchestrator._allocate(60, QUOTES, [])
    assert sum(caps.values()) <= 60 + 1e-6


def test_tight_budget_means_everyone_gets_their_minimum():
    notes = []
    caps = Orchestrator._allocate(15, QUOTES, notes)
    assert caps == {a: q["min"] for a, q in QUOTES.items()}
    assert notes


# ------------------------------------------------------------ negotiation
def test_overspending_agent_is_asked_to_tighten(monkeypatch):
    """Make the stay agent ignore its cap on the first plan and grab the priciest
    hotel. The orchestrator must notice it is over budget and negotiate it down."""
    original_pick = StayAgent._pick

    def greedy_pick(self, cap, price_weight=1.0):
        if price_weight == 1.0:                  # the first plan only
            return max(self.options, key=self._cost)
        return original_pick(self, cap, price_weight)

    monkeypatch.setattr(StayAgent, "_pick", greedy_pick)
    plan = plan_trip(make(budget=90000))
    assert talked(plan, "orchestrator -> stay: tighten")
    assert plan.within_budget
