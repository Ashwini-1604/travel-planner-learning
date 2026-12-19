from datetime import date

from travel_planner.agents.flights import FlightAgent
from travel_planner.models import TripRequest


def make_request():
    return TripRequest("Delhi", "Goa", date(2026, 12, 20), date(2026, 12, 25),
                       budget=120000, travelers=2)


def test_quote_min_is_not_more_than_ideal():
    q = FlightAgent().quote(make_request())
    assert 0 < q["min"] <= q["ideal"]


def test_plan_fits_under_a_generous_cap():
    result = FlightAgent().plan(make_request(), cap=100000)
    assert result["within_cap"]
    assert result["cost"] <= 100000


def test_cost_counts_every_traveler_both_ways():
    agent = FlightAgent()
    result = agent.plan(make_request(), cap=100000)
    out, back = result["outbound"], result["inbound"]
    assert result["cost"] == (out.price + back.price) * 2


def test_impossible_cap_falls_back_to_cheapest():
    agent = FlightAgent()
    result = agent.plan(make_request(), cap=1)
    assert not result["within_cap"]
    assert result["cost"] == min(agent.cost(p) for p in agent.pairs)


def test_caring_about_comfort_never_makes_it_cheaper():
    agent = FlightAgent()
    agent.search(make_request())
    frugal = agent.pick(cap=1_000_000, value_of_hour=150)
    comfy = agent.pick(cap=1_000_000, value_of_hour=2000)
    assert agent.cost(frugal) <= agent.cost(comfy)
