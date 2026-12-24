"""Stage 9: a REST API.   Run:  uvicorn travel_planner.api:app --reload
Then open http://127.0.0.1:8000/docs for an interactive page."""
from datetime import date
from typing import List

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

from .cli import plan_to_dict
from .service import build_plan

app = FastAPI(title="Multi-agent travel planner", version="1.0")


class PlanRequest(BaseModel):
    origin: str
    destination: str
    start_date: date
    end_date: date
    budget: float = Field(..., description="total budget in INR")
    travelers: int = 1
    interests: List[str] = []
    use_claude: bool = False          # off by default: it costs money
    live_flights: bool = False
    transport: bool = False           # add transport times and distances
    google_maps: bool = False         # use Google Maps data for them (needs a key)
    osm_maps: bool = False            # free OpenStreetMap data, no key
    real_places: bool = False         # real famous places (OpenStreetMap), no key
    include_transcript: bool = False


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/plan")
def plan(req: PlanRequest):
    try:
        trip = build_plan(req.origin, req.destination, req.start_date, req.end_date,
                          req.budget, req.travelers, req.interests,
                          use_claude=req.use_claude, live_flights=req.live_flights,
                          transport=req.transport, google_maps=req.google_maps,
                          osm_maps=req.osm_maps, real_places=req.real_places)
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))
    result = plan_to_dict(trip)
    if req.include_transcript:
        result["transcript"] = trip.transcript
    return result
