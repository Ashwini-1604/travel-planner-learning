"""Stage 11: transport times and distances between the places on a trip.

Two providers, same interface:  route_options(origin, destination, city) -> [ModeOption]

  MockTransport    estimates from made-up coordinates. Free, offline, deterministic.
  GoogleTransport  real times and distances from Google's Routes API, with a safe
                   fallback to MockTransport (the reason is remembered and shown).

Design rules (same as the live flights stage):
  * Any problem falls back to estimates and the plan says so.
  * Every pair of places is cached: the agents ask the same question many times.
  * A hard cap on API calls, because each leg costs up to five requests.
  * The HTTP call is injectable, so tests need no network and no key.

NOTE: written from Google's public docs and tested only against a fake server.
Try one real request in your own project before trusting it.
"""
import math
import os
import urllib.error
from typing import Callable, Dict, List, Optional, Tuple
from urllib.parse import quote_plus

from .models import ModeOption
from .providers import _rng
from .providers_live import _urllib_post

MODES = ("walk", "bike", "two_wheeler", "car", "transit")
LABELS = {"walk": "Walk", "bike": "Bicycle", "two_wheeler": "Scooter/bike taxi",
          "car": "Car/taxi", "transit": "Public transport"}

ROUTES_URL = "https://routes.googleapis.com/directions/v2:computeRoutes"
GOOGLE_MODE = {"walk": "WALK", "bike": "BICYCLE", "two_wheeler": "TWO_WHEELER",
               "car": "DRIVE", "transit": "TRANSIT"}
URL_MODE = {"walk": "walking", "bike": "bicycling", "two_wheeler": "two-wheeler",
            "car": "driving", "transit": "transit"}
EMBED_MODE = {"walk": "walking", "bike": "bicycling", "two_wheeler": "driving",
              "car": "driving", "transit": "transit"}


# ---------------------------------------------------------------- map links
def _place(label: str, city: str) -> str:
    return f"{label}, {city}" if city and city.lower() not in label.lower() else label


def directions_url(origin: str, destination: str, mode: str, city: str = "") -> str:
    """A normal Google Maps link. Free, needs no API key."""
    return ("https://www.google.com/maps/dir/?api=1"
            f"&origin={quote_plus(_place(origin, city))}"
            f"&destination={quote_plus(_place(destination, city))}"
            f"&travelmode={URL_MODE[mode]}")


def place_url(name: str, city: str = "", xy=None, mode: str = "transit") -> str:
    """Directions TO a place from wherever the traveller currently is. Uses exact
    coordinates when we have them, so it works even for places with duplicate names."""
    target = f"{xy[0]},{xy[1]}" if xy else _place(name, city)
    return ("https://www.google.com/maps/dir/?api=1"
            f"&destination={quote_plus(target)}&travelmode={URL_MODE[mode]}")


def embed_url(embed_key: str, origin: str, destination: str, mode: str, city: str = "") -> str:
    """An iframe-able map (Maps Embed API). The key ends up in the page, so use a
    separate key that is restricted to the Maps Embed API and your website."""
    return ("https://www.google.com/maps/embed/v1/directions"
            f"?key={quote_plus(embed_key)}"
            f"&origin={quote_plus(_place(origin, city))}"
            f"&destination={quote_plus(_place(destination, city))}"
            f"&mode={EMBED_MODE[mode]}")


# ---------------------------------------------------------------- estimates
CITY_CENTRES = {
    "goa": (15.4909, 73.8278), "delhi": (28.6139, 77.2090), "mumbai": (19.0760, 72.8777),
    "jaipur": (26.9124, 75.7873), "bangalore": (12.9716, 77.5946), "chennai": (13.0827, 80.2707),
    "kolkata": (22.5726, 88.3639), "hyderabad": (17.3850, 78.4867), "pune": (18.5204, 73.8567),
    "kochi": (9.9312, 76.2673), "udaipur": (24.5854, 73.7125), "varanasi": (25.3176, 82.9739),
    "dubai": (25.2048, 55.2708), "bali": (-8.4095, 115.1889), "lisbon": (38.7223, -9.1393),
}


