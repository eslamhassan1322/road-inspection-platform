"""The risk ranking page: which segments come first, and the evidence for that order.

The caveat is drawn at the top of the page in its own box, not only in the PDF header: the
page is what a person looks at before they read or send the report, so it has to say what
the ordering is and what it is not before the first number is read.
"""

from __future__ import annotations

from datetime import datetime, timezone

import streamlit as st

from app import design as styles
from app import risk, seeded

# The ranking numbers are long enough that the reason has to be short in a table cell, but
# it must still name the rule. The full sentences live in app/risk.py and are what the tests
# check; these are the same rules, shortened for a column.
_SHORT_REASON = {
    "the highest priority score": "highest priority",
    f"the count at or above {risk.PRIORITY_THRESHOLD:.0f}": f"count at or above {risk.PRIORITY_THRESHOLD:.0f}",
    "the open alerts": "open alerts",
    "the name: every ranking number above is equal": "name: all equal",
    "a lower highest priority score": "lower priority",
    f"fewer records at or above {risk.PRIORITY_THRESHOLD:.0f}": f"fewer at or above {risk.PRIORITY_THRESHOLD:.0f}",
    "fewer open alerts": "fewer alerts",
    "the only segment": "only segment",
}


def _short(reason: str) -> str:
    return _SHORT_REASON.get(reason, reason)


def render() -> None:
    """Show the ranking, one segment's own records, and the printable report."""
    st.warning(risk.CAVEAT)
    seeded.counts_banner(noun="inspection record")
    st.caption(risk.RULE)

    ranking = risk.ranked_segments()
    if not ranking:
        st.markdown(
            styles.empty_state_html(
                "Nothing to rank yet",
                "The ranking is built from segments, and a segment needs a road. Nothing is invented to fill the "
                "table.",
                "Add a road and a segment on Roads and segments, then analyse an image against it.",
            ),
            unsafe_allow_html=True,
        )
        return

    st.markdown("##### Segments, worst first")
    st.dataframe(
        [
            {
                "rank": item["rank"],
                "segment": f'{item["road_name"]}, {item["label"]}',
                "highest priority": (
                    "not scored" if item["top_priority"] is None else round(item["top_priority"], 1)
                ),
                f"at or above {risk.PRIORITY_THRESHOLD:.0f}": item["at_or_above"],
                "alerts": item["open_alerts"],
                # Records and how many of them carry no score, in one column: they are the same
                # fact counted two ways, and the table has to fit a laptop without clipping.
                "records (unscored)": f'{item["records"]} ({item["unscored"]})',
                "length (m)": "no geometry" if item["length_m"] is None else round(item["length_m"]),
                "placed (span m)": (
                    f'{item["placed"]}, {round(item["span_m"])} m'
                    if item["placed"] >= 2 else f'{item["placed"]}, no span'
                ),
            }
            for item in ranking
        ],
        hide_index=True,
        width="stretch",
    )
    st.caption(
        "The record behind each position is named below, with the rule that keeps that row above the next one. "
        "Length and the span of placed records are printed beside the ranking and are not part of it: there is no "
        "per-kilometre figure here, because that would be a new formula and would let a short segment outrank a "
        "long one on arithmetic rather than evidence. The span is the distance between the outermost records on the "
        "segment that carry a position; it reads \"no span\" when fewer than two do, which is not the same as a "
        "measured zero."
    )

    st.markdown("##### The record that justifies each position")
    st.dataframe(
        [
            {
                "rank": item["rank"],
                "segment": f'{item["road_name"]}, {item["label"]}',
                "record": (item["top_record"] or {}).get("report_reference") or "none scored",
                "severity": (item["top_record"] or {}).get("severity_level") or "-",
                "priority": (item["top_record"] or {}).get("priority_score"),
                # The timestamp is on the record itself; the column that needs the room is the one
                # that states the rule, so the rule gets it.
                "why it sits here": _short(item["decided_by"]),
            }
            for item in ranking
        ],
        hide_index=True,
        width="stretch",
    )

    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    st.download_button(
        "Download the ranking as a PDF",
        data=risk.safety_report_pdf(),
        file_name=f"maintenance-priority-ranking-{stamp[:10]}.pdf",
        mime="application/pdf",
        key="risk-ranking-pdf",
    )

    st.divider()
    st.markdown("##### One segment, record by record")
    labels = {item["segment_id"]: f'{item["road_name"]}, {item["label"]}' for item in ranking}
    chosen = st.selectbox("Segment", list(labels), format_func=lambda key: labels[key], key="risk-segment")
    rows = risk.segment_records(chosen)
    if not rows:
        st.info("This segment has no record yet.")
        return
    st.dataframe(
        [
            {
                "record": row["report_reference"] or f'#{row["id"]}',
                "seen at": row["created_at"],
                "severity": row["severity_level"] or "unknown",
                "priority": "not scored" if row["priority_score"] is None else round(float(row["priority_score"]), 1),
                "along the segment": "not placed" if row["along_m"] is None else f'{float(row["along_m"]):.1f} m',
                "off the line": "not placed" if row["offset_m"] is None else f'{float(row["offset_m"]):.1f} m',
            }
            for row in rows
        ],
        hide_index=True,
        width="stretch",
    )
    st.caption(
        "A record with no stored priority score is listed as not scored rather than as zero, because a record "
        "nobody scored is not a record that scored badly."
    )
    st.download_button(
        "Download this segment as a PDF",
        data=risk.safety_report_pdf(chosen),
        file_name=f"maintenance-priority-segment-{chosen}-{stamp[:10]}.pdf",
        mime="application/pdf",
        key="risk-segment-pdf",
    )
