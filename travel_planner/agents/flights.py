"""Stage 3 + 4 + 6: the flight agent. Finds the best flight pair under a price cap,
answers messages from other agents, and can tighten or upgrade on request."""
from itertools import product

from ..models import FlightOption, TripRequest
from ..providers import MockProvider
from .base import Agent


class FlightAgent(Agent):
    name = "flights"

    def __init__(self, provider=None, bus=None):
        super().__init__(bus)
        self.provider = provider or MockProvider()
        self.request = None
        self.pairs = []        # every (outbound, return) combination
        self.choice = None     # the pair we picked

    # ---------- searching ----------
    def search(self, request: TripRequest) -> None:
        self.request = request
        outbound = self.provider.search_flights(
            request.origin, request.destination, request.start_date, "outbound")
        back = self.provider.search_flights(
            request.destination, request.origin, request.end_date, "return")
        self.pairs = list(product(outbound, back))

    # ---------- scoring ----------
    def cost(self, pair) -> float:
        """Total price for the whole group, both directions."""
        return (pair[0].price + pair[1].price) * self.request.travelers

    @staticmethod
    def comfort_penalty(flight: FlightOption) -> float:
        """A made-up 'unpleasantness' number: higher is worse."""
        hours = (flight.arrive - flight.depart).total_seconds() / 3600
        penalty = flight.stops * 2.5 + hours * 0.5
        if flight.depart.hour < 6 or flight.depart.hour >= 22:
            penalty += 2          # unsociable departure time
        return penalty

    def score(self, pair, value_of_hour: float) -> float:
        """Lower is better: money plus comfort converted into money."""
        comfort = sum(self.comfort_penalty(f) for f in pair)
        return self.cost(pair) + comfort * value_of_hour * self.request.travelers

    # ---------- deciding ----------
    def pick(self, cap: float, value_of_hour: float = 600):
        affordable = [p for p in self.pairs if self.cost(p) <= cap]
        if not affordable:
            return min(self.pairs, key=self.cost)       # cheapest we can do
        return min(affordable, key=lambda p: self.score(p, value_of_hour))

    def _result(self, cap: float) -> dict:
        outbound, back = self.choice
        total = self.cost(self.choice)
        return {
            "outbound": outbound,
            "inbound": back,
            "cost": total,
            "within_cap": total <= cap,
            "note": f"{outbound.airline} out ({outbound.stops} stops), "
                    f"{back.airline} back; {len(self.pairs)} combinations compared",
        }

    # ---------- the agent's public "skills" ----------
    def quote(self, request: TripRequest) -> dict:
        """Tell the boss the cheapest and the 'ideal' price."""
        self.search(request)
        cheapest = min(self.pairs, key=self.cost)
        ideal = min(self.pairs, key=lambda p: self.score(p, 2000))
        return {"min": self.cost(cheapest), "ideal": self.cost(ideal)}

    def plan(self, request: TripRequest, cap: float) -> dict:
        self.search(request)
        self.choice = self.pick(cap)
        return self._result(cap)

    # ---------- message handlers ----------
    def on_quote(self, request: TripRequest) -> dict:
        return self.quote(request)

    def on_plan(self, request: TripRequest, cap: float) -> dict:
        return self.plan(request, cap)

    def on_tighten(self, cap: float) -> dict:
        """Over budget: re-pick under a lower cap, caring more about price."""
        self.choice = self.pick(cap, value_of_hour=150)
        return self._result(cap)

    def on_upgrade(self, cap: float) -> dict:
        """Money to spare: re-pick under a higher cap, caring more about comfort."""
        self.choice = self.pick(cap, value_of_hour=1500)
        return self._result(cap)

    def on_get_schedule(self) -> dict:
        """Other agents ask this to learn when the group lands and leaves."""
        if not self.choice:
            return {"error": "no flights chosen yet"}
        outbound, back = self.choice
        return {"arrive": outbound.arrive, "depart": back.depart}
