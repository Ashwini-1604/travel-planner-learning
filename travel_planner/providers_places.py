"""Stage 12: real famous places for any destination, from free OpenStreetMap data.

  Nominatim  turns the city name into coordinates.
  Overpass   lists the attractions around it: museums, forts, monuments, viewpoints,
             beaches, parks, temples and so on.

"Famous" is judged by a simple, honest proxy: places that have a Wikipedia or Wikidata
link in OpenStreetMap, are heritage-listed or are tagged as tourist attractions rank
first. Entry fees are NOT in the data, so the prices here are rough estimates by type.

Same rules as the other live stages: any failure falls back to the sample activities
and the reason is remembered, results are cached, the HTTP call is injectable for tests.

NOTE: written from the public Nominatim and Overpass docs and tested here only against
fake servers. Run it once for a real city and check the places look right.
"""
import os
from typing import Callable, Dict, List, Optional
from urllib.parse import quote, quote_plus

from .models import Activity
from .providers import AREAS, MockProvider, _rng
from .transport import NOMINATIM_URL, _urllib_get

OVERPASS_URL = "https://overpass-api.de/api/interpreter"

# The kinds of place we ask for. Parks need a Wikidata link so tiny local ones are skipped.
QUERY_TEMPLATE = """[out:json][timeout:25];
(
  nwr["tourism"~"^(attraction|museum|gallery|viewpoint|zoo|aquarium|theme_park)$"]["name"](around:{r},{lat},{lon});
  nwr["historic"~"^(monument|castle|fort|memorial|archaeological_site|ruins|palace)$"]["name"](around:{r},{lat},{lon});
  nwr["natural"="beach"]["name"](around:{r},{lat},{lon});
  nwr["leisure"~"^(park|garden)$"]["name"]["wikidata"](around:{r},{lat},{lon});
  nwr["amenity"="place_of_worship"]["name"]["wikipedia"](around:{r},{lat},{lon});
);
out center tags 250;"""

# Things that are not places: still offered, from the sample data.
EXPERIENCE_CATEGORIES = {"food", "relaxation", "nightlife", "shopping"}


def classify(tags: Dict[str, str]):
    """(category, hours, best time, rough price per person in INR) for one place."""
    tourism, historic = tags.get("tourism"), tags.get("historic")
    fee = tags.get("fee") == "yes"
    if tourism in ("museum", "gallery"):
        return "culture", 2.5, "afternoon", 300
    if tourism == "viewpoint":
        return "nature", 1.5, "evening", 0
    if tourism in ("zoo", "aquarium"):
        return "nature", 4.0, "morning", 400
    if tourism == "theme_park":
        return "adventure", 6.0, "morning", 2500
    if historic:
        return "history", 2.0, "morning", 300 if fee else 100 if historic in ("fort", "castle", "palace") else 0
    if tags.get("natural") == "beach":
        return "beach", 3.0, "afternoon", 0
    if tags.get("leisure") in ("park", "garden"):
        return "nature", 2.0, "morning", 100 if fee else 0
    if tags.get("amenity") == "place_of_worship":
        return "history", 1.5, "morning", 0
    return "culture", 2.0, "morning", 400 if fee else 0


def fame(tags: Dict[str, str]) -> float:
    """How well known a place probably is, judged from how much it is documented."""
    return (2.0 * ("wikipedia" in tags) + 1.0 * ("wikidata" in tags)
            + 0.5 * ("heritage" in tags) + 0.3 * (tags.get("tourism") in ("attraction", "museum"))
            + 0.2 * ("website" in tags or "contact:website" in tags))


def info_url(tags: Dict[str, str], element: dict) -> str:
    wiki = tags.get("wikipedia")
    if wiki and ":" in wiki:
        lang, title = wiki.split(":", 1)
        return f"https://{lang}.wikipedia.org/wiki/{quote(title.replace(' ', '_'))}"
    site = tags.get("website") or tags.get("contact:website")
    if site and site.startswith(("http://", "https://")):
        return site
    return f"https://www.openstreetmap.org/{element.get('type', 'node')}/{element.get('id', '')}"


