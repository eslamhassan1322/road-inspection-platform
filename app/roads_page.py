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
            tolerance = st.number_input(
                "Road width tolerance (metres)",
                min_value=0.0,
                max_value=500.0,
                value=None,
                step=1.0,
                key="segment-tolerance",
                help=(
                    "How far a fix may sit from this segment's line and still count as on this road. It is a width "
                    "you are stating, not a measurement of the fix: a record is placed on the segment only when it "
                    "is within its own accuracy plus this number. Leave it empty and no record can be placed here."
                ),
            )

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
                        segment_id = database.create_segment(road_choice, label, start, end)
                        if start and end:
                            database.add_segment_points(segment_id, [start, end])
                        if tolerance is not None:
                            database.set_segment_tolerance(segment_id, float(tolerance))
                    except Exception as exc:  # noqa: BLE001 - the unique label is the usual cause
                        st.error(f"That segment could not be saved: {exc}")
                    else:
                        st.session_state["roads_flash"] = f"Segment '{label.strip()}' saved."
                        st.rerun()

    st.divider()
    st.markdown("#### Geometry and tolerance")
    st.caption(
        "A segment is an ordered list of points. Two points is a straight line between the ends; more points is a "
        "real path, and every record is measured along it leg by leg. Nothing here is inferred: a point exists "
        "because a coordinate was given, and a segment with no stated tolerance places no records at all."
    )
    segments = database.list_segments() if hasattr(database, "list_segments") else []
    if not segments:
        st.info("No segment yet. Add a road and a segment above.")
    else:
        labels = {
            row["id"]: f'{row["road_name"]} - {row["label"]}'
            for row in segments
        }
        chosen = st.selectbox("Segment", list(labels), format_func=lambda key: labels[key], key="geometry-segment")
        row = next(item for item in segments if item["id"] == chosen)
        points = database.segment_points(chosen)
        length = geo.path_length_m(points)
        tolerance_now = database.segment_tolerance(chosen)

        if len(points) >= 2:
            st.markdown(
                f'**{len(points)} points, {length:.0f} m** - '
                + ("a straight line between two points" if len(points) == 2 else "a path with "
                   f"{len(points) - 1} legs")
                + "."
            )
        else:
            st.markdown("**No geometry yet** - paste the coordinates below, and nothing is placed until you do.")
        st.caption(
            "Tolerance: "
            + (f"{tolerance_now:g} m stated for this segment" if tolerance_now is not None
               else "none stated, so no record can be placed on this segment")
        )

        with st.form("segment-geometry"):
            pasted = st.text_area(
                "Coordinates, one `latitude, longitude` per line",
                value="\n".join(f'{point["latitude"]:.6f}, {point["longitude"]:.6f}' for point in points),
                height=140,
                key="segment-points-text",
            )
            new_tolerance = st.number_input(
                "Road width tolerance (metres)", min_value=0.0, max_value=500.0,
                value=float(tolerance_now) if tolerance_now is not None else None,
                step=1.0, key="segment-tolerance-edit",
                help="How far a fix may sit from the line and still count as on this road.",
            )
            if st.form_submit_button("Save geometry and tolerance", type="primary"):
                parsed, problems = [], []
                for number, line in enumerate(pasted.splitlines(), start=1):
                    if not line.strip():
                        continue
                    parts = [part for part in line.replace("\t", " ").split(",") if part.strip()]
                    if len(parts) != 2:
                        problems.append(f"line {number}: expected latitude, longitude")
                        continue
                    try:
                        latitude, longitude = float(parts[0]), float(parts[1])
                    except ValueError:
                        problems.append(f"line {number}: not a number")
                        continue
                    if not geo.valid_coordinate(latitude, longitude):
                        problems.append(f"line {number}: outside the valid range")
                        continue
                    parsed.append((latitude, longitude))
                if problems:
                    for problem in problems[:5]:
                        st.error(problem)
                elif len(parsed) < 2:
                    st.error("A segment's path needs at least two points.")
                else:
                    database.add_segment_points(chosen, parsed)
                    database.set_segment_tolerance(chosen, None if new_tolerance is None else float(new_tolerance))
                    st.session_state["roads_flash"] = f"Saved {len(parsed)} point(s) for this segment."
                    st.rerun()

    st.divider()
    st.markdown("#### One pass along a segment")
    st.caption(
        "The records on a segment, ordered by where they sit along it. **The order is a projection onto the "
        "segment's points, not the order they were driven in**: it measures distance along the line between the "
        "coordinates you gave, and a record that could not be placed is listed apart with its reason rather than "
        "sorted into a position it does not have."
    )
    if not segments:
        st.info("No segment yet.")
    else:
        pass_labels = {row["id"]: f'{row["road_name"]} - {row["label"]}' for row in segments}
        pass_choice = st.selectbox("Segment", list(pass_labels), format_func=lambda key: pass_labels[key],
                                   key="pass-segment")
        summary = database.segment_pass(pass_choice)
        geometry_sentence = (
            f"{summary['points']} points, {summary['length_m']:.0f} m - a path"
            if summary["points"] > 2 else
            f"{summary['points']} points, {summary['length_m']:.0f} m - a straight line between two points"
            if summary["points"] == 2 else "no geometry yet"
        )
        tolerance_sentence = (
            f"tolerance {summary['tolerance_m']:g} m" if summary["tolerance_m"] is not None
            else "no stated tolerance, so nothing can be placed on it"
        )
        st.markdown(f"**{geometry_sentence}**; {tolerance_sentence}.")
        if summary["placed"]:
            st.dataframe(
                [
                    {
                        "at (m)": row["along_m"],
                        "off the line (m)": row["offset_m"],
                        "position": (
                            f"backfilled {(row.get('backfilled_at') or '')[:10]}"
                            if row.get("backfilled_at") else "recorded at save"
                        ),
                        "record": row["report_reference"],
                        "severity": row["severity_level"],
                        "seen at": row["created_at"],
                    }
                    for row in summary["placed"]
                ],
                hide_index=True,
                width="stretch",
            )
        else:
            st.info("No record is placed on this segment yet.")
        if summary["computed_now"]:
            worked_out = summary["computed_now"]
            if worked_out == 1:
                st.caption(
                    "1 of those positions was worked out from the stored coordinate as this page loaded: that "
                    "record was saved before along-road placement existed and carries no stored position of its own."
                )
            else:
                st.caption(
                    f"{worked_out} of those positions were worked out from the stored coordinate as this page "
                    "loaded: those records were saved before along-road placement existed and carry no stored "
                    "position of their own."
                )
        if summary["unplaced"]:
            st.markdown(f"##### Not placed ({len(summary['unplaced'])})")
            st.dataframe(
                [
                    {
                        "record": row["report_reference"],
                        "severity": row["severity_level"],
                        "seen at": row["created_at"],
                        "why it has no position": row["reason"],
                    }
                    for row in summary["unplaced"]
                ],
                hide_index=True,
                width="stretch",
            )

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
