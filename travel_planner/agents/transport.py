"""Stage 11: the transport agent. Works out how to get between the places in the
itinerary (airport, hotel, each activity) and how long and how far each way is."""
from typing import List

from ..models import Access, Activity, DayPlan, Leg, TripRequest
from ..transport import MockTransport, directions_url, place_url
from .base import Agent


class TransportAgent(Agent):
    name = "transport"

    def __init__(self, provider=None, bus=None):
        super().__init__(bus)
        self.provider = provider or MockTransport()
        self._hotel_placed = set()

    @staticmethod
    def stops_for_day(index: int, last_index: int, day: DayPlan,
                      hotel: str, airport: str) -> List[str]:
        """The places visited this day, in order, e.g. [airport, hotel, museum, hotel]."""
        stops = [hotel] + [i.activity.name for i in day.items if i.activity] + [hotel]
        if index == 0:
            stops.insert(0, airport)
        if index == last_index:
            stops.append(airport)
        cleaned = [stops[0]]
        for s in stops[1:]:
            if s != cleaned[-1]:                 # no "hotel -> hotel" legs
                cleaned.append(s)
        return cleaned

    def _prepare(self, city: str, stay: str, activities: List[Activity]) -> None:
        """Tell the provider where the known places are, so it need not look them up.
        The hotel is sample data with no real address, so we assume it is central:
        the average position of the places we know."""
        if not hasattr(self.provider, "remember"):
            return
        known = [a for a in activities if a.xy]
        for a in known:
            self.provider.remember(a.name, city, a.xy)
        if known and (stay, city) not in self._hotel_placed:
            self._hotel_placed.add((stay, city))          # decide once, stay consistent
            self.provider.remember(stay, city, (sum(a.lat for a in known) / len(known),
                                                sum(a.lon for a in known) / len(known)))

    def _legs(self, request: TripRequest, stay: str, days: List[DayPlan]) -> List[Leg]:
        city = request.destination.title()
        self._prepare(city, stay, [i.activity for d in days for i in d.items if i.activity])
        airport = f"{city} airport"
        legs = []
        for i, day in enumerate(days):
            stops = self.stops_for_day(i, len(days) - 1, day, stay, airport)
            for a, b in zip(stops, stops[1:]):
                options = self.provider.route_options(a, b, city)
                legs.append(Leg(day.day, a, b, options, directions_url(a, b, "transit", city),
                                self.provider.locate(a, city), self.provider.locate(b, city)))
        return legs

    # ---------- message handlers ----------
    def on_legs(self, request: TripRequest, stay: str, days: list) -> dict:
        legs = self._legs(request, stay, days)
        note = self.provider.source_note() if hasattr(self.provider, "source_note") else ""
        return {"legs": legs, "note": note}

    def on_reach(self, request: TripRequest, stay: str, places: list) -> dict:
        """How to get from the hotel to each famous place."""
        city = request.destination.title()
        self._prepare(city, stay, places)
        access = [Access(p, self.provider.route_options(stay, p.name, city),
                         place_url(p.name, city, p.xy)) for p in places]
        return {"access": access}
