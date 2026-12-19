"""Data models that the agents pass to each other."""
import math
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import List, Optional


@dataclass
class TripRequest:
    origin: str
    destination: str
    start_date: date
    end_date: date
    budget: float               # total budget for the whole group
    travelers: int = 1
    interests: List[str] = field(default_factory=list)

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
