from datetime import date, datetime, time, timedelta

from travel_planner.agents.activities import ActivityAgent
from travel_planner.agents.flights import FlightAgent
from travel_planner.agents.stay import StayAgent
from travel_planner.bus import MessageBus
from travel_planner.models import TripRequest

START = {"morning": 9, "afternoon": 14, "evening": 19, "full day": 9}
END = {"morning": 13, "afternoon": 18, "evening": 22, "full day": 18}


def make_request(**kw):
    values = dict(origin="Delhi", destination="Goa", start_date=date(2026, 12, 20),
                  end_date=date(2026, 12, 25), budget=120000, travelers=2,
                  interests=["beach", "food"])
    values.update(kw)
    return TripRequest(**values)


def full_team():
    bus = MessageBus()
    FlightAgent(bus=bus)
    StayAgent(bus=bus)
    ActivityAgent(bus=bus)
    return bus


def talked(bus, text):
    """Did this exchange happen? (transcript lines start with an id like [004])"""
    return any(text in line for line in bus.transcript())


def plan_everything(req, flights_cap=40000, stay_cap=60000, activities_cap=25000):
    bus = full_team()
    flights = bus.request("t", "flights", "plan", request=req, cap=flights_cap)
    stay = bus.request("t", "stay", "plan", request=req, cap=stay_cap)
    acts = bus.request("t", "activities", "plan", request=req, cap=activities_cap)
    return bus, flights, stay, acts


# ---------------------------------------------------------------- stay agent
def test_stay_quote_min_not_above_ideal():
    q = full_team().request("t", "stay", "quote", request=make_request())
    assert 0 < q["min"] <= q["ideal"]


def test_stay_plan_cost_matches_its_price():
    req = make_request()
    result = full_team().request("t", "stay", "plan", request=req, cap=1_000_000)
    stay = result["stay"]
    assert result["within_cap"]
    assert result["cost"] == stay.total(req.nights, req.rooms)


def test_stay_impossible_cap_picks_cheapest():
    bus = full_team()
    req = make_request()
    cheap = bus.request("t", "stay", "quote", request=req)["min"]
    result = bus.request("t", "stay", "plan", request=req, cap=1)
    assert not result["within_cap"]
    assert result["cost"] == cheap


def test_stay_asks_activities_for_hotspots():
    bus = full_team()
    bus.request("t", "stay", "plan", request=make_request(), cap=60000)
    assert talked(bus, "stay -> activities: get_hotspots")


def test_stay_works_alone_without_activities_agent():
    bus = MessageBus()
    StayAgent(bus=bus)
    result = bus.request("t", "stay", "plan", request=make_request(), cap=1_000_000)
    assert result["within_cap"]


# ------------------------------------------------------------ activity agent
def test_activities_ask_flights_and_stay():
    bus, _, _, _ = plan_everything(make_request())
    assert talked(bus, "activities -> flights: get_schedule")
    assert talked(bus, "activities -> stay: get_location")


def test_itinerary_covers_every_day():
    req = make_request()
    _, _, _, acts = plan_everything(req)
    assert len(acts["days"]) == req.days
    assert acts["days"][0].day == req.start_date
    assert acts["days"][-1].day == req.end_date


def test_no_activity_scheduled_twice():
    _, _, _, acts = plan_everything(make_request(), activities_cap=500000)
    ids = [i.activity.id for d in acts["days"] for i in d.items if i.activity]
    assert len(ids) == len(set(ids))


def test_cost_matches_what_is_scheduled():
    req = make_request()
    _, _, _, acts = plan_everything(req)
    chosen = {i.activity.id: i.activity for d in acts["days"] for i in d.items if i.activity}
    assert acts["cost"] == sum(a.price for a in chosen.values()) * req.travelers
    assert acts["within_cap"]


def test_activities_respect_flight_times():
    bus, _, _, acts = plan_everything(make_request())
    schedule = bus.request("t", "flights", "get_schedule")
    first, last = acts["days"][0], acts["days"][-1]
    for item in first.items:
        if item.activity:
            start = datetime.combine(first.day, time(START[item.slot]))
            assert start >= schedule["arrive"] + timedelta(hours=2)
    for item in last.items:
        if item.activity:
            end = datetime.combine(last.day, time(END[item.slot]))
            assert end <= schedule["depart"] - timedelta(hours=3)


def test_interests_are_honoured():
    req = make_request(interests=["adventure"])
    _, _, _, acts = plan_everything(req, activities_cap=500000)
    categories = {i.activity.category for d in acts["days"] for i in d.items if i.activity}
    assert "adventure" in categories


def test_zero_cap_schedules_only_free_things():
    _, _, _, acts = plan_everything(make_request(), activities_cap=0)
    assert acts["cost"] == 0
    assert all(i.activity.price == 0 for d in acts["days"] for i in d.items if i.activity)


def test_short_trip_still_works():
    req = make_request(end_date=date(2026, 12, 21))
    _, _, _, acts = plan_everything(req)
    assert len(acts["days"]) == 2
