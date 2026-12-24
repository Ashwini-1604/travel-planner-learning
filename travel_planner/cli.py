"""Stage 8: the command-line interface.

Examples:
    python -m travel_planner --origin Delhi --destination Goa \
        --start 2026-12-20 --end 2026-12-25 --budget 120000 --travelers 2 \
        --interests beach,food
    python -m travel_planner --origin Mumbai --destination Dubai \
        --start 2027-01-10 --end 2027-01-14 --budget 60000 --json
"""
import argparse
import json
import sys
from datetime import date, datetime
from typing import List, Optional

from .models import TripPlan, money
from .service import build_plan
from .transport import LABELS


def parse_date(text: str) -> date:
    """argparse 'type' function: turns 2026-12-20 into a date, or explains the problem."""
    try:
        return datetime.strptime(text, "%Y-%m-%d").date()
    except ValueError:
        raise argparse.ArgumentTypeError(f"'{text}' is not a date, use YYYY-MM-DD")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="travel_planner",
        description="Plan a whole trip from a budget, a destination and dates.")
    p.add_argument("--origin", required=True, help="city you start from")
    p.add_argument("--destination", required=True, help="city you are going to")
    p.add_argument("--start", required=True, type=parse_date, help="first day, YYYY-MM-DD")
    p.add_argument("--end", required=True, type=parse_date, help="last day, YYYY-MM-DD")
    p.add_argument("--budget", required=True, type=float, help="total budget in INR")
    p.add_argument("--travelers", type=int, default=1, help="number of people (default 1)")
    p.add_argument("--interests", default="",
                   help="comma-separated, e.g. beach,food,history")
    p.add_argument("-v", "--verbose", action="store_true",
                   help="print every message between the agents")
    p.add_argument("--no-claude", action="store_true",
                   help="ignore ANTHROPIC_API_KEY and use the rule-based agents")
    p.add_argument("--live", action="store_true",
                   help="use live flight prices (needs DUFFEL_API_KEY; falls back to samples)")
    p.add_argument("--transport", action="store_true",
                   help="add transport times and distances between the places on the trip")
    p.add_argument("--places", action="store_true",
                   help="real famous places for the destination from OpenStreetMap, no key; "
                        "add --transport or --osm to see how to reach them")
    p.add_argument("--osm", action="store_true",
                   help="with --transport: FREE real walk/bike/car data from OpenStreetMap, no key")
    p.add_argument("--maps", action="store_true",
                   help="with --transport: use Google Maps data (needs GOOGLE_MAPS_API_KEY)")
    p.add_argument("--json", action="store_true", help="print the plan as JSON")
    return p


def _clock(dt: datetime) -> str:
    return dt.strftime("%a %d %b %H:%M")


