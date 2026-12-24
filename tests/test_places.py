import json
from datetime import date
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from travel_planner.agents.orchestrator import plan_trip
from travel_planner.cli import main
from travel_planner.models import TripRequest
from travel_planner.providers import MockProvider
from travel_planner.providers_places import (OSMPlacesProvider, classify, fame, info_url,
                                             parse_places)
from travel_planner.service import build_plan
from travel_planner.transport import GoogleTransport, MockTransport, OSMTransport, place_url

D1, D2 = date(2026, 12, 20), date(2026, 12, 25)
APP = str(Path(__file__).resolve().parent.parent / "app.py")


def el(i, name, lat, lon, kind="node", **tags):
    base = {"type": kind, "id": i, "tags": dict(name=name, **tags)}
    if kind == "node":
        base.update(lat=lat, lon=lon)
    else:
        base["center"] = {"lat": lat, "lon": lon}
    return base


OVERPASS = {"elements": [
    el(1, "Fort Aguada", 15.49, 73.77, historic="fort", wikipedia="en:Fort Aguada", wikidata="Q1", heritage="2"),
    el(2, "Basilica of Bom Jesus", 15.50, 73.91, "way", amenity="place_of_worship", wikipedia="en:Basilica of Bom Jesus", wikidata="Q2"),
    el(3, "Baga Beach", 15.55, 73.75, natural="beach", wikidata="Q3"),
    el(4, "Tiny Lookout", 15.40, 73.80, tourism="viewpoint"),
    el(5, "State Museum", 15.49, 73.83, tourism="museum", website="https://museum.example"),
    el(6, "Fort Aguada", 15.0, 73.0, historic="fort"),          # duplicate name: dropped
    {"type": "node", "id": 7, "lat": 1, "lon": 1, "tags": {"tourism": "attraction"}},   # no name
    {"type": "node", "id": 8, "tags": {"name": "No Position", "tourism": "attraction"}},
]}


class FakeOSM:
    """Pretends to be Nominatim and Overpass."""

    def __init__(self, overpass=OVERPASS, centre=None, fail=None):
        self.overpass = overpass
        self.centre = [{"lat": "15.50", "lon": "73.83"}] if centre is None else centre
        self.fail, self.urls = fail, []

    def __call__(self, url, headers):
        self.urls.append(url)
        if self.fail:
            raise self.fail
        return self.centre if "nominatim" in url else self.overpass


@pytest.fixture(autouse=True)
def clear_cache():
    OSMPlacesProvider._shared.clear()
    yield
    OSMPlacesProvider._shared.clear()


def provider(**kw):
    return OSMPlacesProvider(MockProvider(), http_get=kw.pop("http", FakeOSM()),
                             sleep=lambda s: None, **kw)


def make(**kw):
    values = dict(origin="Delhi", destination="Goa", start_date=D1, end_date=D2,
                  budget=120000, travelers=2, interests=["history", "beach"])
    values.update(kw)
    return TripRequest(**values)


# ------------------------------------------------------------ parsing
def test_famous_places_rank_first_and_junk_is_dropped():
    places = parse_places(OVERPASS, "Goa")
    names = [p.name for p in places]
    assert names[:2] == ["Fort Aguada", "Basilica of Bom Jesus"]       # Wikipedia + heritage first
    assert names.count("Fort Aguada") == 1 and "No Position" not in names
    assert len(places) == 5                                            # nameless one skipped too
    assert places[0].rating > places[-1].rating and places[0].rating <= 4.9


def test_places_keep_coordinates_including_way_centres():
    by = {p.name: p for p in parse_places(OVERPASS, "Goa")}
    assert by["Fort Aguada"].xy == (15.49, 73.77)
    assert by["Basilica of Bom Jesus"].xy == (15.50, 73.91)           # from "center"


@pytest.mark.parametrize("tags,category", [
    ({"tourism": "museum"}, "culture"), ({"historic": "fort"}, "history"),
    ({"natural": "beach"}, "beach"), ({"tourism": "viewpoint"}, "nature"),
    ({"tourism": "theme_park"}, "adventure"), ({"amenity": "place_of_worship"}, "history"),
    ({"leisure": "park"}, "nature"), ({"tourism": "attraction"}, "culture")])
def test_classification(tags, category):
    assert classify(tags)[0] == category


