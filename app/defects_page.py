"""The defect register page: what has been found, whether it is the same defect, and what happened to it.

Why it exists: the dashboard lists open defects and the review page confirms single
detections. Neither can answer the question a crew actually asks - *is this the
pothole I saw in November, and did anybody fix it?* That needs a defect to have its
own identity, a list of the visits that are the same defect, and a status history.

Three things this page is careful about, because they are the project's rules:

* it says which matches the system made and which a person made, on every visit;
* it never turns "not seen again" into "repaired" - that needs the evidence field;
* it shows the status history as it is stored, appended and never rewritten.
"""

from __future__ import annotations

import pandas as pd
import streamlit as st

from app import database, defects, design as styles, geo, ui
from app.inference import class_description

STATUS_ORDER = list(defects.STATUSES)


def _counts_row() -> None:
    counts = database.defect_counts()
    columns = st.columns(5)
    for column, status in zip(columns, STATUS_ORDER):
        column.metric(status, counts.get(status, 0), help=defects.STATUS_MEANING[status])


def _defect_table(rows: list[dict]) -> None:
    if not rows:
        st.info("No defect matches this filter.")
        return
    # A defect two machines disagree about is shown as contested rather than quietly
    # displaying whichever status this machine happens to hold.
    contested_uids = {item["subject_uid"] for item in database.contested_subjects()}
    if any(row["defect_uid"] in contested_uids for row in rows):
        st.warning(
            "Some defects here are contested: two machines hold different versions of the same defect, so nothing "
            "was overwritten. The decision is on the Backup and sync page."
        )
    st.dataframe(
        pd.DataFrame(
            [
                {
                    "ID": row["id"],
                    "Class": f'{row["class_code"]} - {class_description(row["class_code"])}',
                    "Status": row["status"],
                    "Sync": "contested" if row["defect_uid"] in contested_uids else "",
                    "Where": row["location_display"] or row["location_key"] or "no location text",
                    "Anchor": (
                        f'{float(row["anchor_latitude"]):.6f}, {float(row["anchor_longitude"]):.6f}'
                        if row["anchor_latitude"] is not None
                        else "no coordinate"
                    ),
                    "Anchor accuracy": geo.accuracy_label(row["anchor_accuracy_m"]),
                    "First seen": row["first_seen_at"],
                    "Last seen": row["last_seen_at"],
                    "Merged into": row["merged_into_id"] or "",
                }
                for row in rows
            ]
        ),
        hide_index=True,
        width="stretch",
    )


def _detail(defect_id: int) -> None:
    defect = database.get_defect(defect_id)
    if defect is None:
        st.error("That defect could not be read.")
        return

    st.markdown(f"#### Defect {defect['id']}: {defect['class_code']} {class_description(defect['class_code'])}")
    st.caption(
        f"Status **{defect['status']}**: {defects.STATUS_MEANING.get(defect['status'], '')}. "
        + (
            "The anchor is the coordinate of the first sighting and it never moves."
            if defect["anchor_latitude"] is not None
            else "This defect has no anchor coordinate, so it cannot be matched by position - only by a person."
        )
    )

    visits = defects.visits_with_evidence(defect_id)
    st.markdown("##### Visits")
    if visits:
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "Seen at": row["seen_at"],
                        "Inspection": row["inspection_id"],
                        "Matched by": {
                            "first-sighting": "first sighting",
                            "automatic": "the system (accuracies justified it)",
                            "manual": f'a person: {row["matched_by"]}',
                        }.get(row["match_kind"], row["match_kind"]),
                        "Distance from anchor (m)": row["distance_m"] if row["distance_m"] is not None else "",
                        "Accuracy then (m)": row["accuracy_m"] if row["accuracy_m"] is not None else "not recorded",
                        "Confidence": (
                            f"{row['confidence'] * 100:.1f}% ({row['band']})"
                            if row.get("band") else "no detection of this class"
                        ),
                        "Review state": row.get("review_short") or row.get("review_label") or "",
                        "Note": row["note"] or "",
                    }
                    for row in visits
                ]
            ),
            hide_index=True,
            width="stretch",
        )
    else:
        st.info("No visits recorded for this defect. It was migrated from the old register, which had no visits.")

    st.markdown("##### Status history (append-only)")
    history = database.defect_history(defect_id)
    if history:
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "When": row["changed_at"],
                        "From": row["from_status"] or "-",
                        "To": row["to_status"],
                        "By": row["changed_by"],
                        "Note": row["note"] or "",
                        "Evidence": row["evidence"] or "",
                    }
                    for row in history
                ]
            ),
            hide_index=True,
            width="stretch",
        )
        st.caption("These rows cannot be edited or deleted: the database refuses it.")
    else:
        st.info("No history rows for this defect.")

    newest = visits[-1] if visits else None
    if newest is not None:
        if newest.get("band"):
            evidence = f"{newest['band']} band ({newest['confidence'] * 100:.1f}%)"
            if newest.get("review_short"):
                evidence += f", {newest['review_short']}"
            evidence += f" in inspection {newest['inspection_id']}"
        else:
            evidence = (
                f"no detection of this class on inspection {newest['inspection_id']}, so the visit rests on the "
                "record rather than on a box"
            )
        st.caption(f"**Newest evidence:** {evidence}.")

    st.markdown("##### What you can do")
    left, middle = st.columns(2)
    with left:
        reviewer = st.text_input("Your name", key=f"defect-reviewer-{defect_id}", placeholder="e.g. Eslam")
        if st.button(
            "Put it under review",
            key=f"defect-review-{defect_id}",
            disabled=not reviewer.strip() or defect["status"] == "Under Review",
        ):
            try:
                database.set_defect_status(defect_id, "Under Review", reviewer.strip(), note="a person is looking at it")
            except ValueError as error:
                st.error(str(error))
            else:
                st.success("Marked as under review.")
                st.rerun()
    with middle:
        note = st.text_input("What was done", key=f"defect-repair-note-{defect_id}")
        evidence = st.text_input("Evidence", key=f"defect-repair-evidence-{defect_id}")
        if st.button(
            "Confirm the repair",
            key=f"defect-repair-{defect_id}",
            disabled=not reviewer.strip() or not note.strip() or not evidence.strip(),
        ):
            try:
                database.confirm_repair(defect_id, reviewer.strip(), note, evidence)
            except ValueError as error:
                st.error(str(error))
            else:
                st.success("Repair confirmed, with its evidence.")
                st.rerun()
        st.caption("Both a note and evidence are required. A defect that stops being seen is only potentially repaired.")


