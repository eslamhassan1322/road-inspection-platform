"""The review page: a person confirms, rejects or corrects what the model found.

Why it exists: a detector's output is a claim, not a fact. Somebody has to be able to
say "that is a pothole, not alligator cracking", or "that is not a defect at all", and
that judgement has to be recorded somewhere the model's own rows cannot be changed.

How it keeps that promise:

* The detection rows are **never modified**. A decision lives in ``detection_reviews``
  and every decision appends a row to ``reviews`` with the reviewer, the time and the
  before and after state, so the audit trail is append-only and the original output can
  still be inspected afterwards.
* Nothing a reviewer writes is used for training automatically. Only detections a
  person has explicitly **confirmed** are offered to a training export, and that
  export is a function a training script has to call, not a side effect.
* "Repaired" is only ever a human claim. The button that sets it is here, it records
  who said so, and the trends page keeps saying "not detected" until this happens.
"""

from __future__ import annotations

import streamlit as st

from app import design as styles

from app import database
from data.rdd_classes import CLASS_CODES


def _reviewer() -> str:
    """Who is reviewing. Kept in session state so it is typed once per session."""
    return st.session_state.get("reviewer_name", "").strip()


def render() -> None:
    """Pick a record and review its detections, or confirm a repair at its road."""
    records = database.list_inspections(limit=200)
    if not records:
        st.markdown(
            styles.empty_state_html(
                "Nothing to review yet",
                "This queue holds detections that need a person: a low confidence band, a photo that failed the "
                "quality gate, or a class the model cannot support.",
                "Analyse an image from New inspection and its detections arrive here.",
            ),
            unsafe_allow_html=True,
        )
        return

    st.text_input(
        "Reviewer name",
        key="reviewer_name",
        placeholder="Your name, recorded with every decision",
        help="Every review row stores this name, so a decision can always be traced back to a person.",
    )
    reviewer = _reviewer()
    if not reviewer:
        st.warning("Enter your name before reviewing: a decision without a name is not an audit trail.")

    labels = {
        row["id"]: f'{row["report_reference"]} - {row["created_at"]} ({row["detection_count"]} defects, {row["severity_level"]})'
        for row in records
    }
    choice = st.selectbox("Record", list(labels), format_func=lambda value: labels[value], key="review-record")
    record = database.get_inspection(choice)
    if record is None:
        st.error("That record could not be read.")
        return

    detections = record["detections"]
    reviews = database.detection_reviews_for(choice)
    confirmed = sum(1 for item in reviews.values() if item["status"] == "confirmed")
    rejected = sum(1 for item in reviews.values() if item["status"] == "rejected")
    corrected = sum(1 for item in reviews.values() if item["status"] == "corrected")

    contested = database.contested_subjects()
    contested_here = {
        row["subject_uid"] for row in contested
        if row["subject_uid"] in {detection.get("uid") for detection in detections}
    }

    metrics = st.columns(5)
    metrics[0].metric("Detections", len(detections))
    metrics[1].metric("Confirmed", confirmed)
    metrics[2].metric("Rejected", rejected)
    metrics[3].metric("Corrected", corrected)
    metrics[4].metric("Contested", len(contested_here), help="Two machines recorded different decisions for these")
    if contested_here:
        st.warning(
            f"**{len(contested_here)} detection(s) on this record are contested.** Two machines recorded different "
            f"decisions for them, so they are left out of the training export until somebody resolves them on the "
            f"Backup and sync page. A contested decision is not a label."
        )

    st.markdown("##### What the model reported")
    st.dataframe(
        [
            {
                "id": item["id"],
                "class": item["class_code"],
                "confidence": round(float(item["confidence"]), 3),
                "box x1": round(float(item["x1"]), 3),
                "y1": round(float(item["y1"]), 3),
                "x2": round(float(item["x2"]), 3),
                "y2": round(float(item["y2"]), 3),
                "review": (reviews.get(int(item["id"])) or {}).get("status", "not reviewed"),
                "reviewed class": (reviews.get(int(item["id"])) or {}).get("class_code") or "",
            }
            for item in detections
        ],
        width="stretch",
        hide_index=True,
    )

    st.markdown("##### Record a decision")
    st.caption(
        "The model's own row is never changed. Your decision is stored beside it, and every decision adds a line to "
        "the audit trail below."
    )
    if not detections:
        st.info("This record has no detections to review.")
    else:
        with st.form("review-form"):
            detection_options = {int(item["id"]): f'#{item["id"]} {item["class_code"]} at {item["confidence"]:.2f}' for item in detections}
            detection_id = st.selectbox("Detection", list(detection_options), format_func=lambda value: detection_options[value])
            action = st.radio(
                "Decision",
                ["confirm", "reject", "correct class", "adjust box"],
                horizontal=True,
                help="Confirm keeps it, reject marks it as not a defect, correct class changes the label, adjust box moves the rectangle.",
            )
            new_class = st.selectbox("Correct class (only for 'correct class')", CLASS_CODES, index=0)
            st.caption("Box coordinates are fractions of the image, 0 to 1, as stored.")
            left, right = st.columns(2)
            x1 = left.number_input("x1", 0.0, 1.0, 0.10, 0.01, format="%.3f")
            y1 = right.number_input("y1", 0.0, 1.0, 0.10, 0.01, format="%.3f")
            x2 = left.number_input("x2", 0.0, 1.0, 0.30, 0.01, format="%.3f")
            y2 = right.number_input("y2", 0.0, 1.0, 0.30, 0.01, format="%.3f")
            note = st.text_input("Note (optional)")
            submitted = st.form_submit_button("Save decision", type="primary")

        if submitted:
            if not reviewer:
                st.error("Enter your name at the top of the page first.")
            else:
                try:
                    if action == "confirm":
                        database.review_detection(detection_id, "confirmed", reviewer, note=note)
                    elif action == "reject":
                        database.review_detection(detection_id, "rejected", reviewer, note=note)
                    elif action == "correct class":
                        database.review_detection(detection_id, "corrected", reviewer, class_code=new_class, note=note)
                    else:
                        if x2 <= x1 or y2 <= y1:
                            raise ValueError("The box needs x2 greater than x1 and y2 greater than y1.")
                        database.review_detection(
                            detection_id, "corrected", reviewer, box=(x1, y1, x2, y2), note=note
                        )
                except ValueError as exc:
                    st.error(str(exc))
                else:
                    st.session_state["review_flash"] = f"Decision saved for detection #{detection_id}."
                    st.rerun()

    if st.session_state.get("review_flash"):
        st.success(st.session_state.pop("review_flash"))

    st.markdown("##### Approve this record")
    st.caption("Approval records that a person has looked at the whole record, not just single detections.")
    if st.button("Mark this record as reviewed", disabled=not reviewer):
        database.approve_record(choice, reviewer)
        st.success("Record marked as reviewed.")
        st.rerun()

    st.markdown("##### Confirm a repair")
    st.caption(
        "This is the only way a defect becomes repaired. The model not detecting something is not evidence that "
        "anybody fixed it, so the claim needs a person's name against it."
    )
    location_key = record.get("location_key") or ""
    open_defects = [
        row for row in database.open_defects(limit=200) if row["location_key"] == location_key
    ]
    if not open_defects:
        st.info("No open defects registered at this record's road.")
    else:
        defect_labels = {
            row["id"]: f'{row["class_code"]} at {row["location_display"] or row["location_key"]} '
                       f'(first seen {row["first_seen_at"]}, {row["status"]})'
            for row in open_defects
        }
        defect_id = st.selectbox(
            "Open defect", list(defect_labels), format_func=lambda value: defect_labels[value], key="repair-defect"
        )
        repair_note = st.text_input("What was done", key="repair-note", placeholder="crew filled it on 12 Dec")
        repair_evidence = st.text_input(
            "Evidence",
            key="repair-evidence",
            placeholder="photo of the repaired surface, or the crew report reference",
            help="A confirmed repair needs evidence. A date passing, or the model not seeing the defect, is not one.",
        )
        if st.button(
            "Confirm this defect as repaired",
            disabled=not reviewer or not repair_note.strip() or not repair_evidence.strip(),
        ):
            try:
                database.confirm_repair(defect_id, reviewer, repair_note, repair_evidence)
            except ValueError as error:
                st.error(str(error))
            else:
                st.success("Repair recorded against your name, with its evidence.")
                st.rerun()
        if not repair_note.strip() or not repair_evidence.strip():
            st.caption("The button stays disabled until there is both a note and a piece of evidence.")

    st.markdown("##### Audit trail")
    trail = database.reviews_for(choice)
    if trail:
        st.dataframe(
            [
                {
                    "when": row["created_at"],
                    "reviewer": row["reviewer"],
                    "action": row["action"],
                    "detection": row["detection_id"] or "",
                    "note": row["note"] or "",
                }
                for row in trail
            ],
            width="stretch",
            hide_index=True,
        )
        st.caption(
            "This trail is append-only. It is what makes a review defensible later, and it is why the model's own "
            "rows are never edited in place."
        )
    else:
        st.info("No decisions recorded for this record yet.")