def test_theme_parks_are_full_day_and_viewpoints_are_free():
    assert classify({"tourism": "theme_park"})[1] >= 6
    assert classify({"tourism": "viewpoint"})[3] == 0


def test_fame_orders_documented_places_higher():
    assert fame({"wikipedia": "en:X"}) > fame({"wikidata": "Q1"}) > fame({"name": "x"}) == 0


def test_info_links():
    assert info_url({"wikipedia": "en:Fort Aguada"}, {}) == "https://en.wikipedia.org/wiki/Fort_Aguada"
    assert info_url({"website": "https://a.example"}, {}) == "https://a.example"
    assert info_url({"website": "javascript:alert(1)"}, {"type": "way", "id": 5}) == \
        "https://www.openstreetmap.org/way/5"                       # unsafe schemes are ignored


# ------------------------------------------------------------ the provider
def test_real_places_replace_the_template_attractions_but_keep_experiences():
    p = provider()
    acts = p.search_activities("Goa")
    assert acts[0].name == "Fort Aguada" and acts[0].lat == 15.49
    assert {a.category for a in acts if a.lat is None} <= {"food", "relaxation", "nightlife", "shopping"}
    assert len({a.id for a in acts}) == len(acts)
    assert "REAL" in p.places_note() and "OpenStreetMap" in p.places_note()


def test_provider_asks_nominatim_then_overpass_politely():
    http = FakeOSM()
    pauses = []
    OSMPlacesProvider(http_get=http, sleep=pauses.append, user_agent="me").search_activities("Goa")
    assert "nominatim" in http.urls[0] and "overpass" in http.urls[1]
    assert "around%3A15000%2C15.50%2C73.83" in http.urls[1] and pauses == [1.0]


def test_results_are_cached_per_city():
    http = FakeOSM()
    p = provider(http=http)
    p.search_activities("Goa")
    p.search_activities("goa")
    assert len(http.urls) == 2


def test_network_failure_falls_back_to_sample_activities():
    p = provider(http=FakeOSM(fail=OSError("blocked")))
    acts = p.search_activities("Goa")
    assert acts == MockProvider().search_activities("Goa")
    assert "SAMPLE" in p.places_note() and "blocked" in p.places_note()


def test_unknown_city_and_empty_results_fall_back():
    p = provider(http=FakeOSM(centre=[]))
    assert p.search_activities("Atlantis") == MockProvider().search_activities("Atlantis")
    assert "does not know" in p.places_note()
    OSMPlacesProvider._shared.clear()
    q = provider(http=FakeOSM(overpass={"elements": []}))
    q.search_activities("Nowhere")
    assert "no attractions" in q.places_note()


def test_flights_and_stays_still_come_from_the_base_provider():
    p = provider()
    assert p.search_flights("Delhi", "Goa", D1, "outbound") == MockProvider().search_flights("Delhi", "Goa", D1, "outbound")
    assert len(p.search_stays("Goa", D1, D2)) == 6


# ------------------------------------------------------------ the whole trip
def test_itinerary_uses_real_places():
    plan = plan_trip(make(), provider=provider())
    scheduled = {i.activity.name for d in plan.days for i in d.items if i.activity}
    assert scheduled & {"Fort Aguada", "Basilica of Bom Jesus", "Baga Beach", "State Museum"}


def test_famous_places_list_marks_what_is_in_the_itinerary():
    plan = plan_trip(make(), provider=provider(), show_places=True)
    assert plan.places and plan.places[0].place.name == "Fort Aguada"
    assert plan.places[0].in_itinerary or any(a.in_itinerary for a in plan.places)
    assert all(a.options == [] for a in plan.places)              # no transport agent: no routes
    assert any("get_top_places" in line for line in plan.transcript)


def test_places_and_transport_together_give_routes_from_the_hotel():
    plan = plan_trip(make(), provider=provider(), transport=MockTransport())
    assert plan.places
    for a in plan.places:
        assert [o.mode for o in a.options] and a.fastest() is not None
        assert a.maps_url.startswith("https://www.google.com/maps/dir/")
    assert any("orchestrator -> transport: reach" in line for line in plan.transcript)


def test_known_coordinates_are_used_not_made_up_ones():
    t = MockTransport()
    plan = plan_trip(make(), provider=provider(), transport=t)
    fort = next(a for a in plan.places if a.place.name == "Fort Aguada")
    assert t.locate("Fort Aguada", "Goa") == (15.49, 73.77)
    km = fort.options[3].km                                         # car
    assert 1 < km < 40                                              # a believable distance


