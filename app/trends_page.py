"""The road trends page: how one road changed between inspections.

Why it exists: every other page shows the present. A maintenance decision needs the
direction: is this road getting worse, is the same crack still there, and has anything
stopped being detected since the last visit.

The page is careful about one word. A defect absent from the latest inspection is
reported as **"not detected in the latest inspection"**, never as repaired. The model
failing to find a crack is not evidence that anyone fixed it, and only a person can
confirm a repair (that is the human review workflow, not this page).

The trend chart shows the severity score of each inspection as recorded, and the Road
Condition Index computed on the inspections up to that point. The second is cumulative
by construction, and the page says so, because a cumulative index is not the same as
"the condition that day".
"""

from __future__ import annotations

import streamlit as st

from app import database, rci, versions


def render() -> None:
    """Pick a road and show its history, its trend and what changed."""
    segments = [segment for segment in database.list_segments() if segment["inspections"]]
    roads = database.road_profiles()
    if not roads and not segments:
        st.info("No inspections recorded yet, so no road has a history.")
        return

    mode = "Road (typed location)"
    if segments:
        mode = st.radio(
            "Group by",
            ["Road (typed location)", "Road segment"],
            horizontal=True,
            key="trends-mode",
            help="A segment is the stable identity: it survives a differently typed location on a later visit.",
        )

    if mode == "Road segment":
        labels = {segment["id"]: f'{segment["road_name"]} - {segment["label"]} ({segment["inspections"]})' for segment in segments}
        choice = st.selectbox("Segment", list(labels), format_func=lambda value: labels[value], key="trends-segment")
        history = database.segment_history(choice)
        title = labels[choice]
    else:
        labels = {
            index: f"{road['location_display']} ({len(road['inspections'])} inspection(s))" for index, road in enumerate(roads)
        }
        choice = st.selectbox("Road", list(labels), format_func=lambda index: labels[index], key="trends-road")
        history = database.road_history(roads[choice]["location_key"])
        title = labels[choice]

    st.caption(f"Showing {title}.")

    # A trend across a model change is a trend across two measurements. Say so where the
    # chart is read, not in a footnote.
    version_check = versions.compare(history)
    if not version_check["comparable"]:
        st.error("This history spans more than one model or application version")
        st.markdown(version_check["warning"])

    if len(history) < 2:
        st.warning(
            "This road has only one inspection, so there is no trend yet. Inspect the same road again and the "
            "comparison will appear here."
        )
        st.dataframe(history, width="stretch", hide_index=True)
        return

    import plotly.graph_objects as go

    times = [item["created_at"] for item in history]
    severities = [float(item["severity_score"] or 0.0) for item in history]
    cumulative_index = []
    for position in range(1, len(history) + 1):
        scored = rci.score_road(
            [
                {
                    "class_counts": item.get("class_counts") or {},
                    "area_share": item.get("area_share") or 0.0,
                    "severity_score": float(item["severity_score"] or 0.0),
                }
                for item in history[:position]
            ]
        )
        cumulative_index.append(scored["score"] if scored else None)

    figure = go.Figure()
    figure.add_trace(
        go.Scatter(
            x=times, y=severities, mode="lines+markers", name="severity score (that inspection)",
            line=dict(color="#c0392b", width=2),
        )
    )
    figure.add_trace(
        go.Scatter(
            x=times, y=cumulative_index, mode="lines+markers", name="condition index (cumulative)",
            line=dict(color="#0a6eb4", width=2, dash="dot"),
        )
    )
    figure.update_layout(
        height=360,
        margin=dict(l=10, r=10, t=30, b=10),
        yaxis=dict(range=[0, 100], title="score (0-100)"),
        xaxis_title="inspection time",
        legend=dict(orientation="h", yanchor="bottom", y=1.02),
    )
    st.markdown("##### Condition over time")
    st.caption(
        "The red line is the severity score of each inspection as recorded. The blue line is the Road Condition Index "
        "computed on the inspections up to that point, so it is cumulative and smooths out as the history grows."
    )
    st.plotly_chart(figure, width="stretch", config={"displayModeBar": False})

    changes = database.class_change(history)
    st.markdown("##### What changed since the previous inspection")
    st.caption(
        "A class marked **not detected in the latest inspection** is exactly that. It is not called repaired: the "
        "model missing a defect is not evidence that anyone fixed it, and only a person can confirm a repair."
    )
    if changes:
        st.dataframe(
            [
                {
                    "class": item["class_code"],
                    "status": item["status"],
                    "detections in the latest": item["in_latest"],
                    "inspections where it was seen before": item["earlier_inspections"],
                    "first seen": item["first_seen"],
                }
                for item in changes
            ],
            width="stretch",
            hide_index=True,
        )
    else:
        st.info("No class appears in this road's history yet.")

    st.markdown("##### Every inspection at this road")
    st.dataframe(
        [
            {
                "record": item["report_reference"],
                "when": item["created_at"],
                "photo": item["source_name"],
                "defects": item["detection_count"],
                "severity": item["severity_level"],
                "severity score": round(float(item["severity_score"] or 0), 1),
                "priority": round(float(item["priority_score"] or 0), 1),
                "classes": ", ".join(sorted((item.get("class_counts") or {}).keys())) or "none",
            }
            for item in history
        ],
        width="stretch",
        hide_index=True,
    )
