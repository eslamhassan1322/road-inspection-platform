"""The Road Condition Index page: rank roads, and show the arithmetic.

Why it exists: the dashboard answers "how much damage is in the database", and the
map answers "where". Neither answers the question a maintenance budget asks: which
road is worst, and by how much. This page scores every road from its own records and
shows the components behind each score, so the ranking can be checked instead of
trusted.

The page states twice that the index is project-defined: once in the notice at the
top and once beside the formula. That repetition is deliberate - a 0-100 number with
bands next to it looks official, and it is not.
"""

from __future__ import annotations

import streamlit as st

from app import database, rci

BAND_COLOURS = {
    "Excellent": "#2e8b57",
    "Good": "#7bb661",
    "Fair": "#e6b800",
    "Poor": "#e67e22",
    "Critical": "#c0392b",
}


def render() -> None:
    """Score every road, rank them worst first, and show what drives each score."""
    roads = database.road_profiles()
    if not roads:
        st.info("No inspections recorded yet, so no road has a condition score.")
        return

    scored = []
    for road in roads:
        result = rci.score_road(road["inspections"])
        if result is None:
            continue
        scored.append({"road": road, "result": result})

    if not scored:
        st.info("No road has a scored inspection yet.")
        return

    scored.sort(key=lambda item: item["result"]["score"])

    band_counts: dict[str, int] = {}
    for item in scored:
        band_counts[item["result"]["band"]] = band_counts.get(item["result"]["band"], 0) + 1

    metrics = st.columns(6)
    metrics[0].metric("Roads scored", len(scored))
    for index, band in enumerate(["Critical", "Poor", "Fair", "Good", "Excellent"], start=1):
        metrics[index].metric(band, band_counts.get(band, 0))

    import plotly.graph_objects as go

    figure = go.Figure(
        go.Bar(
            x=[item["result"]["score"] for item in scored],
            y=[item["road"]["location_display"][:42] for item in scored],
            orientation="h",
            marker_color=[BAND_COLOURS.get(item["result"]["band"], "#888") for item in scored],
            text=[f'{item["result"]["score"]:.1f} ({item["result"]["band"]})' for item in scored],
            textposition="outside",
            hovertemplate="%{y}<br>index %{x:.1f}<extra></extra>",
        )
    )
    figure.update_layout(
        height=max(240, 46 * len(scored)),
        margin=dict(l=10, r=10, t=10, b=10),
        xaxis=dict(range=[0, 105], title="Road Condition Index (higher is better)"),
        yaxis=dict(autorange="reversed"),
        showlegend=False,
    )
    st.markdown("##### Roads, worst first")
    st.plotly_chart(figure, width="stretch", config={"displayModeBar": False})

    st.dataframe(
        [
            {
                "road": item["road"]["location_display"],
                "index": item["result"]["score"],
                "band": item["result"]["band"],
                "inspections": item["result"]["inspections"],
                "mean weighted defects": item["result"]["mean_weighted_load"],
                "mean covered share": item["result"]["mean_area_share"],
                "mean severity": item["result"]["mean_severity"],
                "worst severity": item["result"]["worst_severity"],
            }
            for item in scored
        ],
        width="stretch",
        hide_index=True,
    )

    st.markdown("##### What drives each score")
    st.caption(
        "Each component is 0-100 and higher is better. The index is the weighted sum of the four, so a low density "
        "score with a high severity score means many small defects rather than one bad one."
    )
    st.dataframe(
        [
            {
                "road": item["road"]["location_display"],
                "index": item["result"]["score"],
                "density (35%)": item["result"]["components"]["density"],
                "area (25%)": item["result"]["components"]["area"],
                "severity (30%)": item["result"]["components"]["severity"],
                "consistency (10%)": item["result"]["components"]["consistency"],
            }
            for item in scored
        ],
        width="stretch",
        hide_index=True,
    )

    with st.expander("The exact formula, and what it is not"):
        for line in rci.explain():
            st.markdown(f"- {line}")
        st.markdown(
            "**It is not an engineering standard.** No calibration against a published road condition scale was "
            "possible in this project, and the bands are this project's own. A score here means 'worse than the "
            "next road by this arithmetic', not 'PCI 62'."
        )

    unplaced = [item for item in scored if item["road"]["location_key"] == ""]
    if unplaced:
        st.caption(
            "Inspections saved without a road location are scored together under 'no location given'. They are "
            "shown rather than hidden, but the group is not a road."
        )
