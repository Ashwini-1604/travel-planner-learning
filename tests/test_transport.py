import json
import urllib.error
from datetime import date
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from travel_planner.agents.orchestrator import plan_trip
from travel_planner.agents.transport import TransportAgent
from travel_planner.cli import main
from travel_planner.models import DayPlan, ModeOption, ScheduledItem, TripRequest
from travel_planner.service import build_plan
from travel_planner.transport import (MODES, GoogleTransport, MockTransport, coords,
                                      directions_url, embed_url, estimate_options,
                                      haversine_km, parse_route)

D1, D2 = date(2026, 12, 20), date(2026, 12, 25)
APP = str(Path(__file__).resolve().parent.parent / "app.py")


def make(**kw):
    values = dict(origin="Delhi", destination="Goa", start_date=D1, end_date=D2,
                  budget=120000, travelers=2, interests=["beach", "food"])
    values.update(kw)
    return TripRequest(**values)


def by_mode(options):
    return {o.mode: o for o in options}


# ------------------------------------------------------------ test doubles
class FakeHTTP:
    def __init__(self, response=None, error=None):
        self.response = response if response is not None else \
            {"routes": [{"duration": "600s", "distanceMeters": 5000}]}
        self.error, self.calls, self.last = error, 0, None

    def __call__(self, url, headers, body):
        self.calls, self.last = self.calls + 1, (url, headers, body)
        if self.error:
            raise self.error
        return self.response


def http_error(code):
    return urllib.error.HTTPError("https://x", code, "boom", {}, None)


# ------------------------------------------------------------ estimates
def test_haversine_is_roughly_right():
    delhi_mumbai = haversine_km((28.6139, 77.2090), (19.0760, 72.8777))
    assert 1100 < delhi_mumbai < 1200
    assert haversine_km((1, 1), (1, 1)) == 0


def test_coordinates_are_stable_and_near_the_city():
    a = coords("Goa", "Fort Aguada")
    assert a == coords("goa", "Fort Aguada")
    assert haversine_km(a, coords("Goa", "Another place")) < 30


def test_short_hop_can_be_walked_long_one_cannot():
    short = by_mode(estimate_options(1.0))
    far = by_mode(estimate_options(20.0))
    assert short["walk"].available and not far["walk"].available
    assert not by_mode(estimate_options(0.2))["transit"].available


def test_car_beats_walking_over_a_few_km():
    opts = by_mode(estimate_options(4.0))
    assert opts["car"].minutes < opts["walk"].minutes


def test_mock_transport_is_deterministic_and_covers_all_modes():
    t = MockTransport()
    first = t.route_options("Goa airport", "Hotel X", "Goa")
    assert first == t.route_options("Goa airport", "Hotel X", "Goa")
    assert [o.mode for o in first] == list(MODES)


def test_map_links():
    url = directions_url("Hotel X", "Fort Aguada", "transit", "Goa")
    assert "travelmode=transit" in url and "Hotel+X%2C+Goa" in url
    assert "key=SECRET" in embed_url("SECRET", "A", "B", "walk", "Goa")
    assert "mode=walking" in embed_url("k", "A", "B", "walk")


# ------------------------------------------------------------ Google provider
def test_parse_route_reads_duration_and_distance():
    o = parse_route({"routes": [{"duration": "905s", "distanceMeters": 12340}]}, "car")
    assert (o.minutes, o.km, o.available, o.source) == (15, 12.3, True, "google")


def test_empty_reply_means_no_route_not_an_error():
    assert not parse_route({}, "transit").available


def test_live_results_are_used_and_request_is_well_formed():
    http = FakeHTTP()
    g = GoogleTransport(api_key="k", http_post=http)
    opts = g.route_options("Hotel X", "Fort", "Goa")
    assert all(o.source == "google" and o.minutes == 10 and o.km == 5.0 for o in opts)
    assert http.calls == len(MODES)
    url, headers, body = http.last
    assert url.startswith("https://routes.googleapis.com/")
    assert headers["X-Goog-Api-Key"] == "k"
    assert "routes.duration" in headers["X-Goog-FieldMask"]
    assert body["origin"] == {"address": "Hotel X, Goa"}
    assert body["travelMode"] == "TRANSIT"            # the last mode asked
    assert "LIVE" in g.source_note()