def _proposals() -> None:
    """Pairs of defects the accuracies could not separate, waiting for a person's decision."""
    st.markdown("#### Proposed matches")
    st.caption(
        "A proposal is a pair of defects of the same class whose distance is inside the proposal radius but not "
        "inside what the two recorded accuracies justify. The system does not choose between them: a person does, "
        "and the answer is kept here so the same pair is never put in front of somebody twice."
    )
    rows = defects.open_proposals(limit=10)
    if rows:
        reviewer = st.text_input(
            "Your name", key="proposal-reviewer", placeholder="e.g. Eslam",
            help="A decision is recorded with the name of the person who made it.",
        )
        for proposal in rows:
            new_id = int(proposal["new_defect_id"])
            candidate_id = int(proposal["candidate_id"])
            with st.expander(
                f"{proposal['class_code']} - defect {new_id} (inspection {proposal['inspection_reference']}) "
                f"against defect {candidate_id}",
                expanded=False,
            ):
                st.dataframe(
                    pd.DataFrame(
                        [
                            {"": "new defect", "value": f"#{new_id}, first seen {proposal['inspection_created_at']}"},
                            {
                                "": "candidate",
                                "value": (
                                    f"#{candidate_id}, {proposal['candidate_status']}, "
                                    f"first seen {proposal['candidate_first_seen']}"
                                ),
                            },
                            {
                                "": "measured distance",
                                "value": (
                                    f"{proposal['distance_m']:.0f} m"
                                    if proposal.get("distance_m") is not None else "not recorded"
                                ),
                            },
                            {
                                "": "distance the accuracies justify",
                                # None means one of the two accuracies is missing, and the rule then
                                # justifies no distance at all: say that rather than print a zero.
                                "value": (
                                    f"{proposal['allowed_m']:.0f} m"
                                    if proposal.get("allowed_m") is not None
                                    else "nothing: an accuracy is not recorded, so no distance is justified"
                                ),
                            },
                            {
                                "": "accuracies",
                                "value": (
                                    (
                                        f"{proposal['candidate_accuracy_m']:.0f} m"
                                        if proposal.get("candidate_accuracy_m") is not None else "not recorded"
                                    )
                                    + " (candidate) and "
                                    + (
                                        f"{proposal['new_accuracy_m']:.0f} m"
                                        if proposal.get("new_accuracy_m") is not None else "not recorded"
                                    )
                                    + " (new)"
                                ),
                            },
                        ]
                    ),
                    hide_index=True,
                    width="stretch",
                )
                note = st.text_input(
                    "What did you see?", key=f"proposal-note-{new_id}-{candidate_id}",
                    help="Required when you say the two are the same defect; optional when they are different.",
                )
                left, right = st.columns(2)
                if left.button("Same defect", key=f"proposal-same-{new_id}-{candidate_id}"):
                    try:
                        defects.record_proposal_decision(new_id, candidate_id, "same", reviewer, note=note)
                    except ValueError as error:
                        st.error(str(error))
                    else:
                        st.success(f"Defect {new_id} was merged into {candidate_id}, with your name on the decision.")
                        st.rerun()
                if right.button("Different defects", key=f"proposal-diff-{new_id}-{candidate_id}"):
                    try:
                        defects.record_proposal_decision(new_id, candidate_id, "different", reviewer, note=note or None)
                    except ValueError as error:
                        st.error(str(error))
                    else:
                        st.success(f"Recorded as two defects. This pair will not be proposed again.")
                        st.rerun()
    else:
        st.info("No proposal is waiting for a decision.")

    decided = defects.proposal_decisions(limit=20)
    if decided:
        st.markdown("##### Decisions already made (append-only)")
        st.dataframe(
            pd.DataFrame(
                [
                    {
                        "When": row["decided_at"],
                        "New defect": row["new_defect_id"],
                        "Candidate": row["candidate_id"],
                        "Decision": "same defect" if row["decision"] == "same" else "different defects",
                        "By": row["decided_by"],
                        "Note": row["note"] or "",
                    }
                    for row in decided
                ]
            ),
            hide_index=True,
            width="stretch",
        )
        st.caption("These rows cannot be edited or deleted: the database refuses it.")