def coords(city: str, label: str) -> Tuple[float, float]:
    """Made-up but stable coordinates: the same place always lands on the same spot,
    within a few km of the city centre (airports are further out)."""
    key = city.strip().lower()
    lat0, lon0 = CITY_CENTRES.get(key) or (
        _rng("centre", key).uniform(-35, 55), _rng("centre-lon", key).uniform(-120, 140))
    spread = 0.18 if "airport" in label.lower() else 0.05      # degrees, about 20 km vs 5 km
    rng = _rng("coords", key, label)
    return lat0 + rng.uniform(-spread, spread), lon0 + rng.uniform(-spread, spread)


def haversine_km(a: Tuple[float, float], b: Tuple[float, float]) -> float:
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = (math.sin((la2 - la1) / 2) ** 2
         + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2)
    return 6371.0 * 2 * math.asin(math.sqrt(h))


ROAD_FACTOR = 1.3                      # roads are longer than the straight line
SPEED_KMH = {"walk": 5, "bike": 15, "two_wheeler": 25, "car": 24, "transit": 18}
WAIT_MIN = {"car": 4, "two_wheeler": 3, "transit": 8}


def estimate_options(straight_km: float) -> List[ModeOption]:
    road_km = straight_km * ROAD_FACTOR
    options = []
    for mode in MODES:
        speed = SPEED_KMH[mode]
        if road_km > 10 and mode == "car":
            speed = 40                 # faster once we leave the city streets
        if road_km > 10 and mode == "two_wheeler":
            speed = 32
        minutes = road_km / speed * 60 + WAIT_MIN.get(mode, 0)
        available = not ((mode == "walk" and road_km > 5)
                         or (mode == "bike" and road_km > 15)
                         or (mode == "transit" and road_km < 0.8))
        options.append(ModeOption(mode, round(minutes), round(road_km, 1), available, "estimate"))
    return options


class MockTransport:
    """Offline estimates. Not real routes: good enough to build and test the feature."""

    def __init__(self):
        self._known: Dict[tuple, Tuple[float, float]] = {}

    def remember(self, label: str, city: str, xy: Tuple[float, float]) -> None:
        """Tell the provider where a place really is."""
        self._known[(city.lower(), label.lower())] = xy

    def route_options(self, origin: str, destination: str, city: str) -> List[ModeOption]:
        km = haversine_km(self.locate(origin, city), self.locate(destination, city))
        return estimate_options(km)

    def locate(self, label: str, city: str) -> Tuple[float, float]:
        return self._known.get((city.lower(), label.lower())) or coords(city, label)

    def source_note(self) -> str:
        return "Transport times and distances are ESTIMATES (straight-line distance with typical speeds)."


# ---------------------------------------------------------------- Google
def parse_route(data: dict, mode: str) -> ModeOption:
    """One Routes API reply -> one ModeOption. An empty reply means 'no route by this mode'."""
    routes = data.get("routes") or []
    if not routes:
        return ModeOption(mode, 0, 0.0, available=False, source="google")
    r = routes[0]
    seconds = float(str(r["duration"]).rstrip("s"))
    return ModeOption(mode, round(seconds / 60), round(r.get("distanceMeters", 0) / 1000, 1),
                      True, "google")