def test_hotel_is_placed_once_and_consistently():
    t = MockTransport()
    plan = plan_trip(make(), provider=provider(), transport=t)
    spot = t.locate(plan.stay.name, "Goa")
    assert 15.3 < spot[0] < 15.6 and 73.7 < spot[1] < 73.95


def test_osm_routing_does_not_geocode_places_it_already_knows():
    calls = []

    def http(url, headers):
        calls.append(url)
        if "nominatim" in url:
            return []                                               # would fail if asked
        return {"code": "Ok", "routes": [{"duration": 600, "distance": 3000}]}

    t = OSMTransport(http_get=http, sleep=lambda s: None)
    plan = plan_trip(make(), provider=provider(), transport=t)
    fort = next(a for a in plan.places if a.place.name == "Fort Aguada")
    assert any(o.source == "osm" for o in fort.options)


def test_google_gets_exact_coordinates_for_known_places():
    seen = []

    def http(url, headers, body):
        seen.append(body)
        return {"routes": [{"duration": "600s", "distanceMeters": 3000}]}

    g = GoogleTransport(api_key="k", http_post=http)
    g.remember("Fort Aguada", "Goa", (15.49, 73.77))
    g.route_options("Hotel X", "Fort Aguada", "Goa")
    assert seen[0]["destination"] == {"location": {"latLng": {"latitude": 15.49, "longitude": 73.77}}}
    assert seen[0]["origin"] == {"address": "Hotel X, Goa"}


def test_place_url_prefers_coordinates():
    assert "destination=15.49%2C73.77" in place_url("Fort", "Goa", (15.49, 73.77))
    assert "destination=Fort%2C+Goa" in place_url("Fort", "Goa")


# ------------------------------------------------------------ service, CLI, app
def test_service_without_the_flag_has_no_places():
    assert build_plan("Delhi", "Goa", D1, D2, 120000).places == []


def offline(url, headers):
    raise OSError("offline")


def test_service_places_flag_offline_falls_back_and_says_so(monkeypatch):
    monkeypatch.setattr("travel_planner.service.OSMPlacesProvider",
                        lambda base: OSMPlacesProvider(base, http_get=offline, sleep=lambda s: None))
    plan = build_plan("Delhi", "Goa", D1, D2, 120000, real_places=True)
    assert plan.places and plan.days
    assert any("SAMPLE" in n and "offline" in n for n in plan.notes)


GOA = ["--origin", "Delhi", "--destination", "Goa", "--start", "2026-12-20", "--end", "2026-12-25",
       "--budget", "120000", "--travelers", "2", "--no-claude"]


def test_cli_prints_famous_places_with_routes(capsys, monkeypatch):
    monkeypatch.setattr("travel_planner.service.OSMPlacesProvider",
                        lambda base: OSMPlacesProvider(base, http_get=FakeOSM(), sleep=lambda s: None))
    assert main(GOA + ["--places", "--transport", "--interests", "history"]) == 0
    out = capsys.readouterr().out
    assert "FAMOUS PLACES AND HOW TO GET THERE" in out
    assert "Fort Aguada" in out and "wikipedia.org/wiki/Fort_Aguada" in out
    assert "Car/taxi" in out and "[in your itinerary]" in out


def test_cli_json_has_places(capsys, monkeypatch):
    monkeypatch.setattr("travel_planner.service.OSMPlacesProvider",
                        lambda base: OSMPlacesProvider(base, http_get=FakeOSM(), sleep=lambda s: None))
    main(GOA + ["--places", "--transport", "--json"])
    data = json.loads(capsys.readouterr().out)
    assert data["places"][0]["name"] == "Fort Aguada" and data["places"][0]["lat"] == 15.49
    assert data["places"][0]["options"]


def test_web_app_lists_places_when_ticked(monkeypatch):
    monkeypatch.setattr("travel_planner.service.OSMPlacesProvider",
                        lambda base: OSMPlacesProvider(base, http_get=FakeOSM(), sleep=lambda s: None))
    at = AppTest.from_file(APP, default_timeout=60).run()
    next(c for c in at.checkbox if c.label.startswith("Real famous places")).check()
    at.button[0].click().run()
    assert not at.exception
    assert any("Famous places" in s.value for s in at.subheader)
    assert any("Fort Aguada" in e.label for e in at.expander)
