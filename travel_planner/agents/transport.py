"""Stage 11: the transport agent. Works out how to get between the places in the
itinerary (airport, hotel, each activity) and how long and how far each way is."""
from typing import List

from ..models import DayPlan, Leg, TripRequest
from ..transport import MockTransport, directions_url
from .base import Agent


class TransportAgent(Agent):
    name = "transport"

    def __init__(self, provider=None, bus=None):
        super().__init__(bus)
        self.provider = provider or MockTransport()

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

    def _legs(self, request: TripRequest, stay: str, days: List[DayPlan]) -> List[Leg]:
        city = request.destination.title()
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
