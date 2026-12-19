from datetime import date

import pytest

from travel_planner.providers_live import HybridProvider, iata, parse_offers, to_inr

DAY = date(2026, 12, 20)


def fake_response(price="60.00", currency="USD", segments=1):
    segs = [{"departing_at": "2026-12-20T13:30:00", "arriving_at": "2026-12-20T16:00:00",
             "marketing_carrier": {"name": "IndiGo"}}] * segments
    segs[-1] = dict(segs[-1], arriving_at="2026-12-20T18:45:00")
    return {"data": {"offers": [{"total_amount": price, "total_currency": currency,
                                  "slices": [{"segments": segs}]}]}}


class FakeHTTP:
    def __init__(self, response=None, error=None):
        self.response, self.error, self.calls = response, error, 0

    def __call__(self, url, headers, body):
        self.calls += 1
        if self.error:
            raise self.error
        return self.response


def test_currency_conversion(monkeypatch):
    monkeypatch.setenv("FX_USD_INR", "100")
    assert to_inr(60, "USD") == 6000
    assert to_inr(500, "INR") == 500
    with pytest.raises(ValueError):
        to_inr(1, "XYZ")


def test_unknown_city_is_rejected():
    assert iata("Goa") == "GOI"
    with pytest.raises(ValueError):
        iata("Atlantis")


def test_parse_offers_maps_fields(monkeypatch):
    monkeypatch.setenv("FX_USD_INR", "100")
    f = parse_offers(fake_response(segments=2), "Delhi", "Goa", "outbound")[0]
    assert f.airline == "IndiGo"
    assert f.stops == 1                       # two segments = one stop
    assert f.price == 6000
    assert f.arrive > f.depart


def test_live_results_are_used(monkeypatch):
    monkeypatch.setenv("FX_USD_INR", "100")
    http = FakeHTTP(fake_response())
    p = HybridProvider(api_key="k", http_post=http)
    flights = p.search_flights("Delhi", "Goa", DAY, "outbound")
    assert flights[0].price == 6000
    assert "LIVE" in p.flight_source_note()


def test_results_are_cached():
    http = FakeHTTP(fake_response())
    p = HybridProvider(api_key="k", http_post=http)
    for _ in range(5):
        p.search_flights("Delhi", "Goa", DAY, "outbound")
    assert http.calls == 1


def test_no_key_falls_back_to_samples():
    p = HybridProvider(api_key=None, http_post=FakeHTTP(fake_response()))
    flights = p.search_flights("Delhi", "Goa", DAY, "outbound")
    assert len(flights) >= 6                 # the mock provider's results
    assert "SAMPLE" in p.flight_source_note()


def test_network_error_falls_back():
    p = HybridProvider(api_key="k", http_post=FakeHTTP(error=OSError("offline")))
    assert len(p.search_flights("Delhi", "Goa", DAY, "outbound")) >= 6
    assert "offline" in p.flight_source_note()


def test_unknown_city_falls_back_without_calling_api():
    http = FakeHTTP(fake_response())
    p = HybridProvider(api_key="k", http_post=http)
    assert len(p.search_flights("Delhi", "Atlantis", DAY, "outbound")) >= 6
    assert http.calls == 0


def test_stays_and_activities_still_work():
    p = HybridProvider(api_key=None)
    assert len(p.search_stays("Goa", DAY, date(2026, 12, 25))) == 6
    assert p.search_activities("Goa")
