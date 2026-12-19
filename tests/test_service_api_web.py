from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from streamlit.testing.v1 import AppTest

from travel_planner.api import app
from travel_planner.service import build_plan

APP = str(Path(__file__).resolve().parent.parent / "app.py")
D1, D2 = date(2026, 12, 20), date(2026, 12, 25)
client = TestClient(app)
BODY = {"origin": "Delhi", "destination": "Goa", "start_date": "2026-12-20",
        "end_date": "2026-12-25", "budget": 120000, "travelers": 2,
        "interests": ["beach", "food"]}


def test_build_plan_works_offline():
    plan = build_plan("Delhi", "Goa", D1, D2, 120000, 2, ["beach"])
    assert plan.within_budget and plan.days


def test_build_plan_rejects_bad_input():
    with pytest.raises(ValueError):
        build_plan("Delhi", "Goa", D2, D1, 120000)


def test_live_flag_without_key_adds_a_sample_note(monkeypatch):
    monkeypatch.delenv("DUFFEL_API_KEY", raising=False)
    plan = build_plan("Delhi", "Goa", D1, D2, 120000, live_flights=True)
    assert any("SAMPLE" in n for n in plan.notes)


def test_api_health():
    assert client.get("/health").json() == {"status": "ok"}


def test_api_plan_returns_a_plan():
    r = client.post("/plan", json=BODY)
    assert r.status_code == 200
    data = r.json()
    assert data["within_budget"] and len(data["itinerary"]) == 6
    assert "transcript" not in data


def test_api_can_include_transcript():
    r = client.post("/plan", json=dict(BODY, include_transcript=True))
    assert r.json()["transcript"]


def test_api_bad_dates_give_422():
    r = client.post("/plan", json=dict(BODY, start_date="2026-12-25", end_date="2026-12-20"))
    assert r.status_code == 422


def test_api_missing_field_gives_422():
    assert client.post("/plan", json={"origin": "Delhi"}).status_code == 422


def test_web_app_starts_and_shows_a_plan():
    at = AppTest.from_file(APP, default_timeout=30).run()
    assert not at.exception
    assert at.info                                   # the "fill in the form" hint
    at.button[0].click().run()                        # submit with the defaults
    assert not at.exception
    assert at.metric                                  # Total / Budget / Left over
