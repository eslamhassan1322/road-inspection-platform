"""The Road Condition Index page: rank roads, and show the arithmetic.

Why it exists: the dashboard answers "how much damage is in the database", and the
map answers "where". Neither answers the question a maintenance budget asks: which
road is worst, and by how much. This page scores every road from its own records and
shows the components behind each score, so the ranking can be checked instead of
trusted.

The page states twice that the index is project-defined: once in the notice at the
top and once beside the formula. That repetition is deliberate - a 0-100 number with
bands next to it looks official, and it is not.

It also keeps the three levels apart. A frame score is one photo, a survey score is one
pass along a road, and a road score is every inspection of that road; the arithmetic is
the same, the evidence behind it is not. A road score from a single visit is shown as
provisional, in the table and in a list above it, because a single photo cannot describe
kilometres of carriageway.
"""

from __future__ import annotations

import streamlit as st

from app import database, rci, seeded, versions

BAND_COLOURS = {
    "Excellent": "#2e8b57",
    "Good": "#7bb661",
    "Fair": "#e6b800",
    "Poor": "#e67e22",
    "Critical": "#c0392b",
}


def _levels_section(roads: list[dict]) -> None:
    """Show the frame, survey and road levels side by side for one road."""
    st.markdown("##### Frame, survey and road: the same arithmetic on different evidence")
    st.caption(
        "Pick a road and look at one of its photos, one of its survey passes, and the whole road. The number is "
        "computed the same way each time; what changes is how much evidence stands behind it, and the label says "
        "which one you are reading."
    )
    options = {road["location_display"]: road for road in roads if road["inspections"]}
    if not options:
        st.info("No road has an inspection yet.")
        return
    chosen = st.selectbox("Road", list(options), key="rci-levels-road")
    road = options[chosen]
    inspections = road["inspections"]

    road_result = rci.score_road(inspections)
    rows = []
    if road_result:
        rows.append(
            {
                "level": rci.LEVEL_LABEL["road"],
                "score": road_result["score"],
                "band": road_result["band"],
                "evidence": road_result["coverage"]["headline"],
                "called": road_result["label"],
            }
        )
    survey_ids = sorted({item["survey_id"] for item in inspections if item.get("survey_id") is not None})
    for survey_id in survey_ids[:3]:
        members = [item for item in inspections if item.get("survey_id") == survey_id]
        survey_result = rci.survey_score(members)
        if survey_result:
            rows.append(
                {
                    "level": f'{rci.LEVEL_LABEL["survey"]} (#{survey_id})',
                    "score": survey_result["score"],
                    "band": survey_result["band"],
                    "evidence": survey_result["coverage"]["headline"],
                    "called": "provisional survey score",
                }
            )
    for item in inspections[:3]:
        frame_result = rci.frame_score(item)
        if frame_result:
            rows.append(
                {
                    "level": f'{rci.LEVEL_LABEL["frame"]} (inspection {item["id"]})',
                    "score": frame_result["score"],
                    "band": frame_result["band"],
                    "evidence": frame_result["coverage"]["headline"],
                    "called": "provisional frame score",
                }
            )
    st.dataframe(rows, width="stretch", hide_index=True)
    st.caption(rci.ONE_PHOTO_IS_NOT_A_ROAD)


def render() -> None:
    """Score every road, rank them worst first, and show what drives each score."""
    seeded.counts_banner(noun="inspection record")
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

    # Length measured is shown beside the inspection count and deliberately kept out of the
    # score: see rci.measured_length.
    segment_lengths = database.segment_lengths()

    # The ranking mixes every road, so it mixes every version that produced a record. If
    # there is more than one, the ranking compares models as well as roads and the page has
    # to say so before anybody reads the order as a difference between roads.
    fingerprints = database.version_fingerprints()
    if len(fingerprints) > 1:
        version_check = versions.compare(fingerprints)
        st.error("These scores come from more than one model or application version")
        st.markdown(version_check["warning"])

    provisional = [item for item in scored if item["result"]["provisional"]]
    if provisional:
        st.warning(
            f"**{len(provisional)} of {len(scored)} road scores are provisional.** "
            + rci.ONE_PHOTO_IS_NOT_A_ROAD
            + " What is missing: "
            + "; ".join(
                f'{item["road"]["location_display"]} has {item["result"]["coverage"]["needs"]}'
                for item in provisional[:5]
            )
            + ("." if len(provisional) <= 5 else "; and others.")
            + " The numbers are still shown, because a provisional score is honest about its evidence: it is the "
            "label that would be wrong, not the arithmetic."
        )

    band_counts: dict[str, int] = {}
    for item in scored:
        band_counts[item["result"]["band"]] = band_counts.get(item["result"]["band"], 0) + 1

    metrics = st.columns(6)
    metrics[0].metric("Roads scored", len(scored), help=f"{len(provisional)} of them provisional")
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
                "score type": item["result"]["label"],
                "evidence": item["result"]["coverage"]["headline"],
                "length measured": rci.measured_length(item["road"]["inspections"], segment_lengths)["headline"],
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

    st.caption(
        "Length measured is an added fact, not part of the index. It is the stretch between the first and the last "
        "placed record on each segment of that road, over the segment's own length, with records that could not be "
        "placed counted as gaps. One placed record is a point, not a stretch, so it measures 0 m however long the "
        "segment is. A road looked at over 40 m and a road looked at over 4 km are scored by the same arithmetic, so "
        "this column says how much of the road the evidence covers and never moves the number."
    )

    _levels_section(roads)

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
