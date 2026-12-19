from datetime import date, datetime

import pytest

from travel_planner.models import FlightOption, TripRequest


def make(**overrides):
    values = dict(origin="Delhi", destination="Goa",
                  start_date=date(2026, 12, 20), end_date=date(2026, 12, 25),
                  budget=100000)
    values.update(overrides)
    return TripRequest(**values)


def test_nights_and_days():
    r = make()
    assert r.nights == 5
    assert r.days == 6


def test_end_before_start_rejected():
    with pytest.raises(ValueError):
        make(start_date=date(2026, 12, 25), end_date=date(2026, 12, 20))


def test_same_day_rejected():
    with pytest.raises(ValueError):
        make(end_date=date(2026, 12, 20))


def test_zero_budget_rejected():
    with pytest.raises(ValueError):
        make(budget=0)


def test_zero_travelers_rejected():
    with pytest.raises(ValueError):
        make(travelers=0)


def test_rooms():
    assert make(travelers=1).rooms == 1
    assert make(travelers=2).rooms == 1
    assert make(travelers=3).rooms == 2


def test_interests_are_cleaned():
    r = make(interests=[" Beach ", "FOOD", "  "])
    assert r.interests == ["beach", "food"]


def test_flight_option_holds_data():
    f = FlightOption("OB1", "IndiGo", "outbound", "Delhi", "Goa",
                     datetime(2026, 12, 20, 9, 0), datetime(2026, 12, 20, 11, 30), 5600, 0)
    assert f.airline == "IndiGo"
    assert f.stops == 0
