# Project report: multi-agent travel planner

## 1. Problem
Planning a trip means making flights, accommodation and activities fit together
under one budget. They depend on each other: you cannot schedule an activity
before you land, and the best hotel depends on where the activities are.

## 2. Approach
Specialist agents own one domain each. An orchestrator owns the budget.
Agents communicate only through a message bus.

```mermaid
flowchart LR
  U[User: budget, destination, dates] --> O[Orchestrator]
  O -- quote / plan / tighten / upgrade --> F[FlightAgent]
  O -- quote / plan / tighten / upgrade --> S[StayAgent]
  O -- quote / plan / tighten / upgrade --> A[ActivityAgent]
  S -- get_hotspots --> A
  A -- get_schedule --> F
  A -- get_location --> S
  O -. optional .-> C[(Claude)]
  A -. optional .-> C
  P[(Provider: sample or live data)] --> F
  P --> S
  P --> A
```

## 3. How the agents decide
| Agent | Decision method |
|---|---|
| Flights | Scores every outbound/return pair: price plus a comfort penalty (stops, duration, odd hours), best pair under its cap |
| Stay | Scores hotels on rating, distance and closeness to the best activities, under its cap |
| Activities | Greedy slot scheduler around landing/departure times and hotel location |
| Orchestrator | Reserves food/transport money, splits the rest by each agent's cheapest-vs-ideal gap, then negotiates: tighten if over budget, upgrade (stay, activities, flights) if money is left |

Claude (optional) ranks activities by the traveller's interests and writes the summary.
Every failure path falls back to the rules.

## 4. Why this design
- **Separation of concerns**: each agent can be replaced or improved independently.
- **Message bus**: every decision is traceable (`-v`, or the app's transcript panel).
- **Rules where exactness matters** (budget, times), **LLM where language matters** (interests, summary).
- **Offline by default**: deterministic sample data makes tests reliable and free.
- **Provider interface**: only three search methods separate the agents from the data source.

## 5. Testing
Unit tests per stage, a forced-overspend test for negotiation, fake clients for Claude and
the flight API, a REST API test client and a Streamlit app test. All run without keys or network.

## 6. Limitations (be upfront)
- Stays and activities are sample data. Flights can be live through Duffel but that path
  has only been tested against a fake server.
- Agents decide by rules; Claude is an assist in two places, not the decision maker.
- The negotiate-down loop does not trigger on the sample data, only in the forced test.
- No booking, payments or visa checks.
- Amadeus Self-Service, a common free source of flight data, shut down in July 2026.

## 7. Future work
LLM reasoning inside each agent, real hotel and activity sources, multi-city trips, user
accounts and saved trips, price tracking.
