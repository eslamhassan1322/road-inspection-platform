"""The map page: where the inspections are, and where the damage clusters.

Why it exists: a list of inspections tells a maintenance team what was found. A map
tells them where to send the crew, and which streets are getting worse. This page
draws every inspection that has a coordinate, colours it by severity, and adds a
density view so a cluster of potholes in one square kilometre is visible as a
cluster rather than as twenty rows.

Three rules the page keeps:

* **Nothing is placed without a coordinate.** Records without one are counted and
  reported, never given a made-up position to make the map look fuller.
* **The density view is a grid, not a heat kernel.** Each cell counts the defects
  recorded inside it. Calling it a kernel would overstate what the code does.
* **The district table says where the district came from.** It is typed by the
  inspector; there is no boundary file in this project, and guessing boundaries
  would put roads in the wrong district.
"""

from __future__ import annotations

import json

import streamlit as st

from app import database, geo
from app.inference import class_description

SEVERITY_COLOURS = {"High": "#c0392b", "Medium": "#e67e22", "Low": "#2e8b57"}
CLASS_CODES = ("D00", "D10", "D20", "D40")
# Named periods rather than two date boxes, because an empty date box in Streamlit is
# a date, not "no bound".
PERIODS = {
    "All time": None,
    "Last 7 days": 7,
    "Last 30 days": 30,
    "Last 90 days": 90,
    "Last 365 days": 365,
}


def _base_layout(figure, centre: dict | None) -> None:
    """Shared map styling: OpenStreetMap tiles, no token, no clutter."""
    figure.update_layout(
        map_style="open-street-map",
        map_center=centre or {"lat": 30.0444, "lon": 31.2357},
        map_zoom=11 if centre else 10,
        margin=dict(l=0, r=0, t=0, b=0),
        height=460,
        showlegend=True,
        legend=dict(orientation="h", yanchor="bottom", y=1.0, x=0),
    )


def _point_figure(points: list[dict]):
    """One marker per inspection, coloured by severity, hollow when the fix is unjudged.

    A record whose coordinate carries an accuracy is drawn as a filled circle; one
    that does not is drawn as a hollow circle of the same colour. The two are not
    equally trustworthy and the map must not imply that they are.
    """
    import plotly.graph_objects as go

    figure = go.Figure()
    for level, colour in SEVERITY_COLOURS.items():
        for judged in (True, False):
            subset = [
                point
                for point in points
                if (point.get("severity_level") or "") == level
                and (point.get("gps_accuracy_m") is not None) == judged
            ]
            if not subset:
                continue
            suffix = "accuracy recorded" if judged else "accuracy not recorded"
            figure.add_trace(
                go.Scattermap(
                    lon=[float(point["longitude"]) for point in subset],
                    lat=[float(point["latitude"]) for point in subset],
                    mode="markers",
                    name=f"{level} severity, {suffix}",
                    marker=dict(
                        size=[max(9, min(30, 8 + int(point.get("detection_count") or 0) ** 0.5)) for point in subset],
                        color=colour,
                        opacity=0.9 if judged else 0.55,
                        symbol="circle" if judged else "circle-open",
                    ),
                    customdata=[
                        [
                            point.get("report_reference") or "",
                            point.get("created_at") or "",
                            point.get("detection_count") or 0,
                            round(float(point.get("severity_score") or 0), 1),
                            point.get("location") or "no location text",
                            geo.describe_source(point.get("gps_source")),
                            geo.accuracy_label(point.get("gps_accuracy_m")),
                            point.get("gps_fixed_at") or "not recorded",
                        ]
                        for point in subset
                    ],
                    hovertemplate=(
                        "<b>%{customdata[0]}</b><br>%{customdata[1]}<br>"
                        "defects: %{customdata[2]}<br>severity: %{customdata[3]}/100<br>"
                        "%{customdata[4]}<br>coordinate %{customdata[5]}<br>"
                        "accuracy: %{customdata[6]}<br>fixed at: %{customdata[7]}<extra></extra>"
                    ),
                )
            )
    centre = None
    if points:
        centre = {
            "lat": sum(float(point["latitude"]) for point in points) / len(points),
            "lon": sum(float(point["longitude"]) for point in points) / len(points),
        }
    _base_layout(figure, centre)
    return figure


def _density_figure(cells: list[dict]):
    """Defect density as a grid of cells, coloured and sized by defect count."""
    import plotly.graph_objects as go

    figure = go.Figure()
    if cells:
        figure.add_trace(
            go.Scattermap(
                lon=[cell["longitude"] for cell in cells],
                lat=[cell["latitude"] for cell in cells],
                mode="markers",
                name="defects in cell",
                marker=dict(
                    size=[max(16, min(46, 12 + int(cell["defects"]) ** 0.5 * 2)) for cell in cells],
                    color=[cell["defects"] for cell in cells],
                    colorscale="YlOrRd",
                    opacity=0.7,
                    showscale=True,
                    colorbar=dict(title="defects"),
                ),
                customdata=[[cell["inspections"], cell["defects"]] for cell in cells],
                hovertemplate="inspections: %{customdata[0]}<br>defects: %{customdata[1]}<extra></extra>",
            )
        )
    centre = None
    if cells:
        centre = {"lat": cells[0]["latitude"], "lon": cells[0]["longitude"]}
    _base_layout(figure, centre)
    return figure