def test_results_are_cached():
    http = FakeHTTP()
    g = GoogleTransport(api_key="k", http_post=http)
    for _ in range(4):
        g.route_options("A", "B", "Goa")
    assert http.calls == len(MODES)


def test_no_key_falls_back_to_estimates():
    http = FakeHTTP()
    g = GoogleTransport(api_key=None, http_post=http)
    opts = g.route_options("A", "B", "Goa")
    assert http.calls == 0 and all(o.source == "estimate" for o in opts)
    assert "ESTIMATES" in g.source_note() and "no GOOGLE_MAPS_API_KEY" in g.source_note()


def test_bad_key_falls_back_and_stops_calling_google():
    http = FakeHTTP(error=http_error(403))
    g = GoogleTransport(api_key="k", http_post=http)
    g.route_options("A", "B", "Goa")
    g.route_options("C", "D", "Goa")
    assert http.calls == 1 and g.disabled            # the second leg never called out


def test_unknown_place_falls_back_for_that_leg_only():
    http = FakeHTTP(error=http_error(404))
    g = GoogleTransport(api_key="k", http_post=http)
    g.route_options("Nowhere", "B", "Goa")
    assert not g.disabled


def test_network_error_falls_back():
    g = GoogleTransport(api_key="k", http_post=FakeHTTP(error=OSError("offline")))
    assert all(o.source == "estimate" for o in g.route_options("A", "B", "Goa"))
    assert "offline" in g.source_note()


def test_call_cap_protects_the_bill():
    http = FakeHTTP()
    g = GoogleTransport(api_key="k", http_post=http, max_calls=len(MODES))
    g.route_options("A", "B", "Goa")                 # uses the whole allowance
    later = g.route_options("C", "D", "Goa")
    assert http.calls == len(MODES) and later[0].source == "estimate"
    assert "partly live" in g.source_note()


def test_fewer_modes_means_fewer_requests():
    http = FakeHTTP()
    GoogleTransport(api_key="k", http_post=http, modes=("car", "transit")).route_options("A", "B", "Goa")
    assert http.calls == 2


def test_from_env_reads_modes(monkeypatch):
    monkeypatch.setenv("GOOGLE_MAPS_API_KEY", "k")
    monkeypatch.setenv("TRANSPORT_MODES", "car,bogus,walk")
    g = GoogleTransport.from_env()
    assert g.api_key == "k" and g.modes == ("car", "walk")


# ------------------------------------------------------------ the agent
def day(d, *names):
    items = []
    from travel_planner.models import Activity
    for i, n in enumerate(names):
        a = Activity(f"A{i}", n, "x", "Central", 0, 2, "morning", 4.0)
        items.append(ScheduledItem("morning", n, a))
    return DayPlan(d, items)


def test_stops_for_day_chain_airport_hotel_activities():
    d0, d1 = day(D1, "Museum"), day(D2, "Beach")
    assert TransportAgent.stops_for_day(0, 1, d0, "Hotel", "Goa airport") == \
        ["Goa airport", "Hotel", "Museum", "Hotel"]
    assert TransportAgent.stops_for_day(1, 1, d1, "Hotel", "Goa airport") == \
        ["Hotel", "Beach", "Hotel", "Goa airport"]


def test_empty_day_has_no_pointless_hotel_to_hotel_leg():
    assert TransportAgent.stops_for_day(1, 5, day(D2), "Hotel", "Goa airport") == ["Hotel"]


def test_plan_gets_legs_when_transport_is_on():
    plan = plan_trip(make(), transport=MockTransport())
    assert plan.legs
    assert "airport" in plan.legs[0].origin and "airport" in plan.legs[-1].destination
    assert all(leg.origin != leg.destination for leg in plan.legs)
    assert all(leg.fastest() is not None for leg in plan.legs)
    assert any("ESTIMATES" in n for n in plan.notes)
    assert any("orchestrator -> transport: legs" in line for line in plan.transcript)


def test_every_activity_is_reachable_by_a_leg():
    plan = plan_trip(make(), transport=MockTransport())
    stops = {leg.destination for leg in plan.legs}
    for d in plan.days:
        for item in d.items:
            if item.activity:
                assert item.activity.name in stops