class GoogleTransport:
    def __init__(self, api_key: Optional[str] = None,
                 http_post: Callable[[str, Dict[str, str], dict], dict] = _urllib_post,
                 modes=MODES, max_calls: int = 60, fallback=None):
        self.api_key = api_key
        self._post = http_post
        self.modes = tuple(modes)
        self.max_calls = max_calls
        self.fallback = fallback or MockTransport()
        self._cache: Dict[tuple, List[ModeOption]] = {}
        self._known: Dict[tuple, Tuple[float, float]] = {}
        self.calls = 0                       # real API requests made
        self.live_legs = 0
        self.fallback_reasons: List[str] = []
        self.disabled = False                # set after a key / quota / network problem

    @classmethod
    def from_env(cls) -> "GoogleTransport":
        wanted = os.environ.get("TRANSPORT_MODES")
        modes = [m for m in (wanted or "").split(",") if m in MODES] or MODES
        return cls(api_key=os.environ.get("GOOGLE_MAPS_API_KEY"), modes=modes,
                   max_calls=int(os.environ.get("TRANSPORT_MAX_CALLS", "60")))

    def route_options(self, origin: str, destination: str, city: str) -> List[ModeOption]:
        key = (origin.lower(), destination.lower(), city.lower())
        if key not in self._cache:
            self._cache[key] = self._live_or_estimate(origin, destination, city)
        return self._cache[key]

    def _live_or_estimate(self, origin, destination, city) -> List[ModeOption]:
        try:
            if not self.api_key:
                raise RuntimeError("no GOOGLE_MAPS_API_KEY set")
            if self.disabled:
                raise RuntimeError("live lookups switched off after an earlier error")
            if self.calls + len(self.modes) > self.max_calls:
                raise RuntimeError(f"call limit of {self.max_calls} reached")
            options = [self._one(origin, destination, city, m) for m in self.modes]
            self.live_legs += 1
            return options
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 429):        # bad key, API not enabled, quota
                self.disabled = True
            return self._fall_back(origin, destination, city, f"HTTP {e.code}")
        except RuntimeError as e:
            return self._fall_back(origin, destination, city, str(e))
        except Exception as e:                   # network down, odd reply, ...
            self.disabled = True
            return self._fall_back(origin, destination, city, repr(e))

    def _one(self, origin, destination, city, mode) -> ModeOption:
        headers = {"X-Goog-Api-Key": self.api_key,
                   "X-Goog-FieldMask": "routes.duration,routes.distanceMeters",
                   "Content-Type": "application/json"}
        body = {"origin": self._waypoint(origin, city),
                "destination": self._waypoint(destination, city),
                "travelMode": GOOGLE_MODE[mode]}
        self.calls += 1
        return parse_route(self._post(ROUTES_URL, headers, body), mode)

    def _fall_back(self, origin, destination, city, reason) -> List[ModeOption]:
        self.fallback_reasons.append(f"{origin} -> {destination}: {reason}")
        return self.fallback.route_options(origin, destination, city)

    def remember(self, label: str, city: str, xy: Tuple[float, float]) -> None:
        self._known[(label.lower(), city.lower())] = xy
        self.fallback.remember(label, city, xy)

    def locate(self, label: str, city: str) -> Tuple[float, float]:
        return self.fallback.locate(label, city)      # Google legs are drawn by address

    def _waypoint(self, label: str, city: str) -> dict:
        xy = self._known.get((label.lower(), city.lower()))
        if xy:                                         # exact point beats a guessed address
            return {"location": {"latLng": {"latitude": xy[0], "longitude": xy[1]}}}
        return {"address": _place(label, city)}

    def source_note(self) -> str:
        if self.live_legs and not self.fallback_reasons:
            return f"Transport times and distances are LIVE (Google Routes, {self.calls} requests)."
        if self.live_legs:
            return (f"Transport is partly live ({self.live_legs} legs); "
                    f"{len(self.fallback_reasons)} fell back to estimates ({self.fallback_reasons[0]}).")
        reason = self.fallback_reasons[0] if self.fallback_reasons else "not used"
        return f"Transport times and distances are ESTIMATES (live lookup unavailable: {reason})."


# ---------------------------------------------------------------- OpenStreetMap (free)
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
OSRM_URL = "https://routing.openstreetmap.de/routed-{profile}/route/v1/driving/{lon1},{lat1};{lon2},{lat2}"
OSRM_PROFILE = {"walk": "foot", "bike": "bike", "car": "car"}     # modes OSM can really route


