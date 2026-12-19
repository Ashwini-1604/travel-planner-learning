"""Stage 5 + 6: the stay agent. Picks accommodation, preferring areas near the
activities, and can tighten or upgrade on request."""
from ..models import StayOption, TripRequest
from ..providers import MockProvider
from .base import Agent

MIN_RATING = 3.8


class StayAgent(Agent):
    name = "stay"

    def __init__(self, provider=None, bus=None):
        super().__init__(bus)
        self.provider = provider or MockProvider()
        self.request = None
        self.options = []
        self.hotspots = []      # areas where the activities are, learned from a peer
        self.choice = None

    # ---------- searching ----------
    def _search(self, request: TripRequest) -> None:
        self.request = request
        found = self.provider.search_stays(
            request.destination, request.start_date, request.end_date)
        good = [s for s in found if s.rating >= MIN_RATING]
        self.options = good or found          # never end up with nothing

    # ---------- scoring ----------
    def _cost(self, stay: StayOption) -> float:
        return stay.total(self.request.nights, self.request.rooms)

    def _quality(self, stay: StayOption) -> float:
        """Higher is better."""
        q = (stay.rating - 3.5) * 10 - stay.distance_to_center_km * 0.6
        if stay.area in self.hotspots:
            q += 3                            # close to what the group will be doing
        if "breakfast" in stay.amenities:
            q += 1
        if self.request.travelers >= 3 and stay.kind in ("apartment", "resort"):
            q += 1.5
        return q

    def _pick(self, cap: float, price_weight: float = 1.0) -> StayOption:
        """Best quality per rupee among the stays we can afford.

        A bigger price_weight makes us more frugal; a smaller one lets quality win.
        """
        affordable = [s for s in self.options if self._cost(s) <= cap]
        if not affordable:
            return min(self.options, key=self._cost)     # cheapest we can do
        top_cost = max(self._cost(s) for s in affordable) or 1
        return max(affordable,
                   key=lambda s: self._quality(s) - price_weight * 10 * self._cost(s) / top_cost)

    def _result(self, cap: float) -> dict:
        cost = self._cost(self.choice)
        near = " - near the activity hotspots" if self.choice.area in self.hotspots else ""
        return {
            "stay": self.choice,
            "cost": cost,
            "within_cap": cost <= cap,
            "note": f"{self.choice.name} ({self.choice.kind}, {self.choice.rating} stars, "
                    f"{self.choice.area}){near}",
        }

    # ---------- talking to peers ----------
    def _ask_hotspots(self, request: TripRequest) -> list:
        if self.bus is None or not self.bus.knows("activities"):
            return []
        return self.ask("activities", "get_hotspots", request=request).get("areas", [])

    # ---------- message handlers ----------
    def on_quote(self, request: TripRequest) -> dict:
        self._search(request)
        cheapest = min(self.options, key=self._cost)
        ideal = max(self.options, key=self._quality)
        return {"min": self._cost(cheapest), "ideal": self._cost(ideal)}

    def on_plan(self, request: TripRequest, cap: float) -> dict:
        self._search(request)
        self.hotspots = self._ask_hotspots(request)      # agent-to-agent message
        self.choice = self._pick(cap)
        return self._result(cap)

    def on_tighten(self, cap: float) -> dict:
        self.choice = self._pick(cap, price_weight=3.0)
        return self._result(cap)

    def on_upgrade(self, cap: float) -> dict:
        self.choice = self._pick(cap, price_weight=0.2)
        return self._result(cap)

    def on_get_location(self) -> dict:
        """Other agents ask this to learn where the group is staying."""
        if not self.choice:
            return {"area": None, "name": None}
        return {"area": self.choice.area, "name": self.choice.name}
