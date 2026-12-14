"""The backup and sync page: copies, a restore that asks twice, and moving records.

Why it exists: `app/backup.py` and `app/sync.py` are useful only if a person can
reach them. This page is that surface. It is deliberately the plainest page in the
application, because everything on it is about not losing data.

Three rules the page keeps:

* **A destructive action asks for the word, not for a click.** Restoring replaces
  the live database, so it needs the word RESTORE typed into a box. A mis-click on a
  laptop trackpad must not be able to do it.
* **The page never says a copy is good without opening it.** "Verify" runs the same
  check a restore runs.
* **An import is previewed before it is applied.** The dry run reports what would be
  added, what is already there and what would be rejected, and nothing is written
  until the person presses the second button.
"""

from __future__ import annotations

import os
from pathlib import Path

import pandas as pd
import streamlit as st

from app import backup, database, defects, privacy, sync, sync_report, ui

# How many copies the page lists before putting the rest behind an expander. A migration
# can leave a run of identical copies, and a table of them hides the one being looked for.
RECENT_COPIES = 5
from app import config
from app.config import DB_PATH


def _human_size(byte_count: int) -> str:
    size = float(byte_count)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024
    return f"{size:.1f} GB"


def _database_facts(db_path: Path) -> dict:
    facts = {"path": str(db_path), "exists": db_path.is_file()}
    facts["bytes"] = db_path.stat().st_size if facts["exists"] else 0
    if facts["exists"]:
        totals = database.summary(db_path=db_path)
        facts["inspections"] = totals.get("inspections", 0)
        facts["detections"] = totals.get("detections", 0)
        facts["open_defects"] = len(database.open_defects(limit=1000, db_path=db_path))
    else:
        facts.update({"inspections": 0, "detections": 0, "open_defects": 0})
    return facts


