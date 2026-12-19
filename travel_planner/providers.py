"""Stage 2: fake but realistic, deterministic travel data."""
import hashlib
import random
from datetime import date, datetime, time, timedelta
from typing import List

from .models import Activity, FlightOption, StayOption

DOMESTIC = {"delhi", "mumbai", "bangalore", "chennai", "kolkata", "hyderabad",
            "pune", "goa", "jaipur", "kochi", "udaipur", "varanasi"}
AIRLINES_DOMESTIC = ["IndiGo", "Air India", "Akasa Air", "SpiceJet"]
AIRLINES_INTL = ["Emirates", "Singapore Airlines", "Air India", "Qatar Airways"]
AREAS = ["Old Town", "Central", "Riverside", "Beachside", "Heritage"]
AMENITIES = ["wifi", "breakfast", "pool", "air-con", "gym", "spa", "parking"]

# (name, kind, rating range, price range per night in INR, km to centre range)
STAY_TEMPLATES = [
    ("{c} Backpackers Hub", "hostel", (3.8, 4.4), (900, 1800), (0.5, 3)),
    ("{a} Comfort Inn", "hotel", (3.6, 4.2), (2500, 4200), (1, 6)),
    ("The {a} Residency", "hotel", (4.0, 4.5), (4000, 6500), (0.5, 4)),
    ("{a} House Boutique Stay", "boutique", (4.4, 4.8), (6000, 9500), (0.5, 3)),
    ("{c} Bay Resort & Spa", "resort", (4.3, 4.8), (9000, 16000), (3, 12)),
    ("The {c} Grand", "luxury", (4.6, 4.9), (16000, 30000), (0.3, 2)),
]

# (name, category, hours, best time, price per person in INR)
ACTIVITY_TEMPLATES = [
    ("{c} old town walking tour", "history", 3, "morning", 800),
    ("{c} main museum", "culture", 2.5, "afternoon", 600),
    ("Local food tasting tour in {c}", "food", 3, "evening", 1800),
    ("{c} markets and shopping streets", "shopping", 3, "afternoon", 0),
    ("Sunset viewpoint over {c}", "nature", 2, "evening", 200),
    ("Day trip to the countryside near {c}", "nature", 8, "morning", 3500),
    ("Cooking class: cuisine of {c}", "food", 3, "morning", 2500),
    ("Adventure activity near {c}", "adventure", 4, "morning", 3000),
    ("Spa afternoon in {c}", "relaxation", 2, "afternoon", 2000),
    ("Live music night in {c}", "nightlife", 3, "evening", 1500),
]


def _rng(*parts) -> random.Random:
    """A random generator seeded from the inputs: same inputs, same numbers.

    We hash with sha256 because Python's built-in hash() of a string
    changes every time the program starts.
    """
    text = "|".join(str(p).lower() for p in parts)
    digest = hashlib.sha256(text.encode()).hexdigest()
    return random.Random(int(digest[:16], 16))


class MockProvider:
    def search_flights(self, origin: str, destination: str, day: date,
                       direction: str) -> List[FlightOption]:
        rng = _rng("flight", origin, destination, day, direction)
        domestic = origin.lower() in DOMESTIC and destination.lower() in DOMESTIC
        airlines = AIRLINES_DOMESTIC if domestic else AIRLINES_INTL
        base_price = rng.randint(3500, 7500) if domestic else rng.randint(14000, 32000)
        base_hours = rng.uniform(1.5, 3) if domestic else rng.uniform(4, 9)

        flights = []
        for i in range(rng.randint(6, 9)):
            depart = datetime.combine(day, time(rng.randint(5, 22), rng.choice([0, 15, 30, 45])))
            stops = rng.choices([0, 1, 2], weights=[6, 3, 1])[0]
            hours = base_hours + stops * rng.uniform(1.5, 4)
            price = base_price * rng.uniform(0.8, 1.6) * (1 - 0.15 * stops)
            flights.append(FlightOption(
                id=f"{direction[:2].upper()}{i + 1}",
                airline=rng.choice(airlines),
                direction=direction,
                from_city=origin.title(),
                to_city=destination.title(),
                depart=depart,
                arrive=depart + timedelta(hours=hours),
                price=round(price, -1),
                stops=stops,
            ))
        return sorted(flights, key=lambda f: f.depart)

    def search_stays(self, destination: str, check_in: date, check_out: date) -> List[StayOption]:
        rng = _rng("stay", destination, check_in, check_out)
        factor = 1.0 if destination.lower() in DOMESTIC else 1.4
        stays = []
        for i, (pattern, kind, rating, price, km) in enumerate(STAY_TEMPLATES):
            area = rng.choice(AREAS)
            stays.append(StayOption(
                id=f"S{i + 1}",
                name=pattern.format(c=destination.title(), a=area),
                kind=kind,
                area=area,
                rating=round(rng.uniform(*rating), 1),
                price_per_night=round(rng.uniform(*price) * factor, -1),
                distance_to_center_km=round(rng.uniform(*km), 1),
                amenities=sorted(rng.sample(AMENITIES, rng.randint(3, 5))),
            ))
        return stays

    def search_activities(self, destination: str) -> List[Activity]:
        rng = _rng("activities", destination)
        return [
            Activity(id=f"A{i + 1}", name=name.format(c=destination.title()),
                     category=cat, area=rng.choice(AREAS), price=float(price),
                     duration_hours=hours, best_time=best,
                     rating=round(rng.uniform(4.0, 4.9), 1))
            for i, (name, cat, hours, best, price) in enumerate(ACTIVITY_TEMPLATES)
        ]
