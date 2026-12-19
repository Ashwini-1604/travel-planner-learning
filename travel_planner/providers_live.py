"""Stage 10: live flight prices, with a safe fallback to sample data.

Only flights are live (Duffel's search API). Stays and activities stay on the
MockProvider, because they are the cheap part to fake and the hard part to source.

Design rules:
  * Any problem (no key, unknown city, network error, empty answer) falls back to
    the sample data, and the reason is remembered so the user can be told.
  * Every search is cached, because the agents ask the same question many times
    and live APIs charge or rate-limit per call.
  * The HTTP call is injectable, so tests run without a network or a key.

NOTE: written from Duffel's public docs and tested here only against a fake
server. Check a real sandbox response once before trusting it.
"""
import json
import os
import urllib.request
from datetime import date, datetime
from typing import Callable, Dict, List, Optional

from .models import FlightOption
from .providers import MockProvider

DUFFEL_URL = "https://api.duffel.com/air/offer_requests?return_offers=true"

CITY_TO_IATA = {
    "delhi": "DEL", "mumbai": "BOM", "bangalore": "BLR", "chennai": "MAA",
    "kolkata": "CCU", "hyderabad": "HYD", "pune": "PNQ", "goa": "GOI",
    "jaipur": "JAI", "kochi": "COK", "udaipur": "UDR", "varanasi": "VNS",
    "dubai": "DXB", "bali": "DPS", "singapore": "SIN", "bangkok": "BKK",
    "london": "LHR", "paris": "CDG", "new york": "JFK", "tokyo": "HND",
}

# Rough fallback exchange rates. Real rates move: override with e.g. FX_USD_INR=88.
DEFAULT_FX_TO_INR = {"INR": 1.0, "USD": 85.0, "EUR": 92.0, "GBP": 108.0, "AED": 23.0}


def to_inr(amount: float, currency: str) -> float:
    currency = currency.upper()
    rate = os.environ.get(f"FX_{currency}_INR")
    rate = float(rate) if rate else DEFAULT_FX_TO_INR.get(currency)
    if rate is None:
        raise ValueError(f"no exchange rate for {currency}; set FX_{currency}_INR")
    return amount * rate


def iata(city: str) -> str:
    try:
        return CITY_TO_IATA[city.strip().lower()]
    except KeyError:
        raise ValueError(f"no airport code known for '{city}'")


def _urllib_post(url: str, headers: Dict[str, str], body: dict) -> dict:
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=headers,
                                 method="POST")
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode())


def parse_offers(data: dict, origin: str, destination: str, direction: str,
                 limit: int = 12) -> List[FlightOption]:
    """Turn a Duffel offer_requests response into our FlightOption objects."""
    flights = []
    for i, offer in enumerate(data["data"]["offers"][:limit]):
        segments = offer["slices"][0]["segments"]
        carrier = segments[0].get("marketing_carrier") or segments[0].get("operating_carrier")
        flights.append(FlightOption(
            id=f"{direction[:2].upper()}L{i + 1}",
            airline=(carrier or {}).get("name", "Unknown airline"),
            direction=direction,
            from_city=origin.title(),
            to_city=destination.title(),
            depart=datetime.fromisoformat(segments[0]["departing_at"]),
            arrive=datetime.fromisoformat(segments[-1]["arriving_at"]),
            price=round(to_inr(float(offer["total_amount"]), offer["total_currency"]), -1),
            stops=len(segments) - 1,
        ))
    return sorted(flights, key=lambda f: f.depart)


class HybridProvider(MockProvider):
    """Live flights where possible, sample data for everything else."""

    def __init__(self, api_key: Optional[str] = None,
                 http_post: Callable[[str, Dict[str, str], dict], dict] = _urllib_post):
        self.api_key = api_key
        self._post = http_post
        self._cache: Dict[tuple, List[FlightOption]] = {}
        self.live_searches = 0          # how many real API calls were made
        self.fallback_reasons: List[str] = []

    @classmethod
    def from_env(cls) -> "HybridProvider":
        return cls(api_key=os.environ.get("DUFFEL_API_KEY"))

    def search_flights(self, origin: str, destination: str, day: date,
                       direction: str) -> List[FlightOption]:
        key = (origin.lower(), destination.lower(), day, direction)
        if key not in self._cache:
            self._cache[key] = self._live_or_sample(origin, destination, day, direction)
        return self._cache[key]

    def _live_or_sample(self, origin, destination, day, direction):
        try:
            if not self.api_key:
                raise RuntimeError("no DUFFEL_API_KEY set")
            body = {"data": {
                "slices": [{"origin": iata(origin), "destination": iata(destination),
                            "departure_date": day.isoformat()}],
                "passengers": [{"type": "adult"}],
                "cabin_class": "economy",
            }}
            headers = {"Authorization": f"Bearer {self.api_key}",
                       "Duffel-Version": "v2",
                       "Content-Type": "application/json",
                       "Accept": "application/json"}
            data = self._post(DUFFEL_URL, headers, body)
            self.live_searches += 1
            flights = parse_offers(data, origin, destination, direction)
            if not flights:
                raise RuntimeError("the API returned no flights")
            return flights
        except Exception as e:                       # never let live data break a plan
            self.fallback_reasons.append(f"{origin}->{destination} {day}: {e}")
            return super().search_flights(origin, destination, day, direction)

    def flight_source_note(self) -> str:
        if self.live_searches and not self.fallback_reasons:
            return "Flight prices are LIVE (Duffel); stays and activities are sample data."
        if self.live_searches:
            return ("Flight prices are partly live; some searches fell back to sample data ("
                    + self.fallback_reasons[0] + ").")
        reason = self.fallback_reasons[0] if self.fallback_reasons else "not searched"
        return f"Flight prices are SAMPLE data (live lookup unavailable: {reason})."
