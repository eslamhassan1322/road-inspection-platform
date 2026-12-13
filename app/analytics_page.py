"""The consolidated analytics page: every headline number in one place.

Why it exists: the audit's complaint was not that the numbers were wrong, it was that
they were scattered. A person asking "how is the network doing" had to open the
dashboard, the trends page, the map and the road condition index and hold four answers
in their head. This page answers that question on one screen, from the database as it
is now, and links out to the page that goes deeper on each family of numbers.

It adds no formula. Every figure here comes from ``app/analytics.py``, which reads the
same rows through the same helpers those four pages use, so a number cannot disagree
with the page it came from.

Two limits are printed on the page rather than left to be discovered:

* Severity grades an inspection, not an individual box, so "defects by severity" counts
  the detections recorded by inspections at each level.
* A road score is only a road score once there is evidence from more than one visit.
  Provisional scores stay marked provisional here, exactly as on the road condition
  page.
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from app import analytics
from app.inference import class_description


def _stamp(value: str | None) -> str:
    """A stored ISO timestamp as something readable, or an empty cell.

    The full value is kept in the database; the page only trims the seconds and the
    offset, because a table of fifteen-digit timestamps is unreadable and the second is
    never the question.
    """
    text = str(value or "")
    if len(text) >= 16 and text[10] == "T":
        return f"{text[:10]} {text[11:16]}"
    return text


def _empty_state() -> None:
    st.info(
        "No inspections recorded yet, so there is nothing to analyse. Every number on this page is computed from "
        "stored records: run an inspection, and the page fills in. It will not show a demonstration figure in the "
        "meantime."
    )


def _headline(data: dict) -> None:
    totals = data["totals"]
    condition = data["condition"]
    risk = data["risk"]

    columns = st.columns(4)
    columns[0].metric("Inspections", totals["inspections"], help="Rows in the inspections table.")
    columns[1].metric("Defects recorded", totals["detections"], help="Rows in the detections table, one per box.")
    columns[2].metric(
        "Mean severity",
        totals["avg_severity"],
        help="The mean of the stored severity score (0-100). A rule, not a trained classifier.",
    )
    columns[3].metric(
        "High-severity inspections",
        totals["high_severity"],
        help="Inspections the severity rule graded High.",
    )

    columns = st.columns(4)
    columns[0].metric("Roads scored", condition["roads_scored"], help=f"{condition['provisional']} of them provisional")
    columns[1].metric("Open defects", risk["defects"].get("open", 0), help="New, Existing or Under Review")
    columns[2].metric(
        "Alerts awaiting action",
        risk["alerts"].get("Pending", 0) + risk["alerts"].get("Under Review", 0) + risk["alerts"].get("Action Required", 0),
        help="Pending, Under Review and Action Required. Resolved alerts are not counted.",
    )
    columns[3].metric("Survey passes", data["surveys"], help="A survey is one pass along a road.")


def _comparison(data: dict) -> None:
    comparison = data["comparison"]
    current, previous = comparison["current"], comparison["previous"]

    st.markdown("##### This month against last month")
    if current is None:
        st.caption("No month has a record yet, so there is nothing to compare.")
        return
    if previous is None:
        st.caption(
            f"Only one month has records ({current['month']}), so there is no earlier month to compare against. "
            "Nothing is estimated to fill the gap."
        )
        return

    columns = st.columns(3)
    columns[0].metric(
        f"Inspections in {current['month']}",
        current["inspections"],
        delta=comparison["delta_inspections"],
        help=f"{previous['month']} had {previous['inspections']}.",
    )
    columns[1].metric(
        f"Defects in {current['month']}",
        current["defects"],
        delta=comparison["delta_defects"],
        help=f"{previous['month']} had {previous['defects']}.",
    )
    delta_severity = comparison["delta_mean_severity"]
    columns[2].metric(
        f"Mean severity in {current['month']}",
        current["mean_severity"],
        delta=None if delta_severity is None else round(delta_severity, 1),
        delta_color="inverse",
        help=f"{previous['month']} averaged {previous['mean_severity']}. Lower is better, so a fall is good.",
    )
    st.caption(
        "Both months are real months in the database. A month with no records is absent rather than zero, so a gap "
        "in inspection activity never reads as a fall in damage."
    )


def _defects(data: dict) -> None:
    left, right = st.columns(2)

    with left:
        st.markdown("##### Defects by class")
        rows = data["defects_by_class"]
        if not rows:
            st.caption("No detection has been recorded yet.")
        else:
            frame = pd.DataFrame(
                [
                    {
                        "class": row["class_code"],
                        "name": class_description(row["class_code"]),
                        "defects": row["count"],
                        "mean confidence": round(float(row["avg_confidence"] or 0.0), 3),
                    }
                    for row in rows
                ]
            )
            st.dataframe(frame, width="stretch", hide_index=True)
            st.bar_chart(frame.set_index("class")["defects"])

    with right:
        st.markdown("##### Defects by severity")
        frame = pd.DataFrame(data["defects_by_severity"])
        st.dataframe(
            frame.rename(
                columns={
                    "severity_level": "severity level",
                    "inspections": "inspections",
                    "defects": "defects in them",
                    "avg_confidence": "mean confidence",
                }
            ),
            width="stretch",
            hide_index=True,
        )
        st.caption(
            "The severity rule grades an inspection, not a box, so these are the detections recorded by inspections "
            "at each level rather than a grade for each box."
        )


def _condition(data: dict) -> None:
    condition = data["condition"]
    st.markdown("##### Road condition")
    if condition["roads_scored"] == 0:
        st.caption("No road has an inspection yet, so nothing can be scored.")
        return

    columns = st.columns(6)
    columns[0].metric("Roads scored", condition["roads_scored"], help=f"{condition['provisional']} provisional")
    for index, band in enumerate(["Critical", "Poor", "Fair", "Good", "Excellent"], start=1):
        columns[index].metric(band, condition["bands"].get(band, 0))

    if condition["provisional"] == 0:
        st.caption(
            "Every road here has inspections on more than one day, so each score is a road score rather than a "
            "provisional one. The index is project-defined, not a certified PCI."
        )
    else:
        st.caption(
            f"{condition['provisional']} of these scores are provisional: a road score needs inspections on more than "
            "one day, and a single photo is reported as a frame score. The index is project-defined, not a certified PCI."
        )

    ranking = pd.DataFrame(condition["worst"])
    # The score type already says whether the number is a road score or a provisional
    # one, so the separate boolean column would only repeat it as a row of checkboxes.
    ranking = ranking.drop(columns=[column for column in ("provisional",) if column in ranking.columns])
    st.dataframe(
        ranking.rename(
            columns={
                "location": "road",
                "score": "score",
                "band": "band",
                "label": "score type",
                "inspections": "inspections",
                "evidence": "evidence",
            }
        ),
        width="stretch",
        hide_index=True,
    )

    if condition["by_month"]:
        st.markdown("###### Mean frame score by month")
        import altair as alt

        frame = pd.DataFrame(condition["by_month"])
        # Zero-based is wrong for this series: every score sits between 60 and 80, and an
        # axis anchored at zero would draw a flat line and hide the movement the section
        # exists to show. The domain is the index's own 0-100 range instead.
        chart = (
            alt.Chart(frame)
            .mark_line(point=True)
            .encode(
                x=alt.X("month:N", title="month"),
                y=alt.Y("mean_frame_score:Q", title="mean frame score (0-100)", scale=alt.Scale(domain=[0, 100])),
                tooltip=["month:N", "mean_frame_score:Q", "inspections:Q"],
            )
            .properties(height=260)
        )
        st.altair_chart(chart, width="stretch")
        st.caption(
            "This is the mean score of the photos taken in each month, not the condition of the network: it answers "
            "\"how bad were the inspections that month\". Months with no inspection are absent, not zero."
        )


def _geography(data: dict) -> None:
    geography = data["geography"]
    st.markdown("##### Geographic distribution")
    columns = st.columns(4)
    columns[0].metric("Inspections with a position", geography["positioned"])
    columns[1].metric("Without a position", geography["missing"], help="No coordinate was recorded. None is invented.")
    columns[2].metric("With a judged fix", geography["with_accuracy"], help="A coordinate carrying an accuracy in metres")
    columns[3].metric("With a fix time", geography["with_fix_time"])

    districts = geography["districts"]
    if not districts:
        st.caption("No district has been recorded on any inspection.")
        return
    st.dataframe(
        pd.DataFrame(districts).rename(
            columns={
                "district": "district",
                "inspections": "inspections",
                "defects": "defects",
                "worst_severity": "worst severity",
                "positioned": "positioned",
            }
        ),
        width="stretch",
        hide_index=True,
    )
    st.caption("A district is typed by the inspector, never geocoded from a coordinate, so \"not given\" is a real row.")


def _priority(data: dict) -> None:
    priority = data["priority"]
    st.markdown("##### Maintenance priority")
    columns = st.columns(4)
    columns[0].metric("Records with a priority score", priority["scored"], help=f"{priority['unscored']} without one")
    columns[1].metric("Mean priority", priority["mean_score"], help="0-100, severity times the road-type multiplier")
    columns[2].metric("Highest priority", priority["max_score"])
    columns[3].metric(
        "Open alerts",
        data["risk"]["alerts"].get("Pending", 0)
        + data["risk"]["alerts"].get("Under Review", 0)
        + data["risk"]["alerts"].get("Action Required", 0),
    )

    left, right = st.columns(2)
    with left:
        st.dataframe(
            pd.DataFrame(priority["buckets"]).rename(columns={"band": "priority band", "inspections": "inspections"}),
            width="stretch",
            hide_index=True,
        )
    with right:
        st.dataframe(
            pd.DataFrame(priority["by_road_type"]).rename(
                columns={
                    "road_type": "road type",
                    "scored": "scored",
                    "mean_score": "mean priority",
                    "max_score": "highest",
                }
            ),
            width="stretch",
            hide_index=True,
        )
    st.caption(
        "Priority is the stored severity score times the road-type multiplier (local x1.00, arterial x1.25, "
        "highway x1.50). It is a maintenance ordering, not a prediction of accidents."
    )


def _hotspots(data: dict) -> None:
    st.markdown("##### Places that keep coming back")
    hotspots = data["risk"]["hotspots"]
    if not hotspots:
        st.caption("No inspection has a location yet.")
        return
    frame = pd.DataFrame(hotspots)
    # The raw level list is a GROUP_CONCAT of the levels seen at that place; the counts
    # beside it say the same thing and can be read at a glance.
    frame = frame.drop(columns=[column for column in ("levels",) if column in frame.columns])
    if "last_seen" in frame.columns:
        frame["last_seen"] = frame["last_seen"].map(_stamp)
    st.dataframe(
        frame.rename(
            columns={
                "location": "location",
                "inspections": "inspections",
                "high_count": "high severity",
                "medium_count": "medium severity",
                "worst_score": "worst score",
                "last_seen": "last seen",
            }
        ),
        width="stretch",
        hide_index=True,
    )
    st.caption("Grouped by the normalised location key, so a differently typed version of the same name counts once.")


def _activity(data: dict) -> None:
    st.markdown("##### Inspection activity")
    months = data["by_month"]
    if months:
        frame = pd.DataFrame(months)
        st.bar_chart(frame.set_index("month")[["inspections", "defects"]])
        st.dataframe(
            frame.rename(
                columns={
                    "month": "month",
                    "inspections": "inspections",
                    "defects": "defects",
                    "mean_severity": "mean severity",
                    "high_severity": "high severity",
                }
            ),
            width="stretch",
            hide_index=True,
        )

    left, right = st.columns(2)
    with left:
        st.markdown("###### By source")
        st.dataframe(
            pd.DataFrame(data["by_source"]).rename(
                columns={"source_type": "source", "inspections": "inspections", "defects": "defects"}
            ),
            width="stretch",
            hide_index=True,
        )
    with right:
        st.markdown("###### By person")
        people = pd.DataFrame(data["by_inspector"])
        for column in ("first_seen", "last_seen"):
            if column in people.columns:
                people[column] = people[column].map(_stamp)
        st.dataframe(
            people.rename(
                columns={
                    "inspector": "recorded by",
                    "inspections": "inspections",
                    "defects": "defects",
                    "first_seen": "first",
                    "last_seen": "last",
                }
            ),
            width="stretch",
            hide_index=True,
        )
        st.caption("The name is the one typed in the review box or the API key label, not a login.")


def render() -> None:
    """Draw the consolidated analytics page."""
    data = analytics.overview()

    st.caption(
        "Every figure on this page is computed from the stored records when the page opens, by the same functions the "
        "dashboard, the trends page, the map and the road condition index use. Nothing here is a constant or a cached "
        "summary."
    )

    if data["empty"]:
        _empty_state()
    else:
        _headline(data)
        st.divider()
        _comparison(data)
        st.divider()
        _defects(data)
        st.divider()
        _condition(data)
        st.divider()
        _geography(data)
        st.divider()
        _priority(data)
        st.divider()
        _hotspots(data)
        st.divider()
        _activity(data)

    with st.expander("Where each number comes from"):
        for line in analytics.provenance():
            st.markdown(f"- {line}")
        st.caption(
            "Deeper views: Dashboard for the live totals, Road condition index for the ranking arithmetic, Road trends "
            "for one road over time, Map and location for the geography, Risk alerts and Defect register for the work "
            "queues."
        )
