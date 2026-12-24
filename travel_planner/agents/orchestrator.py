"""Stage 6: the orchestrator runs the whole show.

1. Reserve money for food and local transport.
2. Ask every specialist for a quote (cheapest possible vs ideal).
3. Split the remaining budget between them, using those quotes.
4. Have each specialist plan within its slice (they consult each other).
5. Negotiate. Over budget? Ask whoever has the most slack to tighten.
   Money left over? Offer upgrades: stay first, then activities, then flights.
6. Assemble the final TripPlan.
"""
from ..bus import MessageBus
from ..llm import LLM
from ..models import Access, TripPlan, TripRequest, money
from ..providers import MockProvider
from .activities import ActivityAgent
from .base import Agent
from .flights import FlightAgent
from .stay import StayAgent
from .transport import TransportAgent

SPECIALISTS = ("flights", "stay", "activities")

# How keen we are to spend surplus on each area (relative to its ideal-vs-cheapest gap).
APPETITE = {"flights": 0.8, "stay": 1.2, "activities": 1.0}

UPGRADE_ORDER = ("stay", "activities", "flights")
MAX_ROUNDS = 6


class Orchestrator(Agent):
    name = "orchestrator"

    def __init__(self, provider=None, llm=None, verbose=False, printer=print, transport=None,
                 show_places=False):
        super().__init__(MessageBus(verbose=verbose, printer=printer))
        provider = provider or MockProvider()
        self.llm = llm or LLM()                  # offline unless given a working LLM
        FlightAgent(provider, self.bus)
        StayAgent(provider, self.bus)
        ActivityAgent(provider, self.bus, self.llm)
        if transport is not None:                # optional: only joins the team if given
            TransportAgent(transport, self.bus)
        self._say = printer if verbose else (lambda *_: None)
        self.show_places = show_places

    # ------------------------------------------------------------ the main loop
    def plan(self, req: TripRequest) -> TripPlan:
        notes = []
        misc = req.daily_misc_per_person * req.travelers * req.days
        spendable = req.budget - misc
        self._say(f"\n>> Budget {money(req.budget)}: keeping {money(misc)} for food and local "
                  f"transport, {money(spendable)} to split between the team")

        # 1. quotes ------------------------------------------------------------
        quotes = {a: self.ask(a, "quote", request=req) for a in SPECIALISTS}
        caps = self._allocate(spendable, quotes, notes)
        self._say(">> Allocation: " + ", ".join(f"{a} {money(c)}" for a, c in caps.items()))

        # 2. plan --------------------------------------------------------------
        results = {a: self.ask(a, "plan", request=req, cap=caps[a]) for a in SPECIALISTS}

        def total() -> float:
            return sum(r["cost"] for r in results.values()) + misc

        def resync_activities() -> None:
            # Flights or the stay changed, so activities must re-plan around the new
            # arrival times and hotel. It may spend what it has plus whatever is left.
            cap = results["activities"]["cost"] + (req.budget - total())
            results["activities"] = self.ask("activities", "tighten", cap=max(0.0, cap))

        # 3. negotiate down while over budget ------------------------------------
        rounds = 0
        while total() > req.budget and rounds < MAX_ROUNDS:
            rounds += 1
            over = total() - req.budget
            by_slack = sorted(SPECIALISTS,
                              key=lambda a: results[a]["cost"] - quotes[a]["min"], reverse=True)
            agent = by_slack[0]
            if results[agent]["cost"] - quotes[agent]["min"] <= 1:
                break                      # nobody has any slack left
            new_cap = max(quotes[agent]["min"], results[agent]["cost"] - over)
            self._say(f">> Round {rounds}: {money(over)} over budget, asking {agent} "
                      f"to tighten to {money(new_cap)}")
            results[agent] = self.ask(agent, "tighten", cap=new_cap)
            if agent != "activities":
                resync_activities()

        # 4. spend leftovers on upgrades ----------------------------------------
        for agent in UPGRADE_ORDER:
            leftover = req.budget - total()
            if leftover < 0.03 * req.budget:
                break
            before = results[agent]["cost"]
            results[agent] = self.ask(agent, "upgrade", cap=before + leftover)
            gained = results[agent]["cost"] - before
            if gained > 0:
                self._say(f">> {money(leftover)} to spare, {agent} upgraded (+{money(gained)})")
            if agent != "activities":
                resync_activities()

        # 5. assemble ------------------------------------------------------------
        costs = {
            "Flights": results["flights"]["cost"],
            "Stay": results["stay"]["cost"],
            "Activities": results["activities"]["cost"],
            "Food & local transport": misc,
        }
        plan = TripPlan(
            request=req,
            outbound=results["flights"]["outbound"],
            inbound=results["flights"]["inbound"],
            stay=results["stay"]["stay"],
            days=results["activities"]["days"],
            costs=costs,
            notes=notes + [r["note"] for r in results.values()],
        )
        if plan.within_budget:
            plan.notes.append(f"{money(req.budget - plan.total)} of the budget left as a buffer")
        else:
            plan.notes.insert(0, f"WARNING: even the cheapest options cost {money(plan.total)}, "
                                 f"{money(plan.total - req.budget)} over budget. Consider other "
                                 f"dates, fewer nights or a higher budget.")
        if self.bus.knows("transport"):
            # Everything is decided, so ask the transport agent to connect the dots.
            reply = self.ask("transport", "legs", request=req, stay=plan.stay.name, days=plan.days)
            plan.legs = reply["legs"]
            if reply["note"]:
                plan.notes.append(reply["note"])
        if self.show_places or self.bus.knows("transport"):
            top = self.ask("activities", "get_top_places", n=8)["places"]
            if self.bus.knows("transport"):
                access = self.ask("transport", "reach", request=req, stay=plan.stay.name,
                                  places=top)["access"]
            else:
                access = [Access(p, []) for p in top]
            planned = {i.activity.id for d in plan.days for i in d.items if i.activity}
            for a in access:
                a.in_itinerary = a.place.id in planned
            plan.places = access
        plan.summary = self._summarise(plan)
        plan.transcript = self.bus.transcript()
        return plan

    # ------------------------------------------------------------ helpers
    @staticmethod
    def _allocate(spendable: float, quotes: dict, notes: list) -> dict:
        """Split the money. Everyone gets at least their minimum; the surplus is shared
        in proportion to how much each agent could use (ideal - min), weighted by APPETITE."""
        floor = sum(q["min"] for q in quotes.values())
        if spendable <= floor:
            notes.append("Budget is very tight: every agent was told to find its cheapest option.")
            return {a: q["min"] for a, q in quotes.items()}

        surplus = spendable - floor
        want = {a: max(0.0, q["ideal"] - q["min"]) * APPETITE[a] for a, q in quotes.items()}
        total_want = sum(want.values()) or 1
        caps = {}
        for a, q in quotes.items():
            share = q["min"] + surplus * want[a] / total_want
            caps[a] = min(q["ideal"] * 1.05, share) if want[a] else q["min"]
        return caps

    def _summarise(self, plan: TripPlan) -> str:
        r = plan.request
        count = len({i.activity.id for d in plan.days for i in d.items if i.activity})
        if self.llm.available:
            highlights = [i.title for d in plan.days for i in d.items if i.activity]
            text = self.llm.complete(
                "You are the lead travel planner. Write a warm, concise 3-4 sentence trip "
                "summary. No lists.",
                f"{r.travelers} traveller(s), {r.origin} to {r.destination}, "
                f"{r.start_date} to {r.end_date}. Budget {money(r.budget)}, planned total "
                f"{money(plan.total)}. Stay: {plan.stay.name}. Flights: "
                f"{plan.outbound.airline} out, {plan.inbound.airline} back. "
                f"Highlights: {', '.join(highlights)}.",
                max_tokens=300)
            if text:
                return text                      # otherwise fall through to the template
        verdict = "comfortably within budget" if plan.within_budget else "over budget, see notes"
        return (f"{r.nights} nights in {r.destination.title()} for {r.travelers}, staying at "
                f"{plan.stay.name} in {plan.stay.area}, with {count} planned activities. "
                f"Total {money(plan.total)} against a budget of {money(r.budget)}: {verdict}.")


def plan_trip(req: TripRequest, provider=None, llm=None, verbose: bool = False,
              printer=print, transport=None, show_places=False) -> TripPlan:
    """One-call helper: build the team, plan the trip, return the plan."""
    return Orchestrator(provider, llm=llm, verbose=verbose, printer=printer,
                        transport=transport, show_places=show_places).plan(req)