def _manual_link() -> None:
    st.markdown("#### Link an inspection to a defect by hand")
    st.caption(
        "Use this when the system could not justify a match: the fixes are too imprecise, the record has no "
        "coordinate, or two defects are close together. Your decision is recorded as a person's, on the defect's "
        "own history, with your name."
    )
    inspections = database.list_inspections(limit=50)
    candidates = [row for row in database.all_defects(limit=200) if row["merged_into_id"] is None]
    if not inspections or not candidates:
        st.info("There need to be inspections and registered defects before anything can be linked.")
        return

    left, right, third = st.columns(3)
    with left:
        inspection_labels = {
            row["id"]: f'{row["report_reference"]} - {row["created_at"]} ({row["detection_count"]} defects)'
            for row in inspections
        }
        inspection_id = st.selectbox(
            "Inspection", list(inspection_labels), format_func=lambda value: inspection_labels[value], key="link-inspection"
        )
    with right:
        defect_labels = {
            row["id"]: f'{row["class_code"]} at {row["location_display"] or row["location_key"] or "no location"} '
                       f'({row["status"]}, first seen {row["first_seen_at"]})'
            for row in candidates
        }
        defect_id = st.selectbox(
            "Defect", list(defect_labels), format_func=lambda value: defect_labels[value], key="link-defect"
        )
    with third:
        linker = st.text_input("Your name", key="link-name", placeholder="e.g. Eslam")
        note = st.text_input("Why", key="link-note", placeholder="same pothole, seen from the other side")

    if st.button("Link them", key="link-submit", disabled=not linker.strip()):
        try:
            outcome = database.link_defect(defect_id, inspection_id, linker.strip(), note=note or None)
        except ValueError as error:
            st.error(str(error))
        else:
            if outcome.get("linked"):
                st.success(
                    f"Linked. Defect {defect_id} now has this inspection as a visit"
                    + (
                        f", and the duplicate row {outcome['merged_from']} was merged into it."
                        if outcome.get("merged_from")
                        else "."
                    )
                )
                st.rerun()
            else:
                st.info(f"Nothing changed: {outcome.get('reason', 'already linked')}.")


def render() -> None:
    ui.header(st, "Defect register", "One row per defect, not per location text: what was found, whether it is the same defect, and what happened to it.")

    st.caption(
        "The register adds at most one defect per class per inspection. Two potholes of the same class in a single "
        "frame therefore become one defect with one visit, not two defects: the record holds one coordinate for the "
        "inspection, so the register has no way to tell the two apart."
    )
    counts = database.defect_counts()
    if not any(counts.values()):
        st.markdown(
            styles.empty_state_html(
                "No defects registered yet",
                "The register fills itself as inspections are saved: each new record is matched against the defects "
                "already known, and what cannot be matched on the recorded accuracies waits here for a person.",
                "Analyse a road image from New inspection, or run `python -m app.demo_seed` for a demonstration set.",
            ),
            unsafe_allow_html=True,
        )
        return

    _counts_row()
    st.divider()

    _proposals()
    st.divider()

    st.markdown("#### All defects")
    filter_columns = st.columns(2)
    with filter_columns[0]:
        status_filter = st.selectbox("Status", ["All"] + STATUS_ORDER, key="defect-status-filter")
    with filter_columns[1]:
        class_filter = st.selectbox(
            "Class",
            ["All", "D00", "D10", "D20", "D40"],
            format_func=lambda value: value if value == "All" else f"{value} - {class_description(value)}",
            key="defect-class-filter",
        )
    rows = database.all_defects(status=None if status_filter == "All" else status_filter, limit=300)
    if class_filter != "All":
        rows = [row for row in rows if row["class_code"] == class_filter]
    _defect_table(rows)

    if rows:
        st.divider()
        labels = {
            row["id"]: f'#{row["id"]} {row["class_code"]} at {row["location_display"] or row["location_key"] or "no location"} ({row["status"]})'
            for row in rows
        }
        chosen = st.selectbox("Open one defect", list(labels), format_func=lambda value: labels[value], key="defect-detail")
        _detail(chosen)

    st.divider()
    _manual_link()

    st.caption(
        "Statuses: " + "; ".join(f"{name} - {meaning}" for name, meaning in defects.STATUS_MEANING.items()) + "."
    )