def render() -> None:
    ui.header(st, "Backup and sync", "Copies of the database, and what moves between machines.")

    st.caption(
        "The records are the only thing in this project that cannot be rebuilt from code. "
        "A copy is taken with SQLite's own backup API, so it is consistent even while the "
        "application is running, and every copy is opened and counted before it is trusted."
    )
    st.caption(config.store_lifetime_note())

    db_path = Path(DB_PATH)
    facts = _database_facts(db_path)

    st.markdown("#### Where the records live")
    left, middle, right, last = st.columns(4)
    left.metric("Inspections", facts["inspections"])
    middle.metric("Detections", facts["detections"])
    right.metric("Open defects", facts["open_defects"])
    last.metric("Database size", _human_size(facts["bytes"]))
    st.caption(f"File: `{facts['path']}`" + ("" if facts["exists"] else " (not created yet)"))

    st.divider()

    # -- take a copy -------------------------------------------------------
    st.markdown("#### Back up now")
    st.caption(f"Copies are written to `{backup.DEFAULT_BACKUP_DIR}` and named with the UTC time.")
    if st.button("Take a backup", type="primary", key="backup-now"):
        try:
            result = backup.backup_database(db_path)
        except backup.BackupError as error:
            st.error(str(error))
        else:
            st.success(
                f"Copy written and verified: {Path(result['path']).name} "
                f"({_human_size(result['bytes'])}), holding {result['counts'].get('inspections', 0)} inspection(s)."
            )

    # -- the copies that exist --------------------------------------------
    st.markdown("#### Copies on this machine")
    copies = backup.list_backups()
    if not copies:
        st.info("No copies yet. A copy is also taken automatically before any change to the database structure.")
    else:
        def _copy_table(entries: list[dict]) -> None:
            st.dataframe(
                pd.DataFrame(
                    [
                        {
                            "Copy": entry["name"],
                            "Written (UTC)": entry["modified_at"],
                            "Size": _human_size(entry["bytes"]),
                        }
                        for entry in entries
                    ]
                ),
                hide_index=True,
                width="stretch",
            )

        newest = copies[:RECENT_COPIES]
        st.caption(
            f"{len(copies)} copy(ies) exist. The newest {len(newest)} are below, because a wall of identical "
            f"migration copies hides the one you are looking for; the rest are behind the expander."
        )
        _copy_table(newest)
        if len(copies) > len(newest):
            with st.expander(f"Show all {len(copies)} copies"):
                _copy_table(copies)

        chosen = st.selectbox("Choose a copy", [entry["name"] for entry in copies], key="backup-chosen")
        chosen_path = next(entry["path"] for entry in copies if entry["name"] == chosen)

        verify_col, download_col = st.columns(2)
        with verify_col:
            if st.button("Check this copy", key="backup-verify"):
                try:
                    report = backup.verify_backup(chosen_path)
                except backup.BackupError as error:
                    st.error(str(error))
                else:
                    st.success(
                        f"This copy is readable: integrity {report['integrity']}, "
                        f"{report['counts'].get('inspections', 0)} inspection(s), "
                        f"{report['counts'].get('detections', 0)} detection(s)."
                    )
        with download_col:
            st.download_button(
                "Download this copy",
                data=Path(chosen_path).read_bytes(),
                file_name=chosen,
                mime="application/octet-stream",
                key="backup-download",
                help="Take it off this machine. A backup that only exists on the laptop that failed is not a backup.",
            )

        # -- restore -------------------------------------------------------
        st.markdown("#### Restore from a copy")
        st.warning(
            "Restoring **replaces** the live database with the chosen copy. The current database is copied first, "
            "so the restore can itself be undone, but any record added after the copy was taken will not be in the "
            "restored database."
        )
        confirmation = st.text_input(
            "Type RESTORE to confirm",
            key="backup-restore-word",
            placeholder="RESTORE",
            help="A typed word, not a click: this is the one action on the site that overwrites records.",
        )
        if st.button("Restore this copy", key="backup-restore", disabled=confirmation.strip().upper() != "RESTORE"):
            try:
                result = backup.restore_database(chosen_path, db_path, confirm=True)
            except backup.BackupError as error:
                st.error(str(error))
            else:
                st.success(
                    f"Restored {result['counts'].get('inspections', 0)} inspection(s) from {Path(chosen_path).name}. "
                    f"The database it replaced was kept at {Path(result['previous_copy']).name if result['previous_copy'] else 'nowhere'}."
                )
                st.rerun()

    # -- retention ---------------------------------------------------------
    st.markdown("#### How many copies to keep")
    keep_col, prune_col = st.columns([1, 2])
    with keep_col:
        keep = st.number_input("Keep", min_value=1, max_value=200, value=backup.KEEP_BACKUPS, step=1, key="backup-keep")
    with prune_col:
        st.caption(
            f"{len(copies)} copy(ies) exist. Pruning removes the oldest beyond the number kept and never removes the "
            "newest one."
        )
        if st.button("Remove older copies", key="backup-prune", disabled=len(copies) <= keep):
            removed = backup.prune(int(keep))
            st.success(f"Removed {len(removed)} old copy(ies).")

    # -- stored photos -----------------------------------------------------
    st.markdown("#### Stored photos and their lifetime")
    policy = privacy.retention_policy()
    plan = privacy.plan_image_retention()
    photo_col, action_col = st.columns([1, 2])
    with photo_col:
        days = st.number_input(
            "Delete photos older than (days)",
            min_value=1,
            max_value=3650,
            value=int(policy["stored_photos_days"]),
            step=30,
            key="retention-days",
        )
    with action_col:
        st.caption(
            f"{plan['count']} stored photo(s) are older than {policy['stored_photos_days']} days. Deleting a photo keeps "
            "its record: the classes, confidences, severity, position and time stay, and only the picture goes. "
            "Backups are not touched, and an export you already made is yours. `docs/PRIVACY.md` is the written policy."
        )
        if st.button("Delete those photos", key="retention-apply", disabled=plan["count"] == 0):
            result = privacy.apply_image_retention(int(days))
            st.success(f"Deleted {result['deleted']} stored photo(s). Every record was kept.")

    st.divider()

    # -- move records between machines ------------------------------------
    st.markdown("#### Move records to another machine")
    st.caption(
        "A bundle is a JSON file of records with their detections and tracked defects, the review trail and every "
        "decision, the defect register with its visits and history, alerts with theirs, surveys, roads and segments. "
        "It is how a laptop that worked offline reaches the main database. An import never overwrites: a record that "
        "is already here with the same content is skipped, and one that differs becomes a **conflict** for a person "
        "to resolve. A record deleted here is not brought back by an older bundle."
    )

    export_col, import_col = st.columns(2)

    with export_col:
        st.markdown("**Export from this database**")
        include_images = st.checkbox(
            "Include stored images",
            value=False,
            key="sync-include-images",
            help="Large. Most records do not keep their image.",
        )
        if st.button("Build a bundle", key="sync-export"):
            bundle = sync.export_bundle(include_images=include_images)
            st.session_state["sync_bundle"] = sync.bundle_to_bytes(bundle)
            st.session_state["sync_bundle_count"] = bundle["record_count"]

        if st.session_state.get("sync_bundle"):
            st.download_button(
                f"Download {st.session_state.get('sync_bundle_count', 0)} record(s)",
                data=st.session_state["sync_bundle"],
                file_name=f"road-inspection-bundle-{facts['inspections']}.json",
                mime="application/json",
                key="sync-download",
            )

    with import_col:
        st.markdown("**Import into this database**")
        # The result of an import is kept for the run after it: the import reruns the page,
        # and a message set in the same run as a rerun is thrown away before anyone reads it.
        finished = st.session_state.pop("sync_result", None)
        if finished:
            st.success(
                f"Imported {finished['added']} record(s); {finished['already_present']} were already here; "
                f"{finished['conflicts']} conflict(s) recorded; {finished['suppressed']} suppressed as deleted; "
                f"{finished['rejected']} rejected."
            )
            for reason in finished["reasons"][:5]:
                st.caption(f"- {reason}")
        uploaded = st.file_uploader("Bundle", type=["json"], key="sync-upload", accept_multiple_files=False)
        if uploaded is not None:
            payload = uploaded.getvalue()
            if st.button("Check this bundle", key="sync-preview"):
                try:
                    preview = sync.import_bundle(payload, dry_run=True)
                except sync.SyncError as error:
                    st.error(str(error))
                else:
                    st.session_state["sync_preview"] = preview
                    st.session_state["sync_payload"] = payload
                    st.info(
                        f"Would add {preview['added']} record(s); {preview['already_present']} already present; "
                        f"{preview['conflicts']} conflict(s); {preview['suppressed']} suppressed as deleted; "
                        f"{preview['rejected']} rejected."
                    )
                    for reason in preview["reasons"][:5]:
                        st.caption(f"- {reason}")

            preview = st.session_state.get("sync_preview")
            if preview and st.session_state.get("sync_payload"):
                label = f"Import {preview['added']} record(s)" if preview["added"] else "Nothing new to import"
                if st.button(label, key="sync-import", type="primary", disabled=preview["added"] == 0):
                    try:
                        result = sync.import_bundle(st.session_state["sync_payload"])
                    except sync.SyncError as error:
                        st.error(str(error))
                    else:
                        st.session_state["sync_result"] = result
                        st.session_state.pop("sync_preview", None)
                        st.session_state.pop("sync_payload", None)
                        st.rerun()

    st.caption(
        "The link from a repaired defect to the inspection that resolved it does not travel: it is a row id on the "
        "machine that made it. `docs/SYNC_DESIGN.md` has the merge rules in full."
    )

    _sync_history()
    _conflicts()


