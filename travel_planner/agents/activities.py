"""Stage 5: the activity agent. Builds a day-by-day itinerary around the
flight times and the hotel location."""
from collections import Counter
from datetime import datetime, time, timedelta

from ..llm import LLM
from ..models import DayPlan, ScheduledItem, TripRequest
from ..providers import MockProvider
from .base import Agent

# (slot name, start hour, end hour)
SLOTS = [("morning", 9, 13), ("afternoon", 14, 18), ("evening", 19, 22)]

# Which slots an activity may use, given the time of day it is best at.
FLEX = {
    "morning": {"morning", "afternoon"},
    "afternoon": {"afternoon", "morning"},
    "evening": {"evening"},
    "any": {"morning", "afternoon", "evening"},
}


class ActivityAgent(Agent):
    name = "activities"

    def __init__(self, provider=None, bus=None, llm=None):
        super().__init__(bus)
        self.provider = provider or MockProvider()
        self.llm = llm or LLM()          # offline unless we are given a working LLM
        self.request = None
        self.catalog = []
        self.llm_rank = {}               # activity id -> bonus points from Claude

    # ---------- setup and scoring ----------
    def _load(self, request: TripRequest) -> None:
        if self.request == request and self.catalog:
            return                       # already loaded (and Claude already asked)
        self.request = request
        self.catalog = self.provider.search_activities(request.destination)
        self.llm_rank = self._ask_claude_to_rank(request) if self.llm.available else {}

    def _ask_claude_to_rank(self, request: TripRequest) -> dict:
        """Ask Claude which activities suit this group. Any problem gives {} and we
        simply fall back to the rule-based scoring."""
        lines = "\n".join(
            f"{a.id}: {a.name} [{a.category}, Rs {a.price:.0f} per person, {a.duration_hours}h]"
            for a in self.catalog)
        ranked = self.llm.complete_json(
            "You are the activities specialist in a team of travel-planning agents.",
            f"Travellers: {request.travelers}. Interests: "
            f"{', '.join(request.interests) or 'not specified'}. Destination: "
            f"{request.destination}. Rank these activity ids from best to worst fit for "
            f"this group, as a JSON array of ids.\n{lines}")
        if not isinstance(ranked, list):
            return {}
        valid = {a.id for a in self.catalog}
        ids = []
        for x in ranked:                 # never trust the reply: keep only real, unique ids
            if isinstance(x, str) and x in valid and x not in ids:
                ids.append(x)
        n = len(ids) or 1
        return {aid: 3 * (n - i) / n for i, aid in enumerate(ids)}

    def _score(self, activity, stay_area=None) -> float:
        """Higher is better."""
        s = activity.rating
        if activity.category in self.request.interests:
            s += 3                            # matches what the group likes
        s += self.llm_rank.get(activity.id, 0)    # Claude's opinion, if we have one
        if stay_area and activity.area == stay_area:
            s += 0.5                          # close to the hotel
        return s

    # ---------- scheduling ----------
    def _open_slots(self, arrive: datetime, depart: datetime) -> list:
        """For each day, which slots are really usable given landing and take-off."""
        usable_from = arrive + timedelta(hours=2)       # airport, transfer, check-in
        usable_until = depart - timedelta(hours=3)      # be at the airport on time
        result = []
        for i in range(self.request.days):
            day = self.request.start_date + timedelta(days=i)
            names = []
            for name, start, end in SLOTS:
                slot_start = datetime.combine(day, time(start))
                slot_end = datetime.combine(day, time(end))
                if slot_start >= usable_from and slot_end <= usable_until:
                    names.append(name)
            result.append(names)
        return result

    @staticmethod
    def _find_spot(activity, free: list, full_days_left: int):
        """Return (day index, [slots to use]) or None if it doesn't fit anywhere."""
        if activity.full_day:
            if full_days_left <= 0:
                return None
            for i, slots in enumerate(free):
                if {"morning", "afternoon"} <= slots:
                    return i, ["morning", "afternoon"]
            return None
        for i, slots in enumerate(free):
            for slot in ("morning", "afternoon", "evening"):
                if slot in slots and slot in FLEX[activity.best_time]:
                    return i, [slot]
        return None

    def _build(self, cap: float, schedule: dict, stay_area, stay_name: str) -> dict:
        req = self.request
        open_slots = self._open_slots(schedule["arrive"], schedule["depart"])
        free = [set(slots) for slots in open_slots]
        placed = {}                           # (day index, slot) -> Activity
        remaining = list(self.catalog)
        spent = 0.0
        categories = Counter()
        full_days_allowed = max(1, req.days // 3)

        while remaining:
            # Re-sort every round so we don't fill the trip with one category.
            remaining.sort(
                key=lambda a: self._score(a, stay_area) - 1.2 * categories[a.category],
                reverse=True)
            activity = remaining.pop(0)

            price = activity.price * req.travelers
            if spent + price > cap:
                continue
            used = len({a.id for a in placed.values() if a.full_day})
            spot = self._find_spot(activity, free, full_days_allowed - used)
            if spot is None:
                continue

            day_index, slots = spot
            for slot in slots:
                free[day_index].discard(slot)
                placed[(day_index, slot)] = activity
            spent += price
            categories[activity.category] += 1

        days = self._render_days(open_slots, placed, schedule, stay_area, stay_name)
        count = len({a.id for a in placed.values()})
        return {
            "days": days,
            "cost": spent,
            "within_cap": spent <= cap,
            "note": f"{count} activities scheduled across {req.days} days"
                    + (" (ranked with Claude)" if self.llm_rank else ""),
        }

    def _render_days(self, open_slots, placed, schedule, stay_area, stay_name) -> list:
        arrive, depart = schedule["arrive"], schedule["depart"]
        days = []
        for i in range(self.request.days):
            day = DayPlan(self.request.start_date + timedelta(days=i))
            if arrive.date() == day.day:
                day.items.append(ScheduledItem(
                    arrive.strftime("%H:%M"), f"Land, transfer and check in at {stay_name}"))
            seen = set()
            for name, _, _ in SLOTS:
                if name not in open_slots[i]:
                    continue
                activity = placed.get((i, name))
                if activity and activity.id in seen:
                    continue                  # a full-day activity fills two slots
                if activity:
                    seen.add(activity.id)
                    label = "full day" if activity.full_day else name
                    day.items.append(ScheduledItem(label, activity.name, activity))
                elif name == "evening":
                    day.items.append(ScheduledItem(name, f"Dinner near {stay_area or 'the hotel'}"))
                else:
                    day.items.append(ScheduledItem(
                        name, f"Free time - wander {stay_area or 'the neighbourhood'}"))
            if depart.date() == day.day:
                leave = (depart - timedelta(hours=3)).strftime("%H:%M")
                day.items.append(ScheduledItem(
                    leave, f"Check out, head to the airport ({depart:%H:%M} flight)"))
            days.append(day)
        return days

    # ---------- talking to peers ----------
    def _schedule(self, request: TripRequest) -> dict:
        """Ask the flight agent when we land and leave (or assume the whole trip is free)."""
        if self.bus is not None and self.bus.knows("flights"):
            reply = self.ask("flights", "get_schedule")
            if "arrive" in reply:
                return reply
        return {"arrive": datetime.combine(request.start_date, time(0)),
                "depart": datetime.combine(request.end_date, time(23, 59))}

    def _where(self) -> dict:
        """Ask the stay agent where the group is staying."""
        if self.bus is not None and self.bus.knows("stay"):
            return self.ask("stay", "get_location")
        return {"area": None, "name": None}

    # ---------- message handlers ----------
    def on_get_hotspots(self, request: TripRequest) -> dict:
        """The stay agent asks: where will the group spend its time?"""
        self._load(request)
        top = sorted(self.catalog, key=self._score, reverse=True)[:6]
        return {"areas": [area for area, _ in Counter(a.area for a in top).most_common(2)]}

    def on_get_top_places(self, n: int = 8) -> dict:
        """The orchestrator asks: which places should this trip's guide feature?
        Real places (with coordinates) win over generic experiences like food tours."""
        places = [a for a in self.catalog if a.xy] or self.catalog
        return {"places": sorted(places, key=self._score, reverse=True)[:n]}

    def on_quote(self, request: TripRequest) -> dict:
        self._load(request)
        best = sorted(self.catalog, key=self._score, reverse=True)[: request.days * 2]
        return {"min": 0.0, "ideal": sum(a.price for a in best) * request.travelers}

    def _plan_with(self, cap: float) -> dict:
        schedule = self._schedule(self.request)          # agent-to-agent message
        where = self._where()                            # agent-to-agent message
        return self._build(cap, schedule, where.get("area"), where.get("name") or "your stay")

    def on_plan(self, request: TripRequest, cap: float) -> dict:
        self._load(request)
        return self._plan_with(cap)

    # Flights or the stay may have changed since we last planned, so we ask
    # our peers again every time. The orchestrator uses these two to negotiate.
    def on_tighten(self, cap: float) -> dict:
        return self._plan_with(cap)

    def on_upgrade(self, cap: float) -> dict:
        return self._plan_with(cap)