def test_no_transport_by_default_and_plan_is_unchanged():
    base = plan_trip(make())
    with_t = plan_trip(make(), transport=MockTransport())
    assert base.legs == [] and not any("transport" in line for line in base.transcript)
    assert base.total == with_t.total                # transport is information only
    assert [i.title for d in base.days for i in d.items] == \
           [i.title for d in with_t.days for i in d.items]


# ------------------------------------------------------------ service, CLI, app
def test_service_flags():
    assert build_plan("Delhi", "Goa", D1, D2, 120000).legs == []
    assert build_plan("Delhi", "Goa", D1, D2, 120000, transport=True).legs


def test_google_maps_without_key_still_works_and_says_so(monkeypatch):
    monkeypatch.delenv("GOOGLE_MAPS_API_KEY", raising=False)
    plan = build_plan("Delhi", "Goa", D1, D2, 120000, transport=True, google_maps=True)
    assert plan.legs and any("no GOOGLE_MAPS_API_KEY" in n for n in plan.notes)


GOA = ["--origin", "Delhi", "--destination", "Goa", "--start", "2026-12-20",
       "--end", "2026-12-25", "--budget", "120000", "--travelers", "2", "--no-claude"]


def test_cli_transport_section(capsys):
    assert main(GOA + ["--transport"]) == 0
    out = capsys.readouterr().out
    assert "GETTING AROUND" in out and "Car/taxi" in out and " km" in out


def test_cli_without_flag_has_no_transport_section(capsys):
    main(GOA)
    assert "GETTING AROUND" not in capsys.readouterr().out


def test_cli_json_includes_transport(capsys):
    main(GOA + ["--transport", "--json"])
    data = json.loads(capsys.readouterr().out)
    assert data["transport"] and data["transport"][0]["options"][0]["mode"] == "walk"


def test_web_app_shows_transport_by_default(monkeypatch):
    monkeypatch.delenv("MAPS_EMBED_API_KEY", raising=False)
    at = AppTest.from_file(APP, default_timeout=60).run()
    at.button[0].click().run()
    assert not at.exception
    assert any("Getting around" in s.value for s in at.subheader)
    assert at.selectbox                               # the trip picker for the map


# ------------------------------------------------------------ free OpenStreetMap provider
from travel_planner.transport import OSMTransport, day_stops, leaflet_html  # noqa: E402


class FakeOSM:
    """Pretends to be Nominatim (list of places) and OSRM (route JSON)."""

    def __init__(self, unknown=(), fail=None, no_route=False):
        self.unknown, self.fail, self.no_route = set(unknown), fail, no_route
        self.urls = []
        self.headers = []

    def __call__(self, url, headers):
        self.urls.append(url)
        self.headers.append(headers)
        if self.fail:
            raise self.fail
        if "nominatim" in url:
            if any(u.lower() in url.lower().replace("+", " ") for u in self.unknown):
                return []
            return [{"lat": "15.50", "lon": "73.80"}]
        if self.no_route:
            return {"code": "NoRoute", "routes": []}
        speed = 5 if "routed-foot" in url else 15 if "routed-bike" in url else 40
        return {"code": "Ok", "routes": [{"duration": 6000 / speed * 3.6, "distance": 6000}]}


def osm(**kw):
    http = FakeOSM(**kw.pop("fake", {}))
    return OSMTransport(http_get=http, sleep=lambda s: None, **kw), http


def test_osm_measures_walk_bike_car_and_estimates_the_rest():
    t, http = osm()
    opts = {o.mode: o for o in t.route_options("Hotel", "Fort", "Goa")}
    assert [opts[m].source for m in MODES] == ["osm", "osm", "estimate", "osm", "estimate"]
    assert opts["car"].km == 6.0 and opts["car"].minutes < opts["walk"].minutes
    assert opts["two_wheeler"].minutes == round(opts["car"].minutes * 0.9)
    assert "OpenStreetMap" in t.source_note()


