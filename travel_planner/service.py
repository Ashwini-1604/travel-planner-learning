"""Stage 9: one place that builds a plan, shared by the CLI, the REST API and the web app."""
from datetime import date
from typing import List, Optional

from .agents.orchestrator import plan_trip
from .llm import LLM
from .models import TripPlan, TripRequest
from .providers import MockProvider
from .providers_live import HybridProvider
from .providers_places import OSMPlacesProvider
from .transport import GoogleTransport, MockTransport, OSMTransport


def make_llm(use_claude: bool = True) -> LLM:
    """Claude is on only if the user wants it AND a key exists."""
    return LLM.from_env() if use_claude else LLM()


def make_provider(live_flights: bool = False, real_places: bool = False):
    base = HybridProvider.from_env() if live_flights else MockProvider()
    return OSMPlacesProvider(base) if real_places else base


def make_transport(transport: bool = False, google_maps: bool = False, osm_maps: bool = False):
    """None = no transport agent; MockTransport = estimates; OSMTransport = free
    OpenStreetMap data; GoogleTransport = Google (needs a key)."""
    if not transport:
        return None
    if google_maps:
        return GoogleTransport.from_env()
    return OSMTransport.from_env() if osm_maps else MockTransport()


def build_plan(origin: str, destination: str, start: date, end: date, budget: float,
               travelers: int = 1, interests: Optional[List[str]] = None,
               use_claude: bool = False, live_flights: bool = False,
               verbose: bool = False, printer=print,
               transport: bool = False, google_maps: bool = False,
               osm_maps: bool = False, real_places: bool = False) -> TripPlan:
    """Validate the inputs, run the team, and return the finished plan.

    Raises ValueError for bad input (end before start, budget <= 0, ...)."""
    request = TripRequest(origin, destination, start, end, budget, travelers,
                          interests or [])
    provider = make_provider(live_flights, real_places)
    plan = plan_trip(request, provider=provider, llm=make_llm(use_claude),
                     verbose=verbose, printer=printer,
                     transport=make_transport(transport, google_maps, osm_maps),
                     show_places=real_places)
    if live_flights:
        plan.notes.append(getattr(provider, "base", provider).flight_source_note())
    if real_places:
        plan.notes.append(provider.places_note())
    return plan