def _sync_history() -> None:
    """Who this machine has synced with, and what each import did."""
    st.divider()
    st.markdown("#### This machine, and the machines it has synced with")
    st.caption(
        "Each device is identified by a random id made when the application first ran, not by its name or its user: "
        "two laptops in the same office are two ids. Nothing here decides anything - the sequence is only an order "
        "of arrival that does not depend on anyone's clock."
    )
    peers = database.sync_peers()
    if peers:
        st.dataframe(
            [
                {
                    "device": (row["peer_device_id"] or "")[:12],
                    "last sequence": row["last_seq"],
                    "last bundle": row["last_bundle_at"],
                }
                for row in peers
            ],
            width="stretch",
            hide_index=True,
        )
    else:
        st.info("No bundle has been imported on this machine yet.")

    runs = database.sync_runs(limit=20)
    if runs:
        st.markdown("##### Import history")
        st.dataframe(
            [
                {
                    "when": row["created_at"],
                    "from device": (row["device_id"] or "")[:12],
                    "bundle made": row["bundle_created_at"],
                    "added": row["added"],
                    "already here": row["identical"],
                    "conflicts": row["conflicts"],
                    "suppressed": row["suppressed"],
                    "rejected": row["rejected"],
                }
                for row in runs
            ],
            width="stretch",
            hide_index=True,
        )


