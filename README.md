# Multi-agent travel planner

Give it a budget, a destination and dates. A team of agents plans the trip:

- **FlightAgent**: picks the best outbound and return pair under a price cap
- **StayAgent**: picks a hotel, preferring the area with the best activities
- **ActivityAgent**: builds a day-by-day itinerary around flight times and hotel
- **Orchestrator**: splits the budget, then negotiates (tighten if over, upgrade if under)

Agents only talk through a message bus, so every decision can be traced with `-v`.
Claude is optional: with `ANTHROPIC_API_KEY` set it ranks activities by your
interests and writes the summary. Without a key everything runs on rules.
Prices are sample data, not live fares.

## Setup
    python -m venv .venv
    .venv\Scripts\activate
    pip install -r requirements-dev.txt

## Run
    python -m travel_planner --origin Delhi --destination Goa ^
        --start 2026-12-20 --end 2026-12-25 --budget 120000 --travelers 2 ^
        --interests beach,food

Useful flags: `-v` (show agent messages), `--json`, `--no-claude`.
Exit code: 0 = within budget, 1 = planned but over budget, 2 = bad input.

## Web app and REST API
    streamlit run app.py
    uvicorn travel_planner.api:app --reload      # docs at http://127.0.0.1:8000/docs

## Live flight prices (optional)
Create a Duffel account, put the test key in `DUFFEL_API_KEY`, then add `--live`
(CLI) or tick "Live flight prices" (web app). Stays and activities remain sample
data. Any failure falls back to samples and the plan says so. Amadeus Self-Service
was shut down in July 2026, so it is no longer a free option.

## Transport times and distances (optional)
Add `--transport` (CLI), `"transport": true` (API) or tick "Transport times and distances"
(web app). A TransportAgent joins the team after the plan is decided and works out every trip
between the airport, hotel and activities: walk, bicycle, scooter, car and public transport,
each with minutes and km, plus an "Open in Google Maps" link. It never changes the budget.

**Free option, no key:** add `--osm` (CLI), `"osm_maps": true` (API) or tick "Use free
OpenStreetMap data". Walk, bicycle and car times come from OpenStreetMap routing; public
transport and scooter stay estimates (there is no free timetable API). The web app draws the
day on a free OpenStreetMap map. These are volunteer-run public servers: light use only, and
set `OSM_USER_AGENT` to your contact. Places it cannot find fall back to estimates.

Without either, these are estimates. For real Google data, add `--maps` and set two keys:

| Variable | Used for | Where to create it |
|---|---|---|
| `GOOGLE_MAPS_API_KEY` | Routes API (times and distances), server side only | Google Cloud, enable **Routes API**, restrict the key to that API |
| `MAPS_EMBED_API_KEY` | the map inside the web app | enable **Maps Embed API**, restrict to HTTP referrers (your site) |

Use two keys: the embed key is visible in the page, so it must be restricted and must not be
the one that can bill you for routes. Set a budget alert and a quota in Google Cloud, and
use `TRANSPORT_MODES=car,transit` and `TRANSPORT_MAX_CALLS` to limit billed requests.

## Real famous places (optional, free)
Add `--places` (CLI), `"real_places": true` (API) or tick "Real famous places (OpenStreetMap)".
For any city it finds the well-known attractions (museums, forts, monuments, viewpoints,
beaches, temples, parks) from OpenStreetMap, ranked by how well documented they are on
Wikipedia/Wikidata. They go into your itinerary, and the plan lists the top 8 with a link to
read about each one and how to reach it from your hotel (add `--transport` or `--osm` for the
travel times). Entry fees are not in the data, so prices are rough estimates by type.
Hotels and food/spa/nightlife experiences are still sample data.

## Docker
    docker build -t travel-planner .
    docker run -p 8501:8501 travel-planner

## Report
See docs/PROJECT_REPORT.md for the design, justification and limitations.

## Test
    python -m pytest

## Layout
    travel_planner/
      models.py      data classes
      providers.py   fake flights, stays, activities (swap for real APIs)
      bus.py         message bus
      llm.py         optional Claude helper with safe fallbacks
      cli.py         command-line interface
      service.py     one build_plan() shared by CLI, API and web app
      api.py         REST API (FastAPI)
      providers_live.py  live flights with fallback
      transport.py   transport estimates + Google Routes with fallback
      agents/        base, flights, stay, activities, transport, orchestrator
    app.py           Streamlit web app
    tests/
