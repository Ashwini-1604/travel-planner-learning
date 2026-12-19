from datetime import date

from travel_planner.providers import MockProvider

P = MockProvider()
DAY = date(2026, 12, 20)


def test_flights_are_deterministic():
    assert P.search_flights("Delhi", "Goa", DAY, "outbound") == \
           P.search_flights("Delhi", "Goa", DAY, "outbound")


def test_flights_look_sane():
    flights = P.search_flights("Delhi", "Goa", DAY, "outbound")
    assert len(flights) >= 6
    for f in flights:
        assert f.depart.date() == DAY
        assert f.arrive > f.depart
        assert f.price > 0
        assert f.stops in (0, 1, 2)


def test_flights_sorted_by_departure():
    flights = P.search_flights("Delhi", "Goa", DAY, "outbound")
    assert flights == sorted(flights, key=lambda f: f.depart)


def test_international_costs_more_than_domestic():
    dom = P.search_flights("Delhi", "Goa", DAY, "outbound")
    intl = P.search_flights("Delhi", "Dubai", DAY, "outbound")
    assert min(f.price for f in intl) > min(f.price for f in dom)


def test_stays_and_activities():
    stays = P.search_stays("Goa", DAY, date(2026, 12, 25))
    assert len(stays) == 6
    assert all(3.0 <= s.rating <= 5.0 for s in stays)
    assert stays[0].total(nights=5, rooms=2) == stays[0].price_per_night * 10

    acts = P.search_activities("Goa")
    assert len({a.id for a in acts}) == len(acts)      # unique ids
    assert any(a.full_day for a in acts)               # the day trip