def _conflicts() -> None:
    """The disagreements, both versions side by side, and the decision."""
    st.divider()
    st.markdown("#### Conflicts between machines")
    summary = sync_report.contested_summary()
    rows = sync_report.conflict_rows()
    if not rows:
        st.info("No unresolved conflicts. Nothing is waiting for a decision on this machine.")
        return
    st.warning(
        f"**{len(rows)} conflict(s) waiting.** A conflict is not an error: two machines hold different versions of "
        f"one fact, and nothing has been overwritten. The record keeps what this machine has until somebody decides. "
        f"Contested detections stay out of the training export, because a contested decision is not a label."
    )
    if summary["by_table"]:
        st.caption("Contested subjects: " + ", ".join(f"{name} {count}" for name, count in summary["by_table"].items()))

    labels = {row["id"]: f'#{row["id"]} {row["kind"]} - {row["subject"]}' for row in rows}
    chosen_id = st.selectbox("Conflict", list(labels), format_func=lambda key: labels[key], key="conflict-choice")
    chosen = next(row for row in rows if row["id"] == chosen_id)

    st.caption(f'Detected {chosen["detected_at"]} from device {chosen["device"]}. Differing fields: '
               + (", ".join(chosen["differing"]) if chosen["differing"] else "none recorded"))
    st.dataframe(sync_report.side_by_side(chosen), width="stretch", hide_index=True)

    resolver = (st.session_state.get("conflict-resolver") or "").strip()
    st.text_input("Your name", key="conflict-resolver", help="Recorded with the decision. A resolution without a name is refused.")
    note = st.text_input("What did you check, and what is true?", key="conflict-note")

    left, right = st.columns(2)
    if chosen["kind"] == "defect_identity":
        st.caption(
            "This is a proposal, not a disagreement: two machines each named a defect, and their anchors are close "
            "enough that they might be one pothole. Merging is a person's decision and is recorded as one."
        )
        keep = st.selectbox(
            "Keep which defect",
            ["the older one (this machine's)", "the newer one (the other machine's)"],
            key="conflict-keep",
        )
        with left:
            if st.button("They are one defect - merge", key="conflict-merge", type="primary"):
                first, second = chosen["local"].get("defect_uid"), chosen["incoming"].get("defect_uid")
                keep_uid = first if keep.startswith("the older") else second
                merge_uid = second if keep.startswith("the older") else first
                try:
                    with database.connect() as connection:
                        keep_id = connection.execute(
                            "SELECT id FROM defect_register WHERE defect_uid = ?", (keep_uid,)
                        ).fetchone()["id"]
                        merge_id = connection.execute(
                            "SELECT id FROM defect_register WHERE defect_uid = ?", (merge_uid,)
                        ).fetchone()["id"]
                    defects.merge_defects(keep_id, merge_id, resolver, note)
                except (ValueError, TypeError) as error:
                    st.error(str(error))
                else:
                    database.resolve_conflict(chosen_id, resolver, "same defect", note)
                    st.success(f"Merged defect {merge_uid[:8]} into {keep_uid[:8]}. Both rows keep their history.")
                    st.rerun()
        with right:
            if st.button("They are different defects", key="conflict-distinct"):
                if database.resolve_conflict(chosen_id, resolver, "different defects", note):
                    st.success("Recorded as two defects. Neither is contested by this proposal.")
                    st.rerun()
                else:
                    st.error("A resolution needs a name and a note.")
        return

    with left:
        if st.button("Keep this machine's version", key="conflict-keep-local", type="primary"):
            if database.resolve_conflict(chosen_id, resolver, "kept this machine's version", note):
                st.success("Kept. The other version stays in the conflict record.")
                st.rerun()
            else:
                st.error("A resolution needs a name and a note.")
    with right:
        if st.button("Take the other machine's version", key="conflict-take-incoming"):
            if not note.strip():
                st.error("Say what you checked: taking the other version changes a stored record.")
            elif database.resolve_conflict(chosen_id, resolver, "took the other machine's version", note):
                st.success("Recorded. The stored record still holds this machine's version; the decision says which "
                           "one is true.")
                st.rerun()