def render(plan: TripPlan) -> str:
    """Turn a TripPlan into readable text."""
    r = plan.request
    lines = [
        f"{r.origin.title()} -> {r.destination.title()}   "
        f"{r.start_date:%d %b %Y} to {r.end_date:%d %b %Y}   "
        f"{r.travelers} traveller(s)",
        "",
        plan.summary,
        "",
        "FLIGHTS",
        f"  Out : {plan.outbound.airline}, {_clock(plan.outbound.depart)} -> "
        f"{plan.outbound.arrive:%H:%M}, {plan.outbound.stops} stop(s)",
        f"  Back: {plan.inbound.airline}, {_clock(plan.inbound.depart)} -> "
        f"{plan.inbound.arrive:%H:%M}, {plan.inbound.stops} stop(s)",
        "",
        "STAY",
        f"  {plan.stay.name} ({plan.stay.kind}, {plan.stay.rating} stars, {plan.stay.area})",
        "",
        "ITINERARY",
    ]
    for d in plan.days:
        lines.append(f"  {d.day:%a %d %b}")
        for item in d.items:
            lines.append(f"      {item.slot:>10}  {item.title}")
    if plan.places:
        lines += ["", "FAMOUS PLACES AND HOW TO GET THERE"]
        if any(a.options for a in plan.places):
            lines.append("  (times are from your hotel, assumed to be central)")
        for n, a in enumerate(plan.places, 1):
            p = a.place
            fee = "free" if p.price == 0 else f"about {money(p.price)} per person"
            tag = "   [in your itinerary]" if a.in_itinerary else ""
            lines.append(f"  {n}. {p.name}  ({p.category}, {p.rating} stars, {fee}){tag}")
            if p.url:
                lines.append(f"       {p.url}")
            if a.options:
                ways = [f"{LABELS[o.mode]} {o.minutes:.0f} min, {o.km:.1f} km" if o.available
                        else f"{LABELS[o.mode]} n/a" for o in a.options]
                lines.append("       " + " | ".join(ways))
    if plan.legs:
        lines += ["", "GETTING AROUND"]
        current = None
        for leg in plan.legs:
            if leg.day != current:
                current = leg.day
                lines.append(f"  {leg.day:%a %d %b}")
            lines.append(f"      {leg.origin} -> {leg.destination}")
            for o in leg.options:
                label = LABELS[o.mode]
                if o.available:
                    lines.append(f"          {label:<18}{o.minutes:>4.0f} min  {o.km:>5.1f} km")
                else:
                    lines.append(f"          {label:<18}  not available")
    lines += ["", "COSTS"]
    for name, amount in plan.costs.items():
        lines.append(f"  {name:<24}{money(amount):>14}")
    lines.append(f"  {'TOTAL':<24}{money(plan.total):>14}")
    lines.append(f"  {'BUDGET':<24}{money(r.budget):>14}")
    if plan.notes:
        lines += ["", "NOTES"] + [f"  - {n}" for n in plan.notes]
    return "\n".join(lines)


def plan_to_dict(plan: TripPlan) -> dict:
    """A JSON-friendly version of the plan."""
    return {
        "route": f"{plan.request.origin} -> {plan.request.destination}",
        "summary": plan.summary,
        "total": plan.total,
        "budget": plan.request.budget,
        "within_budget": plan.within_budget,
        "costs": plan.costs,
        "flights": {"outbound": plan.outbound.airline, "return": plan.inbound.airline},
        "stay": plan.stay.name,
        "itinerary": [
            {"date": d.day.isoformat(), "items": [i.title for i in d.items]}
            for d in plan.days
        ],
        "notes": plan.notes,
        "places": [
            {"name": a.place.name, "category": a.place.category, "rating": a.place.rating,
             "price_per_person": a.place.price, "url": a.place.url, "in_itinerary": a.in_itinerary,
             "lat": a.place.lat, "lon": a.place.lon, "maps_url": a.maps_url,
             "options": [{"mode": o.mode, "minutes": o.minutes, "km": o.km,
                          "available": o.available, "source": o.source} for o in a.options]}
            for a in plan.places
        ],
        "transport": [
            {"date": leg.day.isoformat(), "from": leg.origin, "to": leg.destination,
             "maps_url": leg.maps_url,
             "options": [{"mode": o.mode, "minutes": o.minutes, "km": o.km,
                          "available": o.available, "source": o.source}
                         for o in leg.options]}
            for leg in plan.legs
        ],
    }


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)        # exits with code 2 on bad arguments
    interests = [i for i in args.interests.split(",") if i.strip()]
    try:
        plan = build_plan(args.origin, args.destination, args.start, args.end,
                          args.budget, args.travelers, interests,
                          use_claude=not args.no_claude, live_flights=args.live,
                          verbose=args.verbose,
                          transport=args.transport or args.maps or args.osm, google_maps=args.maps,
                          osm_maps=args.osm, real_places=args.places,
                          printer=lambda *a: print(*a, file=sys.stderr))
    except ValueError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(plan_to_dict(plan), indent=2))
    else:
        print(render(plan))
    return 0 if plan.within_budget else 1          # 1 = planned, but over budget


if __name__ == "__main__":
    sys.exit(main())
