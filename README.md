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
      agents/        base, flights, stay, activities, orchestrator
    app.py           Streamlit web app
    tests/