def _urllib_get(url: str, headers: Dict[str, str]) -> object:
    import json
    import urllib.request
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode())


class OSMTransport:
    """Free and keyless: Nominatim finds the places, OSRM measures walk, bicycle and car
    routes. OpenStreetMap has no public transport timetables, and scooter times are
    derived from the car route, so those two stay estimates (and are labelled as such).

    Be a polite guest: these are volunteer-run public servers (max 1 geocode per second,
    light use only). Results are cached, and `max_calls` caps requests per plan.
    Put your contact in OSM_USER_AGENT, as the Nominatim usage policy asks.
    """

    def __init__(self, http_get: Callable[[str, Dict[str, str]], object] = _urllib_get,
                 user_agent: Optional[str] = None, max_calls: int = 150,
                 pause: float = 1.0, sleep: Callable[[float], None] = None, fallback=None):
        import time
        self._get = http_get
        self.user_agent = user_agent or os.environ.get(
            "OSM_USER_AGENT", "travel-planner-learning/1.0 (student project)")
        self.max_calls, self.pause = max_calls, pause
        self._sleep = sleep or time.sleep
        self.fallback = fallback or MockTransport()
        self._places: Dict[tuple, Optional[Tuple[float, float]]] = {}
        self._cache: Dict[tuple, List[ModeOption]] = {}
        self.calls = 0
        self.live_legs = 0
        self.fallback_reasons: List[str] = []
        self.disabled = False

    @classmethod
    def from_env(cls) -> "OSMTransport":
        return cls(max_calls=int(os.environ.get("TRANSPORT_MAX_CALLS", "150")))

    # ---------- talking to the servers ----------
    def _fetch(self, url: str) -> object:
        if self.calls >= self.max_calls:
            raise RuntimeError(f"call limit of {self.max_calls} reached")
        self.calls += 1
        return self._get(url, {"User-Agent": self.user_agent})

    def _geocode(self, label: str, city: str) -> Optional[Tuple[float, float]]:
        key = (label.lower(), city.lower())
        if key not in self._places:
            self._sleep(self.pause)                       # Nominatim: at most 1 request/second
            url = f"{NOMINATIM_URL}?q={quote_plus(_place(label, city))}&format=json&limit=1"
            found = self._fetch(url)
            self._places[key] = (float(found[0]["lat"]), float(found[0]["lon"])) if found else None
        return self._places[key]

    @staticmethod
    def _parse(data: dict, mode: str) -> ModeOption:
        routes = data.get("routes") or []
        if data.get("code") != "Ok" or not routes:
            return ModeOption(mode, 0, 0.0, available=False, source="osm")
        r = routes[0]
        return ModeOption(mode, round(r["duration"] / 60), round(r["distance"] / 1000, 1),
                          True, "osm")

    def _live(self, origin, destination, city) -> List[ModeOption]:
        a, b = self._geocode(origin, city), self._geocode(destination, city)
        if a is None or b is None:
            raise LookupError(f"OpenStreetMap does not know '{origin if a is None else destination}'")
        measured = {}
        for mode, profile in OSRM_PROFILE.items():
            url = OSRM_URL.format(profile=profile, lat1=a[0], lon1=a[1], lat2=b[0], lon2=b[1])
            measured[mode] = self._parse(self._fetch(url + "?overview=false"), mode)
        car = measured["car"]
        km = car.km or measured["walk"].km
        scooter = ModeOption("two_wheeler", round(car.minutes * 0.9), car.km, car.available,
                             "estimate")
        transit = by_mode_estimate(km, "transit")
        return [measured["walk"], measured["bike"], scooter, car, transit]

    # ---------- the provider interface ----------
    def route_options(self, origin: str, destination: str, city: str) -> List[ModeOption]:
        key = (origin.lower(), destination.lower(), city.lower())
        if key not in self._cache:
            self._cache[key] = self._live_or_estimate(origin, destination, city)
        return self._cache[key]

    def _live_or_estimate(self, origin, destination, city) -> List[ModeOption]:
        try:
            if self.disabled:
                raise RuntimeError("live lookups switched off after an earlier error")
            options = self._live(origin, destination, city)
            self.live_legs += 1
            return options
        except (LookupError, RuntimeError) as e:          # unknown place, call limit
            return self._fall_back(origin, destination, city, str(e).strip("'"))
        except Exception as e:                            # network down, blocked, odd reply
            self.disabled = True
            return self._fall_back(origin, destination, city, repr(e))

    def _fall_back(self, origin, destination, city, reason) -> List[ModeOption]:
        self.fallback_reasons.append(f"{origin} -> {destination}: {reason}")
        return self.fallback.route_options(origin, destination, city)

    def remember(self, label: str, city: str, xy: Tuple[float, float]) -> None:
        self._places[(label.lower(), city.lower())] = xy      # no geocoding needed
        self.fallback.remember(label, city, xy)

    def locate(self, label: str, city: str) -> Tuple[float, float]:
        """Real coordinates when OpenStreetMap knows the place, otherwise made-up ones."""
        try:
            if not self.disabled:
                found = self._geocode(label, city)
                if found:
                    return found
        except Exception:
            self.disabled = True
        return self.fallback.locate(label, city)

    def source_note(self) -> str:
        base = "walk, bicycle and car are from OpenStreetMap routing; public transport and scooter are estimates"
        if self.live_legs and not self.fallback_reasons:
            return f"Transport times and distances: {base}."
        if self.live_legs:
            return (f"Transport is partly from OpenStreetMap ({self.live_legs} legs, {base}); "
                    f"{len(self.fallback_reasons)} legs are estimates ({self.fallback_reasons[0]}).")
        reason = self.fallback_reasons[0] if self.fallback_reasons else "not used"
        return f"Transport times and distances are ESTIMATES (OpenStreetMap lookup unavailable: {reason})."


