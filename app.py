"""Stage 9: the web app.   Run:  streamlit run app.py"""
import os
from datetime import date, timedelta

import streamlit as st
import streamlit.components.v1 as components

from travel_planner.models import money
from travel_planner.service import build_plan
from travel_planner.transport import (LABELS, day_stops, directions_url, embed_url,
                                      leaflet_html)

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
        real_places = st.checkbox("Real famous places (OpenStreetMap)", value=False,
                                  help="Finds the well-known places of any city, free, no key. "
                                       "Slower: public servers")
        show_transport = st.checkbox("Transport times and distances", value=True,
                                     help="How to get between the airport, hotel and activities")
        use_osm = st.checkbox("Use free OpenStreetMap data", value=False,
                              help="Real walk/bike/car times, no key. Slower: public servers, "
                                   "one lookup per second")
        use_maps = st.checkbox("Use Google Maps data", value=False,
                               help="Needs GOOGLE_MAPS_API_KEY; falls back to estimates")
        go = st.form_submit_button("Plan my trip")

if not go:
    st.info("Fill in the form on the left and press **Plan my trip**.")
    st.stop()

try:
    plan = build_plan(origin, destination, start, end, float(budget), int(travelers),
                      [i.strip() for i in interests.split(",") if i.strip()],
                      use_claude=use_claude, live_flights=live,
                      transport=show_transport, google_maps=use_maps,
                      osm_maps=use_osm, real_places=real_places)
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

if plan.places:
    st.subheader("Famous places and how to get there")
    if any(a.options for a in plan.places):
        st.caption("Times are from your hotel, which is sample data, so we assume it is central.")
    pinned = [(a.place.name, a.place.xy) for a in plan.places if a.place.xy]
    if pinned:
        components.html(leaflet_html(pinned, line=False), height=430)
    for n, a in enumerate(plan.places, 1):
        p = a.place
        fee = "free" if p.price == 0 else f"about {money(p.price)} per person"
        badge = "  ✅ in your itinerary" if a.in_itinerary else ""
        with st.expander(f"{n}. {p.name}  ·  {p.category}  ·  {fee}{badge}"):
            if a.options:
                st.dataframe(
                    [{"Mode": LABELS[o.mode],
                      "Time": f"{o.minutes:.0f} min" if o.available else "not available",
                      "Distance": f"{o.km:.1f} km" if o.available else "",
                      "Data": o.source} for o in a.options],
                    hide_index=True, use_container_width=True)
            c1, c2 = st.columns(2)
            if p.url:
                c1.link_button("Read about it", p.url)
            if a.maps_url:
                c2.link_button("Directions from where I am", a.maps_url)

if plan.legs:
    st.subheader("Getting around")
    st.caption("Times are door to door estimates; check them in Google Maps before you go.")
    embed_key = os.environ.get("MAPS_EMBED_API_KEY")
    city = plan.request.destination.title()
    for d in plan.days:
        legs = [leg for leg in plan.legs if leg.day == d.day]
        if not legs:
            continue
        with st.expander(f"{d.day:%A %d %b}: {len(legs)} trips"):
            for leg in legs:
                st.markdown(f"**{leg.origin} to {leg.destination}**")
                st.dataframe(
                    [{"Mode": LABELS[o.mode],
                      "Time": f"{o.minutes:.0f} min" if o.available else "not available",
                      "Distance": f"{o.km:.1f} km" if o.available else "",
                      "Data": o.source}
                     for o in leg.options],
                    hide_index=True, use_container_width=True)
                st.link_button("Open in Google Maps", leg.maps_url)

    st.subheader("Map")
    labels = {f"{leg.day:%a %d %b}: {leg.origin} to {leg.destination}": leg for leg in plan.legs}
    choice = st.selectbox("Trip", list(labels))
    leg = labels[choice]
    usable = [o.mode for o in leg.available()] or ["car"]
    mode = st.radio("How", usable, format_func=lambda m: LABELS[m], horizontal=True)
    if embed_key:
        components.iframe(embed_url(embed_key, leg.origin, leg.destination, mode, city),
                          height=420)
    else:
        stops = day_stops([x for x in plan.legs if x.day == leg.day])
        components.html(leaflet_html(stops), height=430)
        st.caption("Free OpenStreetMap map of the whole day. Pins are approximate unless the "
                   "OpenStreetMap option found the real place.")
        st.link_button("Open this route in Google Maps",
                       directions_url(leg.origin, leg.destination, mode, city))

with st.expander("Notes"):
    for n in plan.notes:
        st.write("- " + n)
with st.expander("How the agents talked (message bus)"):
    st.code("\n".join(str(m) for m in plan.transcript) or "no messages")