def render() -> None:
    """Draw the map, the density grid, the district table and the GeoJSON export."""
    summary = database.geo_summary()

    if summary["total"] == 0:
        st.info("No inspections recorded yet, so there is nothing to place on a map.")
        return

    metrics = st.columns(4)
    metrics[0].metric("Inspections", summary["total"])
    metrics[1].metric("With a coordinate", summary["positioned"])
    metrics[2].metric("Without a coordinate", summary["missing"])
    metrics[3].metric(
        "Fixes with an accuracy",
        summary["with_accuracy"],
        help=(
            f"{summary['without_accuracy']} positioned record(s) carry no accuracy at all, and "
            f"{summary['with_fix_time']} carry a fix time."
        ),
    )

    if summary["positioned"] == 0:
        st.warning(
            "None of the stored inspections has a coordinate, so there is nothing to draw. Coordinates are only "
            "stored when the photo carries GPS in its EXIF block or when someone types them on the inspection page. "
            "Nothing is placed on this map by guesswork."
        )
        st.markdown(
            "**How to get points on the map**\n\n"
            "1. Take the photo with a phone whose camera records location, then upload it: the GPS is read from the "
            "photo automatically.\n"
            "2. Or type the latitude and longitude on the New inspection page.\n\n"
            "The district table below still counts what was recorded."
        )
    else:
        if summary["missing"]:
            st.caption(
                f"{summary['missing']} of {summary['total']} inspections have no coordinate and are not drawn. "
                "They are counted, not placed."
            )
        st.markdown("##### Filter the map")
        filter_columns = st.columns(4)
        with filter_columns[0]:
            severity_filter = st.selectbox("Severity", ["All"] + list(SEVERITY_COLOURS), key="map-severity")
        with filter_columns[1]:
            class_filter = st.selectbox(
                "Damage category",
                ["All"] + [f"{code} - {class_description(code)}" for code in CLASS_CODES],
                key="map-class",
            )
        with filter_columns[2]:
            districts = ["All"] + [
                row["district"] for row in database.district_counts() if row["district"] != "not given"
            ]
            district_filter = st.selectbox("District", districts, key="map-district")
        with filter_columns[3]:
            period = st.selectbox("Period", list(PERIODS), key="map-period")

        days = PERIODS[period]
        since = None
        if days is not None:
            from datetime import datetime, timedelta, timezone

            since = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")
        chosen_class = None if class_filter == "All" else class_filter.split(" ")[0]

        points = database.geo_points(
            severity=None if severity_filter == "All" else severity_filter,
            class_code=chosen_class,
            district=None if district_filter == "All" else district_filter,
            since=since,
        )
        positioned_total = summary["positioned"]
        if len(points) != positioned_total:
            st.caption(
                f"Showing {len(points)} of {positioned_total} positioned inspection(s). "
                "The counts above are for the whole database, not for this filter."
            )
        if not points:
            st.info("No positioned inspection matches these filters.")
        st.markdown("##### Inspections on the map")
        st.caption(
            "A filled marker is a record whose coordinate carries an accuracy; a hollow one is a record whose "
            "accuracy was never recorded. They are not equally trustworthy, so they are not drawn the same way."
        )
        st.plotly_chart(_point_figure(points), width="stretch", config={"displayModeBar": False})

        st.markdown("##### Defect density grid")
        st.caption(
            f"Each cell is {geo.HEATMAP_CELL_DEGREES} degrees (about 1 km) and counts the defects recorded inside it. "
            "This is a grid of counts, not an interpolated heat kernel."
        )
        cells = geo.heatmap_cells(points)
        st.plotly_chart(_density_figure(cells), width="stretch", config={"displayModeBar": False})
        if cells:
            st.dataframe(
                [
                    {
                        "cell centre lat": round(cell["latitude"], 3),
                        "cell centre lon": round(cell["longitude"], 3),
                        "inspections": cell["inspections"],
                        "defects": cell["defects"],
                    }
                    for cell in cells[:15]
                ],
                width="stretch",
                hide_index=True,
            )

    if summary["positioned"]:
        st.markdown("##### How good each fix is")
        st.caption(
            "One row per positioned inspection: where the coordinate came from, its recorded accuracy and the time "
            "the fix was taken. A blank accuracy means nobody recorded one, which is not the same as a good one."
        )
        st.dataframe(
            [
                {
                    "Reference": point.get("report_reference"),
                    "Severity": point.get("severity_level"),
                    "Coordinate": f"{float(point['latitude']):.6f}, {float(point['longitude']):.6f}",
                    "Source": geo.describe_source(point.get("gps_source")),
                    "Accuracy": geo.accuracy_label(point.get("gps_accuracy_m")),
                    "Fixed at (UTC)": point.get("gps_fixed_at") or "not recorded",
                }
                for point in points[:200]
            ],
            width="stretch",
            hide_index=True,
        )
        if len(points) > 200:
            st.caption(f"The table shows the 200 newest of {len(points)}; the map and the export carry all of them.")

        st.markdown("##### Where the coordinates came from")
        st.caption(
            "A coordinate is only as good as its source. A live device fix and a number typed from memory both become "
            "points on this map, so the map says which is which."
        )
        st.dataframe(
            [
                {"source": geo.describe_source(row["gps_source"]), "inspections": row["inspections"]}
                for row in database.gps_source_counts()
            ],
            width="stretch",
            hide_index=True,
        )

    st.markdown("##### Inspections by district")
    st.caption(
        "The district is typed by the inspector on the inspection page. This project has no district boundary file, "
        "so nothing is assigned to a district automatically."
    )
    st.dataframe(database.district_counts(), width="stretch", hide_index=True)

    if summary["positioned"]:
        st.markdown("##### Export")
        payload = json.dumps(geo.to_geojson(points), indent=2)
        st.download_button(
            "Download these inspections as GeoJSON",
            data=payload.encode("utf-8"),
            file_name="road-inspections.geojson",
            mime="application/geo+json",
            help="Points in WGS84 (longitude, latitude), with severity, defect count and report reference as properties.",
        )
        st.caption("Opens in QGIS, ArcGIS, geojson.io or Google Earth. Records without a coordinate are not features.")