def by_mode_estimate(road_km: float, mode: str) -> ModeOption:
    """An estimate for one mode, given a road distance that is already known."""
    option = [o for o in estimate_options(road_km / ROAD_FACTOR) if o.mode == mode][0]
    return ModeOption(mode, option.minutes, round(road_km, 1), option.available, "estimate")


# ---------------------------------------------------------------- free map (Leaflet + OSM tiles)
def day_stops(legs) -> List[Tuple[str, Tuple[float, float]]]:
    """The places of one day in visiting order, from that day's legs."""
    stops = []
    for i, leg in enumerate(legs):
        if i == 0 and leg.origin_xy:
            stops.append((leg.origin, leg.origin_xy))
        if leg.dest_xy:
            stops.append((leg.destination, leg.dest_xy))
    return stops


def leaflet_html(stops: List[Tuple[str, Tuple[float, float]]], height: int = 420,
                 line: bool = True) -> str:
    """A self-contained map page: numbered pins joined by a dashed line, on free
    OpenStreetMap tiles. No API key. Names are passed as JSON so odd characters
    in a place name can never break out of the script."""
    import json
    data = json.dumps([{"n": i + 1, "name": name, "lat": xy[0], "lon": xy[1]}
                       for i, (name, xy) in enumerate(stops)]).replace("</", "<\\/")
    return f"""<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<div id="map" style="height:{height - 10}px;border-radius:8px"></div>
<script>
const stops = {data};
const map = L.map('map');
L.tileLayer('https://tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png',
  {{maxZoom: 19, attribution: '&copy; OpenStreetMap contributors'}}).addTo(map);
const pts = stops.map(s => [s.lat, s.lon]);
stops.forEach(s => L.marker([s.lat, s.lon]).addTo(map).bindPopup(s.n + '. ' + s.name));
if ({'true' if line else 'false'} && pts.length > 1) L.polyline(pts, {{dashArray: '6 8'}}).addTo(map);
if (pts.length) map.fitBounds(pts, {{padding: [30, 30], maxZoom: 15}});
</script>"""