def parse_places(data: dict, destination: str, limit: int = 30) -> List[Activity]:
    """An Overpass reply -> our Activity objects, most famous first."""
    ranked, seen = [], set()
    for el in data.get("elements", []):
        tags = el.get("tags") or {}
        name = (tags.get("name:en") or tags.get("name") or "").strip()
        point = el if "lat" in el else el.get("center") or {}
        if not name or name.lower() in seen or "lat" not in point:
            continue
        seen.add(name.lower())
        ranked.append((fame(tags), name, tags, el, point))
    ranked.sort(key=lambda r: (-r[0], r[1]))
    places = []
    for i, (score, name, tags, el, point) in enumerate(ranked[:limit]):
        category, hours, best, price = classify(tags)
        places.append(Activity(
            id=f"P{i + 1}", name=name, category=category,
            area=_rng("area", destination, name).choice(AREAS),
            price=float(price), duration_hours=hours, best_time=best,
            rating=round(min(4.9, 3.9 + score * 0.25), 1),
            lat=float(point["lat"]), lon=float(point["lon"]), url=info_url(tags, el)))
    return places


class OSMPlacesProvider:
    """Real attractions from OpenStreetMap; flights and stays come from `base`."""

    _shared: Dict[str, List[Activity]] = {}        # one lookup per city per program run

    def __init__(self, base=None, http_get: Callable[[str, Dict[str, str]], object] = _urllib_get,
                 user_agent: Optional[str] = None, radius_m: int = 15000, limit: int = 30,
                 pause: float = 1.0, sleep: Callable[[float], None] = None):
        import time
        self.base = base or MockProvider()
        self._get = http_get
        self.user_agent = user_agent or os.environ.get(
            "OSM_USER_AGENT", "travel-planner-learning/1.0 (student project)")
        self.radius_m, self.limit, self.pause = radius_m, limit, pause
        self._sleep = sleep or time.sleep
        self.real_places = 0
        self.fallback_reason: Optional[str] = None

    # ---------- unchanged: delegate to the base provider ----------
    def search_flights(self, *args, **kwargs):
        return self.base.search_flights(*args, **kwargs)

    def search_stays(self, *args, **kwargs):
        return self.base.search_stays(*args, **kwargs)

    # ---------- the new part ----------
    def search_activities(self, destination: str) -> List[Activity]:
        key = destination.strip().lower()
        if key in self._shared:
            self.real_places = sum(1 for a in self._shared[key] if a.lat is not None)
            return self._shared[key]
        sample = self.base.search_activities(destination)
        try:
            real = self._real_places(destination)
        except Exception as e:                        # network down, blocked, odd reply
            self.fallback_reason = repr(e)
            return sample
        if not real:
            self.fallback_reason = f"OpenStreetMap lists no attractions for '{destination}'"
            return sample
        experiences = [a for a in sample if a.category in EXPERIENCE_CATEGORIES]
        self.real_places = len(real)
        self._shared[key] = real + experiences
        return self._shared[key]

    def _real_places(self, destination: str) -> List[Activity]:
        headers = {"User-Agent": self.user_agent}
        self._sleep(self.pause)                       # Nominatim: at most 1 request/second
        found = self._get(f"{NOMINATIM_URL}?q={quote_plus(destination)}&format=json&limit=1", headers)
        if not found:
            raise LookupError(f"OpenStreetMap does not know the place '{destination}'")
        query = QUERY_TEMPLATE.format(r=self.radius_m, lat=found[0]["lat"], lon=found[0]["lon"])
        data = self._get(f"{OVERPASS_URL}?data={quote(query)}", headers)
        return parse_places(data, destination, self.limit)

    def places_note(self) -> str:
        if self.real_places:
            return (f"Famous places are REAL (OpenStreetMap, {self.real_places} found, ranked by "
                    "Wikipedia/Wikidata links); entry fees are rough estimates by type.")
        return ("Famous places are SAMPLE data (OpenStreetMap lookup unavailable: "
                f"{self.fallback_reason or 'not searched'}).")