def test_osm_requests_are_polite_and_well_formed():
    t, http = osm(user_agent="me (me@example.com)")
    t.route_options("Hotel", "Fort", "Goa")
    assert all(h["User-Agent"] == "me (me@example.com)" for h in http.headers)
    nominatim = [u for u in http.urls if "nominatim" in u]
    routes = [u for u in http.urls if "routed-" in u]
    assert len(nominatim) == 2 and len(routes) == 3
    assert any("routed-foot" in u for u in routes) and any("routed-bike" in u for u in routes)
    assert all("overview=false" in u for u in routes)


def test_osm_pauses_between_geocodes():
    pauses = []
    http = FakeOSM()
    t = OSMTransport(http_get=http, pause=1.0, sleep=pauses.append)
    t.route_options("A", "B", "Goa")
    assert pauses == [1.0, 1.0]


def test_osm_caches_places_and_legs():
    t, http = osm()
    t.route_options("Hotel", "Fort", "Goa")
    t.route_options("Hotel", "Fort", "Goa")
    t.route_options("Fort", "Hotel", "Goa")           # both places already known
    assert len([u for u in http.urls if "nominatim" in u]) == 2


def test_osm_unknown_place_falls_back_for_that_leg_only():
    t, _ = osm(fake=dict(unknown=["Made Up Tour"]))
    opts = t.route_options("Hotel", "Made Up Tour", "Goa")
    assert all(o.source == "estimate" for o in opts) and not t.disabled
    assert "does not know" in t.source_note()
    assert any(o.source == "osm" for o in t.route_options("Hotel", "Fort", "Goa"))


def test_osm_no_route_means_not_available():
    t, _ = osm(fake=dict(no_route=True))
    opts = {o.mode: o for o in t.route_options("A", "B", "Goa")}
    assert not opts["walk"].available and not opts["car"].available


def test_osm_network_error_falls_back_and_stops_trying():
    t, http = osm(fake=dict(fail=OSError("blocked")))
    t.route_options("A", "B", "Goa")
    n = len(http.urls)
    t.route_options("C", "D", "Goa")
    assert len(http.urls) == n and t.disabled
    assert "ESTIMATES" in t.source_note()


def test_osm_call_limit():
    t, http = osm(max_calls=3)
    t.route_options("A", "B", "Goa")                  # needs 5 calls, only 3 allowed
    assert len(http.urls) == 3
    assert "call limit" in t.source_note()


def test_osm_locate_uses_real_coordinates_when_known():
    t, _ = osm(fake=dict(unknown=["Nowhere"]))
    assert t.locate("Fort", "Goa") == (15.50, 73.80)
    assert t.locate("Nowhere", "Goa") == coords("Goa", "Nowhere")


def test_osm_end_to_end_through_the_orchestrator():
    t, _ = osm()
    plan = plan_trip(make(), transport=t)
    assert plan.legs and plan.legs[0].origin_xy == (15.50, 73.80)
    assert any(o.source == "osm" for leg in plan.legs for o in leg.options)
    assert any("OpenStreetMap" in n for n in plan.notes)


def test_service_and_cli_osm_flag_without_network_still_works(capsys, monkeypatch):
    def offline(url, headers):
        raise OSError("no network in tests")
    monkeypatch.setattr("travel_planner.transport._urllib_get", offline)
    monkeypatch.setattr("travel_planner.transport.OSMTransport.from_env",
                        classmethod(lambda cls: cls(http_get=offline, sleep=lambda s: None)))
    assert main(GOA + ["--osm"]) == 0
    out = capsys.readouterr().out
    assert "GETTING AROUND" in out and "ESTIMATES" in out


# ------------------------------------------------------------ the free map
def test_leaflet_page_has_pins_and_cannot_be_broken_by_a_name():
    html = leaflet_html([("Hotel </script><b>x</b>", (15.5, 73.8)), ("Fort", (15.6, 73.9))])
    assert "tile.openstreetmap.org" in html and "OpenStreetMap contributors" in html
    assert "</script><b>" not in html                 # the name cannot close our script tag
    assert '"n": 2' in html and "15.6" in html


def test_day_stops_follow_the_visiting_order():
    plan = plan_trip(make(), transport=MockTransport())
    first_day = [x for x in plan.legs if x.day == plan.legs[0].day]
    stops = day_stops(first_day)
    assert stops[0][0] == first_day[0].origin and len(stops) == len(first_day) + 1
