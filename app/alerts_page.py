"""Risk alerts: a maintenance priority with a status and a history.

Why it exists: a dashboard number does not get a crew sent. An alert is the thing a
supervisor actually works: it names a place, a severity and a priority, it has a
status, and it keeps a history of who moved it and why.

What it deliberately is not: a prediction of accidents. Nothing in this project
measures crashes, traffic volume or collision risk, and no wording here claims that a
defect causes accidents. An alert means "this stretch needs attention before the
others", which is a maintenance judgement, and the page says so in as many words.

Alerts are raised by a person, from suggested high-severity records. The register never
fills itself: the suggestions are computed, the button that creates the alert is
pressed by somebody, and that is recorded.
"""

from __future__ import annotations

import streamlit as st

from app import database


def render() -> None:
    """Show the alert register, raise alerts from suggestions, and move statuses."""
    counts = database.alert_counts()

    metrics = st.columns(4)
    for index, status in enumerate(database.ALERT_STATUSES):
        metrics[index].metric(status, counts.get(status, 0))

    st.text_input(
        "Your name",
        key="alert_actor",
        placeholder="Recorded with every status change",
        help="A status change without a name is refused, because an alert resolved by nobody is not a record.",
    )
    actor = (st.session_state.get("alert_actor") or "").strip()

    st.markdown("##### Suggested alerts")
    st.caption(
        "High-severity records at a place that has no open alert. These are suggestions: nothing is created until "
        "somebody presses the button."
    )
    candidates = database.alert_candidates()
    if not candidates:
        st.info("No high-severity record is waiting for an alert.")
    else:
        st.dataframe(
            [
                {
                    "record": row["report_reference"],
                    "when": row["created_at"],
                    "place": row["location"] or "no location given",
                    "severity": f'{row["severity_level"]} ({row["severity_score"]:.0f}/100)',
                    "priority": round(row["priority_score"] or 0, 1),
                    "defects": row["detection_count"],
                }
                for row in candidates
            ],
            width="stretch",
            hide_index=True,
        )
        labels = {row["id"]: f'{row["report_reference"]} - {row["location"] or "no location given"}' for row in candidates}
        chosen = st.selectbox("Raise an alert for", list(labels), format_func=lambda value: labels[value], key="alert-candidate")
        if st.button("Raise this alert", type="primary", disabled=not actor):
            row = next(item for item in candidates if item["id"] == chosen)
            database.create_alert(
                row["location_key"] or "",
                row["severity_level"],
                row["location"],
                None,
                row["priority_score"],
                title=f'High severity at {row["location"] or "an unrecorded place"}',
                detail=f'From {row["report_reference"]}: {row["detection_count"]} defects, severity {row["severity_score"]:.0f}/100.',
                source_inspection_id=row["id"],
                created_by=actor,
            )
            st.session_state["alert_flash"] = "Alert raised."
            st.rerun()
        if not actor:
            st.caption("Enter your name above to raise an alert.")

    if st.session_state.get("alert_flash"):
        st.success(st.session_state.pop("alert_flash"))

    st.divider()
    contested_alerts = {item["subject_uid"] for item in database.contested_subjects() if item["table_name"] == "alerts"}
    if contested_alerts:
        st.warning(
            f"**{len(contested_alerts)} alert(s) are contested.** Two machines hold different versions of the same "
            f"alert, so nothing was overwritten. The decision is on the Backup and sync page."
        )

    st.markdown("##### The alert register")
    status_filter = st.selectbox("Show", ["All"] + list(database.ALERT_STATUSES), key="alert-filter")
    alerts = database.list_alerts(None if status_filter == "All" else status_filter)
    if not alerts:
        st.info("No alerts in this view.")
        return

    st.dataframe(
        [
            {
                "id": alert["id"],
                "status": alert["status"],
                "place": alert["location_display"] or alert["location_key"] or "unrecorded",
                "severity": alert["severity_level"],
                "priority": round(alert["priority_score"] or 0, 1),
                "raised": alert["created_at"],
                "updated": alert["updated_at"],
                "title": alert["title"] or "",
            }
            for alert in alerts
        ],
        width="stretch",
        hide_index=True,
    )

    labels = {alert["id"]: f'#{alert["id"]} {alert["status"]} - {alert["title"] or alert["location_display"]}' for alert in alerts}
    chosen_alert = st.selectbox("Open an alert", list(labels), format_func=lambda value: labels[value], key="alert-open")

    left, right = st.columns(2)
    with left:
        st.markdown("###### Move it to another status")
        with st.form("alert-status-form"):
            new_status = st.selectbox("New status", list(database.ALERT_STATUSES), index=1)
            note = st.text_input("Note (optional)")
            submitted = st.form_submit_button("Save status", type="primary")
        if submitted:
            if not actor:
                st.error("Enter your name at the top of the page first.")
            else:
                try:
                    database.update_alert_status(chosen_alert, new_status, actor, note)
                except ValueError as exc:
                    st.error(str(exc))
                else:
                    st.session_state["alert_flash"] = f"Alert #{chosen_alert} moved to {new_status}."
                    st.rerun()
    with right:
        st.markdown("###### History")
        events = database.alert_events(chosen_alert)
        st.dataframe(
            [
                {
                    "when": event["changed_at"],
                    "from": event["from_status"] or "",
                    "to": event["to_status"],
                    "by": event["changed_by"],
                    "note": event["note"] or "",
                }
                for event in events
            ],
            width="stretch",
            hide_index=True,
        )
