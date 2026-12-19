"""Stage 9: the web app.   Run:  streamlit run app.py"""
import os
from datetime import date, timedelta

import streamlit as st

from travel_planner.models import money
from travel_planner.service import build_plan

st.set_page_config(page_title="Multi-agent travel planner", page_icon="✈️", layout="wide")
st.title("✈️ Multi-agent travel planner")
st.caption("Flights, stay and activities agents negotiate under one budget. "
           "Prices are sample data unless live flights are switched on.")

with st.sidebar:
    with st.form("trip"):
        origin = st.text_input("From", "Delhi")
        destination = st.text_input("To", "Goa")
        start = st.date_input("Start", date.today() + timedelta(days=30))
        end = st.date_input("End", date.today() + timedelta(days=35))
        budget = st.number_input("Budget (INR)", min_value=1000, value=120000, step=5000)
        travelers = st.number_input("Travellers", min_value=1, max_value=10, value=2)
        interests = st.text_input("Interests (comma separated)", "beach, food")
        has_key = bool(os.environ.get("ANTHROPIC_API_KEY"))
        use_claude = st.checkbox("Use Claude for ranking and summary", value=has_key,
                                 disabled=not has_key,
                                 help="Needs ANTHROPIC_API_KEY in the environment")
        live = st.checkbox("Live flight prices", value=False,
                           help="Needs DUFFEL_API_KEY; falls back to samples")
        go = st.form_submit_button("Plan my trip")

if not go:
    st.info("Fill in the form on the left and press **Plan my trip**.")
    st.stop()

try:
    plan = build_plan(origin, destination, start, end, float(budget), int(travelers),
                      [i.strip() for i in interests.split(",") if i.strip()],
                      use_claude=use_claude, live_flights=live)
except ValueError as e:
    st.error(str(e))
    st.stop()

if plan.within_budget:
    st.success(plan.summary)
else:
    st.warning(plan.summary)

c1, c2, c3 = st.columns(3)
c1.metric("Total", money(plan.total))
c2.metric("Budget", money(plan.request.budget))
c3.metric("Left over", money(plan.request.budget - plan.total))

left, right = st.columns([3, 2])
with left:
    st.subheader("Itinerary")
    for d in plan.days:
        with st.expander(d.day.strftime("%A %d %b"), expanded=d is plan.days[0]):
            for item in d.items:
                st.write(f"**{item.slot}**  {item.title}")
with right:
    st.subheader("Flights")
    st.write(f"Out: {plan.outbound.airline}, {plan.outbound.depart:%a %d %b %H:%M} "
             f"({plan.outbound.stops} stops)")
    st.write(f"Back: {plan.inbound.airline}, {plan.inbound.depart:%a %d %b %H:%M} "
             f"({plan.inbound.stops} stops)")
    st.subheader("Stay")
    st.write(f"{plan.stay.name} ({plan.stay.kind}, {plan.stay.rating} stars)")
    st.subheader("Where the money goes")
    st.bar_chart(plan.costs)

with st.expander("Notes"):
    for n in plan.notes:
        st.write("- " + n)
with st.expander("How the agents talked (message bus)"):
    st.code("\n".join(str(m) for m in plan.transcript) or "no messages")
