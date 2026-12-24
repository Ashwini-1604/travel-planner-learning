"""Data models that the agents pass to each other."""
import math
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Dict, List, Optional


def money(amount: float) -> str:
    return f"Rs {amount:,.0f}"


@dataclass
class TripRequest:
    origin: str
    destination: str
    start_date: date
    end_date: date
    budget: float               # total budget for the whole group
    travelers: int = 1
    interests: List[str] = field(default_factory=list)
    daily_misc_per_person: float = 1500.0   # food + local transport reserve

    def __post_init__(self):
        if self.end_date <= self.start_date:
            raise ValueError("End date must be after the start date.")
        if self.budget <= 0:
            raise ValueError("Budget must be positive.")
        if self.travelers < 1:
            raise ValueError("Need at least one traveler.")
        self.interests = [i.strip().lower() for i in self.interests if i.strip()]

    @property
    def nights(self) -> int:
        return (self.end_date - self.start_date).days

    @property
    def days(self) -> int:
        return self.nights + 1

    @property
    def rooms(self) -> int:
        """Two people share a room."""
        return math.ceil(self.travelers / 2)


@dataclass
class FlightOption:
    id: str
    airline: str
    direction: str              # "outbound" or "return"
    from_city: str
    to_city: str
    depart: datetime
    arrive: datetime
    price: float                # per person
    stops: int


@dataclass
class StayOption:
    id: str
    name: str
    kind: str                   # hostel, hotel, resort...
    area: str
    rating: float
    price_per_night: float      # per room
    distance_to_center_km: float
    amenities: List[str]

    def total(self, nights: int, rooms: int) -> float:
        return self.price_per_night * nights * rooms


@dataclass
class Activity:
    id: str
    name: str
    category: str
    area: str
    price: float                # per person
    duration_hours: float
    best_time: str              # "morning", "afternoon", "evening"
    rating: float
    lat: Optional[float] = None     # known for real places
    lon: Optional[float] = None
    url: str = ""                   # where to read about it (Wikipedia, website)

    @property
    def xy(self) -> Optional[tuple]:
        return (self.lat, self.lon) if self.lat is not None and self.lon is not None else None

    @property
    def full_day(self) -> bool:
        return self.duration_hours >= 6


@dataclass
class ScheduledItem:
    slot: str                   # "morning", "afternoon", "evening", "full day" or a time
    title: str
    activity: Optional[Activity] = None


@dataclass
class DayPlan:
    day: date
    items: List[ScheduledItem] = field(default_factory=list)


@dataclass
class ModeOption:
    """One way of getting between two places."""
    mode: str                   # walk, bike, two_wheeler, car, transit
    minutes: float
    km: float
    available: bool = True      # False: no sensible route by this mode
    source: str = "estimate"    # "estimate" or "google"


@dataclass
class Leg:
    """One trip between two places on one day, with every transport option."""
    day: date
    origin: str
    destination: str
    options: List[ModeOption]
    maps_url: str = ""          # opens this route in Google Maps
    origin_xy: Optional[tuple] = None        # (lat, lon), for drawing a map
    dest_xy: Optional[tuple] = None

    def available(self) -> List[ModeOption]:
        return [o for o in self.options if o.available]

    def fastest(self) -> Optional[ModeOption]:
        return min(self.available(), key=lambda o: o.minutes, default=None)


@dataclass
class Access:
    """A famous place and every way of getting there from the hotel."""
    place: Activity
    options: List[ModeOption]
    maps_url: str = ""
    in_itinerary: bool = False

    def fastest(self) -> Optional[ModeOption]:
        return min([o for o in self.options if o.available], key=lambda o: o.minutes, default=None)


@dataclass
class TripPlan:
    """The finished product the orchestrator hands back."""
    request: TripRequest
    outbound: FlightOption
    inbound: FlightOption
    stay: StayOption
    days: List[DayPlan]
    costs: Dict[str, float]
    notes: List[str] = field(default_factory=list)
    summary: str = ""
    transcript: List[str] = field(default_factory=list)
    legs: List[Leg] = field(default_factory=list)       # filled when transport is switched on
    places: List[Access] = field(default_factory=list)  # top places + how to reach them

    @property
    def total(self) -> float:
        return sum(self.costs.values())

    @property
    def within_budget(self) -> bool:
        return self.total <= self.request.budget + 1e-6
