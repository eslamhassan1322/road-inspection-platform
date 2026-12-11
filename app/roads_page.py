"""The roads and segments page: give a stretch of road a stable identity.

Why this exists: until now a road was whatever string an inspector typed into the
location box. "Ring Road", "ring road" and "Ring Rd" are the same carriageway, and
trends grouped by that string were one typo away from splitting a road in two. A road
record fixes the identity; a segment splits it into the parts an inspector actually
walks, such as "Northbound, bridge to the ring junction".

Nothing here is geocoded and no coordinate is invented: a segment's start and end are
optional and only stored when somebody typed them.
"""

from __future__ import annotations

import streamlit as st

from app import database, geo, severity


def render() -> None:
    """Create roads and segments, and list what exists."""
    roads = database.list_roads()

    # A success message set before st.rerun() is thrown away with the run, so the
    # message is parked in session state and drawn on the next run instead. Without
    # this the page silently saves and the user sees nothing.
    if st.session_state.get("roads_flash"):
        st.success(st.session_state.pop("roads_flash"))

    left, right = st.columns(2)
    with left:
        st.markdown("#### Add a road")
        name = st.text_input("Road name", placeholder="e.g. Ring Road", key="road-name")
        district = st.text_input("District (optional)", key="road-district", placeholder="e.g. Maadi")
        road_type = road_type_choice()
        notes = st.text_input("Notes (optional)", key="road-notes")
        if st.button("Save road", type="primary"):
            if not name.strip():
                st.error("Give the road a name.")
            else:
                road_id = database.create_road(name, district, road_type, notes)
                st.session_state["roads_flash"] = f"Saved. Road #{road_id} is now available on the inspection page."
                st.rerun()

    with right:
        st.markdown("#### Add a segment to a road")
        if not roads:
            st.info("Add a road first, then segments can be attached to it.")
        else:
            options = {road["id"]: f"{road['name']}" + (f" - {road['district']}" if road.get("district") else "") for road in roads}
            road_choice = st.selectbox("Road", list(options), format_func=lambda value: options[value], key="segment-road")
            label = st.text_input("Segment label", placeholder="e.g. Northbound, bridge to ring junction", key="segment-label")
            st.caption("Start and end are optional. Leave them empty if you do not have a coordinate; nothing is invented.")
            start_left, start_right = st.columns(2)
            start_lat = start_left.text_input("Start latitude", key="segment-start-lat", placeholder="e.g. 30.044400")
            start_lon = start_right.text_input("Start longitude", key="segment-start-lon", placeholder="e.g. 31.235700")
            end_left, end_right = st.columns(2)
            end_lat = end_left.text_input("End latitude", key="segment-end-lat")
            end_lon = end_right.text_input("End longitude", key="segment-end-lon")

            if st.button("Save segment", type="primary"):
                start = end = None
                error = None
                if start_lat.strip() and start_lon.strip():
                    try:
                        start = (float(start_lat), float(start_lon))
                    except ValueError:
                        error = "Start coordinates must be numbers."
                    if start and not geo.valid_coordinate(*start):
                        error = "Start coordinates are outside the valid range."
                elif start_lat.strip() or start_lon.strip():
                    error = "A start coordinate needs both latitude and longitude."
                if end_lat.strip() and end_lon.strip():
                    try:
                        end = (float(end_lat), float(end_lon))
                    except ValueError:
                        error = "End coordinates must be numbers."
                    if end and not geo.valid_coordinate(*end):
                        error = "End coordinates are outside the valid range."
                elif end_lat.strip() or end_lon.strip():
                    error = "An end coordinate needs both latitude and longitude."

                if error:
                    st.error(error)
                elif not label.strip():
                    st.error("Give the segment a label.")
                else:
                    try:
                        database.create_segment(road_choice, label, start, end)
                    except Exception as exc:  # noqa: BLE001 - the unique label is the usual cause
                        st.error(f"That segment could not be saved: {exc}")
                    else:
                        st.session_state["roads_flash"] = f"Segment '{label.strip()}' saved."
                        st.rerun()

    st.divider()
    st.markdown("#### Roads")
    if roads:
        st.dataframe(
            [
                {
                    "id": road["id"],
                    "road": road["name"],
                    "district": road.get("district") or "",
                    "type": road.get("road_type") or "",
                    "segments": road["segments"],
                    "inspections": road["inspections"],
                    "created": road["created_at"],
                }
                for road in roads
            ],
            width="stretch",
            hide_index=True,
        )
        segments = database.list_segments()
        st.markdown("#### Segments")
        if segments:
            st.dataframe(
                [
                    {
                        "road": segment["road_name"],
                        "segment": segment["label"],
                        "start": f"{segment['start_lat']}, {segment['start_lon']}" if segment.get("start_lat") is not None else "not given",
                        "end": f"{segment['end_lat']}, {segment['end_lon']}" if segment.get("end_lat") is not None else "not given",
                        "inspections": segment["inspections"],
                    }
                    for segment in segments
                ],
                width="stretch",
                hide_index=True,
            )
        else:
            st.info("No segments yet. A road can be used without them.")
    else:
        st.info("No roads yet. Inspections can still be saved with a typed location, but they will not share an identity.")


def road_type_choice() -> str:
    """Pick a road type using the same multipliers the priority rule uses."""
    labels = {code: f'{entry["label"]} (x{entry["multiplier"]:.2f})' for code, entry in severity.ROAD_TYPES.items()}
    return st.radio(
        "Road type",
        list(labels),
        format_func=lambda code: labels[code],
        horizontal=True,
        key="road-type-choice",
    )
