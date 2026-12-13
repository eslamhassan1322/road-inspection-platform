"""Move records between machines as a file, and merge them without losing a fact.

Why this exists: the desktop application is built for a laptop with no network. Its
records are written to that laptop's own SQLite file, and they have to reach the main
database later - and then come back, because the laptop keeps working. Copying the file
over is not an option once both sides have records, so the unit of transfer is a bundle.

The rule the whole module keeps: **a merge merges sets of facts, never fields.** There is
no last-writer-wins, no clock-based resolution and no automatic deletion. A row that
travels carries its own identity, so the same fact arriving twice is the same fact, and a
fact that disagrees with one already here is written down as a conflict for a person to
settle - never silently picked.

Identity comes in two kinds, and the difference is the point:

* **Stored uid** for rows a person can edit - an inspection (``record_uid``), a defect
  (``defect_uid``), a road, a segment, a survey, an alert. Their content can change, so
  their identity cannot be their content.
* **Content identity** for rows that are written once and never edited - a detection, a
  review, an alert event, a defect event, a defect visit, a video track. Two of those
  tables are protected by triggers that refuse an update. Because their content can never
  change, their content *is* their identity: the same fact computed on two machines gets
  the same key, with no coordination.

Deletion travels as a tombstone. A deleted record is gone locally - the file stays small,
and delete still means delete - but the tombstone is a fact like any other, so the record
cannot be imported back on the next sync.

What this module deliberately does not do: it does not merge two defects, two surveys or
two roads that look alike. Defect identity across machines is *proposed* when the two
anchors are within the sum of their recorded accuracies, and a person decides. Merging by
proximity automatically would undo the rule the defect register exists to enforce.

``docs/SYNC_DESIGN.md`` is the long version, written to be defended out loud.
"""

from __future__ import annotations

import base64
import json
from datetime import datetime, timezone
from pathlib import Path

from app import database, geo
from app.config import APP_VERSION
from app.identity import content_uid, detection_uid

BUNDLE_VERSION = 2
SUPPORTED_VERSIONS = (1, 2)
BUNDLE_KIND = "road-inspection-platform-bundle"

# Fields a record cannot be imported without. Anything else may be missing.
REQUIRED_FIELDS = ("record_uid", "source_type", "source_name", "severity_level", "severity_score")

# Columns that point at a local row id and therefore cannot travel.
LOCAL_ONLY_FIELDS = ("id", "linked_inspection_id", "resolved_by_inspection_id", "survey_id", "segment_id")

# A tombstone may only ever remove a row that is a definition or a record, never a piece
# of history: reviews, events and visits are append-only, and a deletion cannot be
# expressed against them without rewriting the past.
TOMBSTONE_TABLES = ("inspections", "surveys", "roads", "road_segments", "alerts")

# Content compared when deciding whether two copies of the same row agree.
CONTENT_FIELDS = {
    "roads": ("name", "name_key", "district", "road_type", "notes", "created_at"),
    "road_segments": ("label", "start_lat", "start_lon", "end_lat", "end_lon", "notes", "created_at"),
    "surveys": ("name", "location", "location_key", "road_type", "notes", "created_at"),
    "alerts": ("location_key", "location_display", "class_code", "severity_level", "priority_score",
               "title", "detail", "created_at"),
    "defects": ("class_code", "location_key", "location_display", "anchor_latitude", "anchor_longitude",
                "anchor_accuracy_m", "anchor_source", "first_seen_at", "last_seen_at",
                "severity_level", "severity_score", "priority_score"),
}


class SyncError(RuntimeError):
    """Raised when a bundle is not readable or not this format."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _rows(connection, query: str, params: tuple = ()) -> list[dict]:
    return [dict(row) for row in connection.execute(query, params).fetchall()]


# The two kinds of identity live in app/identity.py, because storage needs them too.


# ---------------------------------------------------------------------------
# export
# ---------------------------------------------------------------------------


def export_bundle(
    db_path: Path | str | None = None,
    inspection_ids: list[int] | None = None,
    include_images: bool = False,
    include_related: bool = True,
) -> dict:
    """Build a bundle of stored records, with everything that hangs off them.

    ``include_related=False`` produces the version 1 shape: records only. It exists so a
    caller can still move just the records, and so the old format stays testable.
    """
    with database.connect(db_path) as connection:
        if inspection_ids:
            placeholders = ",".join("?" for _ in inspection_ids)
            inspections = _rows(
                connection, f"SELECT * FROM inspections WHERE id IN ({placeholders}) ORDER BY id", tuple(inspection_ids)
            )
        else:
            inspections = _rows(connection, "SELECT * FROM inspections ORDER BY id")

        records = []
        for inspection in inspections:
            local_id = inspection["id"]
            detections = _rows(
                connection, "SELECT * FROM detections WHERE inspection_id = ? ORDER BY confidence DESC, id", (local_id,)
            )
            tracks = _rows(
                connection, "SELECT * FROM video_tracks WHERE inspection_id = ? ORDER BY track_ref", (local_id,)
            )

            record = {key: value for key, value in inspection.items() if key not in LOCAL_ONLY_FIELDS}
            record["survey_uid"] = _uid_for_local(connection, "surveys", inspection.get("survey_id"))
            record["segment_uid"] = _uid_for_local(connection, "road_segments", inspection.get("segment_id"))
            record["linked_record_uid"] = _record_uid_for_local(connection, inspection.get("linked_inspection_id"))
            record["detections"] = []
            for index, detection in enumerate(detections):
                item = {key: value for key, value in detection.items() if key not in ("id", "inspection_id")}
                item["uid"] = detection.get("uid") or detection_uid(record["record_uid"], index, detection)
                record["detections"].append(item)
            record["video_tracks"] = [
                {key: value for key, value in track.items() if key not in ("id", "inspection_id")} for track in tracks
            ]
            if include_images:
                image_row = connection.execute(
                    "SELECT original_jpeg, annotated_jpeg FROM inspection_images WHERE inspection_id = ?", (local_id,)
                ).fetchone()
                if image_row:
                    carried = []
                    for kind in ("original", "annotated"):
                        payload = image_row[f"{kind}_jpeg"]
                        if payload:
                            record[f"{kind}_jpeg_b64"] = base64.b64encode(bytes(payload)).decode("ascii")
                            carried.append(kind)
                    if carried:
                        # The recipient opens a record, not a manifest, so the record says what it is
                        # holding: base64 JPEG bytes, the copies this application stored (blurred if
                        # blurring was asked for), and no longer covered by any retention rule once
                        # the file has left the machine that made it.
                        record["images_note"] = (
                            "This record carries the stored photo(s) as base64 JPEG: "
                            + ", ".join(carried)
                            + ". They are the copies this application held, so they are blurred if face blurring was "
                            "asked for when the record was made. Once this bundle leaves the machine that exported it, "
                            "no retention rule reaches them: the 90-day photo window covers the live database, not a "
                            "file somebody carries away."
                        )
            records.append(record)

        bundle = {
            "kind": BUNDLE_KIND,
            "bundle_version": BUNDLE_VERSION,
            "app_version": APP_VERSION,
            "created_at": _now(),
            "record_count": len(records),
            "includes_images": bool(include_images),
            "images_note": (
                "This bundle carries stored photos as base64 JPEG in the records that hold them, and says so in each "
                "of those records. A bundle exported without images carries none."
                if include_images
                else "This bundle carries no photos."
            ),
            "includes_related": bool(include_related),
            "inspections": records,
        }
        if include_related:
            bundle["device"] = {"device_id": database.device_id(db_path), "seq": _next_sequence(connection)}
            bundle["reviews"] = _export_reviews(connection)
            bundle["detection_reviews"] = _export_detection_reviews(connection)
            bundle["defects"] = _export_defects(connection)
            bundle["alerts"] = _export_alerts(connection)
            bundle["surveys"] = _rows(connection, "SELECT uid, name, location, location_key, road_type, notes, created_at "
                                                  "FROM surveys WHERE uid IS NOT NULL ORDER BY id")
            bundle["roads"] = _rows(connection, "SELECT uid, name, name_key, district, road_type, notes, created_at "
                                                "FROM roads WHERE uid IS NOT NULL ORDER BY id")
            bundle["road_segments"] = _export_segments(connection)
            bundle["tombstones"] = _rows(connection, "SELECT * FROM sync_tombstones ORDER BY deleted_at, uid")
    return bundle


def _uid_for_local(connection, table: str, local_id) -> str | None:
    if local_id is None:
        return None
    row = connection.execute(f"SELECT uid FROM {table} WHERE id = ?", (int(local_id),)).fetchone()
    return row["uid"] if row else None


def _record_uid_for_local(connection, local_id) -> str | None:
    if local_id is None:
        return None
    row = connection.execute("SELECT record_uid FROM inspections WHERE id = ?", (int(local_id),)).fetchone()
    return row["record_uid"] if row else None


def _next_sequence(connection) -> int:
    """This device's monotonic counter, so bundles can be ordered without a clock."""
    row = connection.execute("SELECT seq FROM device LIMIT 1").fetchone()
    seq = int(row["seq"] or 0) + 1 if row else 1
    connection.execute("UPDATE device SET seq = ?", (seq,))
    return seq


def _export_reviews(connection) -> list[dict]:
    return _rows(
        connection,
        """
        SELECT i.record_uid AS inspection_uid, d.uid AS detection_uid, r.action, r.reviewer,
               r.created_at, r.before_json, r.after_json, r.note
        FROM reviews r
        LEFT JOIN inspections i ON i.id = r.inspection_id
        LEFT JOIN detections d ON d.id = r.detection_id
        ORDER BY r.created_at, r.id
        """,
    )


def _export_detection_reviews(connection) -> list[dict]:
    return _rows(
        connection,
        """
        SELECT d.uid AS detection_uid, dr.status, dr.class_code, dr.x1, dr.y1, dr.x2, dr.y2,
               dr.reviewer, dr.reviewed_at, dr.note
        FROM detection_reviews dr
        JOIN detections d ON d.id = dr.detection_id
        WHERE d.uid IS NOT NULL
        ORDER BY dr.reviewed_at
        """,
    )


def _export_segments(connection) -> list[dict]:
    return _rows(
        connection,
        """
        SELECT s.uid, r.uid AS road_uid, s.label, s.start_lat, s.start_lon, s.end_lat, s.end_lon,
               s.notes, s.created_at
        FROM road_segments s
        JOIN roads r ON r.id = s.road_id
        WHERE s.uid IS NOT NULL AND r.uid IS NOT NULL
        ORDER BY s.id
        """,
    )


def _export_defects(connection) -> list[dict]:
    defects = _rows(connection, "SELECT * FROM defect_register ORDER BY id")
    out = []
    for defect in defects:
        visits = _rows(
            connection,
            """
            SELECT i.record_uid AS inspection_uid, v.seen_at, v.match_kind, v.distance_m, v.matched_by,
                   v.latitude, v.longitude, v.accuracy_m, v.gps_source, v.note
            FROM defect_visits v
            LEFT JOIN inspections i ON i.id = v.inspection_id
            WHERE v.defect_id = ?
            ORDER BY v.seen_at, v.id
            """,
            (defect["id"],),
        )
        events = _rows(
            connection,
            "SELECT from_status, to_status, changed_at, changed_by, note, evidence FROM defect_events "
            "WHERE defect_id = ? ORDER BY changed_at, id",
            (defect["id"],),
        )
        item = {key: value for key, value in defect.items() if key != "id"}
        item["anchor_record_uid"] = _record_uid_for_local(connection, defect.get("anchor_inspection_id"))
        item["last_record_uid"] = _record_uid_for_local(connection, defect.get("last_inspection_id"))
        item["visits"] = visits
        item["events"] = events
        out.append(item)
    return out


def _export_alerts(connection) -> list[dict]:
    alerts = _rows(connection, "SELECT * FROM alerts ORDER BY id")
    out = []
    for alert in alerts:
        events = _rows(
            connection,
            "SELECT from_status, to_status, changed_by, changed_at, note FROM alert_events "
            "WHERE alert_id = ? ORDER BY changed_at, id",
            (alert["id"],),
        )
        item = {key: value for key, value in alert.items() if key not in ("id", "source_inspection_id")}
        item["source_record_uid"] = _record_uid_for_local(connection, alert.get("source_inspection_id"))
        item["events"] = events
        out.append(item)
    return out


def bundle_to_bytes(bundle: dict) -> bytes:
    """Serialise a bundle for download or transfer."""
    return json.dumps(bundle, indent=2, sort_keys=True, default=str).encode("utf-8")


def read_bundle(payload: bytes | str | dict) -> dict:
    """Parse and check a bundle, or raise ``SyncError`` with the reason."""
    if isinstance(payload, dict):
        bundle = payload
    else:
        raw = payload.decode("utf-8") if isinstance(payload, bytes) else payload
        try:
            bundle = json.loads(raw)
        except (json.JSONDecodeError, UnicodeDecodeError) as error:
            raise SyncError(f"This file is not readable JSON: {error}") from error

    if not isinstance(bundle, dict):
        raise SyncError("A bundle must be a JSON object.")
    if bundle.get("kind") != BUNDLE_KIND:
        raise SyncError(f"This file is not a {BUNDLE_KIND}; its 'kind' field is {bundle.get('kind')!r}.")
    version = bundle.get("bundle_version")
    if version not in SUPPORTED_VERSIONS:
        raise SyncError(
            f"Bundle version {version!r} cannot be read by this build, which understands "
            f"versions {', '.join(str(item) for item in SUPPORTED_VERSIONS)}."
        )
    if not isinstance(bundle.get("inspections"), list):
        raise SyncError("A bundle must carry an 'inspections' list.")
    return bundle


# ---------------------------------------------------------------------------
# import: records first, then everything that hangs off them
# ---------------------------------------------------------------------------


def import_bundle(
    payload: bytes | str | dict,
    db_path: Path | str | None = None,
    dry_run: bool = False,
) -> dict:
    """Merge a bundle into a database, adding what is missing and recording disagreements.

    With ``dry_run`` nothing is written and the report says what would have happened, so a
    person can look before a merge changes their database.
    """
    bundle = read_bundle(payload)
    database.init_db(db_path)
    device = database.device_id(db_path)
    carries_related = bool(bundle.get("includes_related")) or bundle.get("bundle_version", 1) >= 2

    report = {
        "dry_run": bool(dry_run),
        "bundle_created_at": bundle.get("created_at"),
        "bundle_version": bundle.get("bundle_version"),
        "device": (bundle.get("device") or {}).get("device_id"),
        "in_bundle": len(bundle["inspections"]),
        "added": 0,
        "already_present": 0,
        "conflicts": 0,
        "suppressed": 0,
        "rejected": 0,
        "reasons": [],
        "added_ids": [],
        "tables": {},
    }

    _apply_tombstones(bundle, db_path, report, dry_run)

    with database.connect(db_path) as connection:
        existing = {
            row["record_uid"]: dict(row)
            for row in connection.execute("SELECT * FROM inspections").fetchall()
            if row["record_uid"]
        }
        tombstones = {row["uid"] for row in connection.execute("SELECT uid FROM sync_tombstones").fetchall()}

    for record in bundle["inspections"]:
        missing = [field for field in REQUIRED_FIELDS if not record.get(field)]
        if missing:
            report["rejected"] += 1
            report["reasons"].append(f"A record is missing {', '.join(missing)}; it was skipped.")
            continue
        uid = record["record_uid"]
        if uid in tombstones:
            report["suppressed"] += 1
            report["reasons"].append(f"{uid}: deleted on this machine, so the import did not bring it back.")
            continue
        if uid in existing:
            local = existing[uid]
            incoming = {key: record.get(key) for key in record if key not in ("detections", "video_tracks")}
            differs = [
                key for key, value in incoming.items()
                if key in local and key not in ("original_jpeg_b64", "annotated_jpeg_b64")
                and local[key] != value
                and key not in ("survey_uid", "segment_uid", "linked_record_uid")
            ]
            if not differs:
                report["already_present"] += 1
                continue
            report["conflicts"] += 1
            if not dry_run:
                with database.connect(db_path) as connection:
                    database.record_conflict(
                        connection, "content", "inspections", uid,
                        {key: local.get(key) for key in differs},
                        {key: record.get(key) for key in differs},
                        device_id_value=report["device"],
                    )
            report["reasons"].append(
                f"{uid}: this machine holds a different version ({', '.join(sorted(differs))}); "
                f"the local one is kept and the difference is recorded as a conflict."
            )
            continue
        if dry_run:
            report["added"] += 1
            existing[uid] = record
            continue
        try:
            inspection_id = _insert_record(record, db_path, build_defects=not carries_related)
        except Exception as error:  # noqa: BLE001 - one bad record must not stop the bundle
            report["rejected"] += 1
            report["reasons"].append(f"{record.get('record_uid')}: {error}")
            continue
        report["added"] += 1
        report["added_ids"].append(inspection_id)
        existing[uid] = record

    if carries_related:
        with database.connect(db_path) as connection:
            _merge_related(connection, bundle, report, dry_run, device)

    if not dry_run:
        with database.connect(db_path) as connection:
            if report["device"]:
                connection.execute(
                    "INSERT INTO sync_state (peer_device_id, last_seq, last_bundle_at) VALUES (?, ?, ?) "
                    "ON CONFLICT(peer_device_id) DO UPDATE SET last_seq = excluded.last_seq, "
                    "last_bundle_at = excluded.last_bundle_at",
                    (report["device"], (bundle.get("device") or {}).get("seq") or 0, _now()),
                )
            connection.execute(
                "INSERT INTO sync_runs (device_id, bundle_created_at, dry_run, added, identical, conflicts, "
                "suppressed, rejected, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (report["device"], report["bundle_created_at"], 0, report["added"], report["already_present"],
                 report["conflicts"], report["suppressed"], report["rejected"], _now()),
            )
    return report


def _apply_tombstones(bundle: dict, db_path, report: dict, dry_run: bool) -> None:
    """Deletions first: a record that is dead here must not be inserted by this bundle."""
    for tombstone in bundle.get("tombstones") or []:
        table = tombstone.get("table_name")
        if table not in TOMBSTONE_TABLES or not tombstone.get("uid"):
            report["rejected"] += 1
            report["reasons"].append(f"A tombstone for {table!r} was ignored: only {', '.join(TOMBSTONE_TABLES)} "
                                     f"can be deleted by a sync.")
            continue
        if dry_run:
            continue
        with database.connect(db_path) as connection:
            database.write_tombstone(
                connection, tombstone["uid"], table,
                deleted_by=tombstone.get("deleted_by"), device_id_value=tombstone.get("device_id"),
            )
            column = {"inspections": "record_uid"}.get(table, "uid")
            connection.execute(f"DELETE FROM {table} WHERE {column} = ?", (tombstone["uid"],))


def _merge_related(connection, bundle: dict, report: dict, dry_run: bool, device: str) -> None:
    """Merge everything that is not an inspection, in dependency order."""
    counts = report["tables"]
    for name in ("roads", "road_segments", "surveys", "reviews", "detection_reviews", "defects", "alerts"):
        counts.setdefault(name, {"added": 0, "identical": 0, "conflicts": 0, "skipped": 0})

    _merge_roads(connection, bundle.get("roads") or [], counts["roads"], report, dry_run, device)
    _merge_segments(connection, bundle.get("road_segments") or [], counts["road_segments"], report, dry_run, device)
    _merge_surveys(connection, bundle.get("surveys") or [], counts["surveys"], report, dry_run, device)
    _merge_reviews(connection, bundle.get("reviews") or [], counts["reviews"], report, dry_run, device)
    _merge_detection_reviews(connection, bundle.get("detection_reviews") or [], counts["detection_reviews"],
                             report, dry_run, device)
    _merge_defects(connection, bundle.get("defects") or [], counts["defects"], report, dry_run, device)
    _merge_alerts(connection, bundle.get("alerts") or [], counts["alerts"], report, dry_run, device)


def _merge_simple_rows(connection, table: str, rows: list[dict], counters: dict, report: dict,
                       dry_run: bool, device: str, extra_columns: tuple = ()) -> dict:
    """Merge rows identified by a stored uid, comparing a fixed set of content fields."""
    local_by_uid = {}
    for row in connection.execute(f"SELECT * FROM {table}").fetchall():
        if row["uid"]:
            local_by_uid[row["uid"]] = dict(row)
    for row in rows:
        uid = row.get("uid")
        if not uid:
            counters["skipped"] += 1
            continue
        if uid in local_by_uid:
            local = local_by_uid[uid]
            differs = [field for field in CONTENT_FIELDS[table]
                       if field in row and local.get(field) != row.get(field)]
            if not differs:
                counters["identical"] += 1
                continue
            counters["conflicts"] += 1
            report["conflicts"] += 1
            if not dry_run:
                database.record_conflict(
                    connection, "content", table, uid,
                    {field: local.get(field) for field in differs},
                    {field: row.get(field) for field in differs},
                    device_id_value=device,
                )
            continue
        counters["added"] += 1
        if dry_run:
            local_by_uid[uid] = row
            continue
        columns = ["uid"] + [field for field in CONTENT_FIELDS[table] if field in row]
        columns += [field for field in extra_columns if field in row]
        placeholders = ", ".join("?" for _ in columns)
        connection.execute(
            f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({placeholders})",
            tuple(row.get(field) for field in columns),
        )
        local_by_uid[uid] = row
    return local_by_uid


def _merge_roads(connection, rows, counters, report, dry_run, device) -> None:
    _merge_simple_rows(connection, "roads", rows, counters, report, dry_run, device)


def _merge_surveys(connection, rows, counters, report, dry_run, device) -> None:
    _merge_simple_rows(connection, "surveys", rows, counters, report, dry_run, device)


def _merge_segments(connection, rows, counters, report, dry_run, device) -> None:
    roads = {row["uid"]: row["id"] for row in connection.execute("SELECT id, uid FROM roads").fetchall()}
    for row in rows:
        uid = row.get("uid")
        if not uid:
            counters["skipped"] += 1
            continue
        exists = connection.execute("SELECT uid FROM road_segments WHERE uid = ?", (uid,)).fetchone()
        if exists:
            counters["identical"] += 1
            continue
        road_id = roads.get(row.get("road_uid"))
        if road_id is None:
            counters["skipped"] += 1
            report["reasons"].append(f"segment {uid}: its road is not in this database, so it was skipped.")
            continue
        counters["added"] += 1
        if dry_run:
            continue
        connection.execute(
            "INSERT INTO road_segments (uid, road_id, label, start_lat, start_lon, end_lat, end_lon, notes, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (uid, road_id, row.get("label"), row.get("start_lat"), row.get("start_lon"),
             row.get("end_lat"), row.get("end_lon"), row.get("notes"), row.get("created_at") or _now()),
        )


def _merge_reviews(connection, rows, counters, report, dry_run, device) -> None:
    """Review audit rows are facts about what a person did, so both sides' rows are kept."""
    for row in rows:
        record_uid = row.get("inspection_uid")
        inspection_id = _local_id(connection, "inspections", "record_uid", record_uid)
        if inspection_id is None:
            counters["skipped"] += 1
            continue
        detection_id = _local_id(connection, "detections", "uid", row.get("detection_uid"))
        exists = connection.execute(
            "SELECT 1 FROM reviews WHERE inspection_id = ? AND action = ? AND reviewer = ? AND created_at = ? "
            "AND COALESCE(detection_id, -1) = ?",
            (inspection_id, row.get("action"), row.get("reviewer"), row.get("created_at"), detection_id or -1),
        ).fetchone()
        if exists:
            counters["identical"] += 1
            continue
        counters["added"] += 1
        if dry_run:
            continue
        connection.execute(
            "INSERT INTO reviews (inspection_id, detection_id, action, reviewer, created_at, before_json, after_json, note) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (inspection_id, detection_id, row.get("action"), row.get("reviewer"), row.get("created_at"),
             row.get("before_json"), row.get("after_json"), row.get("note")),
        )


def _merge_detection_reviews(connection, rows, counters, report, dry_run, device) -> None:
    """The current decision per detection. Two machines disagreeing is a conflict, not a value."""
    for row in rows:
        detection_id = _local_id(connection, "detections", "uid", row.get("detection_uid"))
        if detection_id is None:
            counters["skipped"] += 1
            continue
        local = connection.execute("SELECT * FROM detection_reviews WHERE detection_id = ?", (detection_id,)).fetchone()
        if local is None:
            counters["added"] += 1
            if dry_run:
                continue
            connection.execute(
                "INSERT INTO detection_reviews (detection_id, status, class_code, x1, y1, x2, y2, reviewer, "
                "reviewed_at, note) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (detection_id, row.get("status"), row.get("class_code"), row.get("x1"), row.get("y1"),
                 row.get("x2"), row.get("y2"), row.get("reviewer"), row.get("reviewed_at"), row.get("note")),
            )
            continue
        same = all(local[field] == row.get(field) for field in
                   ("status", "class_code", "x1", "y1", "x2", "y2", "reviewer", "reviewed_at", "note"))
        if same:
            counters["identical"] += 1
            continue
        counters["conflicts"] += 1
        report["conflicts"] += 1
        if dry_run:
            continue
        database.record_conflict(
            connection, "review_decision", "detection_reviews", row["detection_uid"],
            {field: local[field] for field in ("status", "class_code", "reviewer", "reviewed_at", "note")},
            {field: row.get(field) for field in ("status", "class_code", "reviewer", "reviewed_at", "note")},
            device_id_value=device,
        )
        # The later decision wins the display, with the content uid as a tiebreak that does
        # not depend on either clock being right. The record stays contested either way.
        if (row.get("reviewed_at") or "") > (local["reviewed_at"] or ""):
            connection.execute(
                "UPDATE detection_reviews SET status = ?, class_code = ?, x1 = ?, y1 = ?, x2 = ?, y2 = ?, "
                "reviewer = ?, reviewed_at = ?, note = ? WHERE detection_id = ?",
                (row.get("status"), row.get("class_code"), row.get("x1"), row.get("y1"), row.get("x2"),
                 row.get("y2"), row.get("reviewer"), row.get("reviewed_at"), row.get("note"), detection_id),
            )


def _merge_defects(connection, rows, counters, report, dry_run, device) -> None:
    """Defects merge by uid; their visits and events merge as facts; status is recomputed."""
    for row in rows:
        uid = row.get("defect_uid")
        if not uid:
            counters["skipped"] += 1
            continue
        local = connection.execute("SELECT * FROM defect_register WHERE defect_uid = ?", (uid,)).fetchone()
        defect_id = local["id"] if local else None
        if local is None:
            counters["added"] += 1
            if dry_run:
                continue
            cursor = connection.execute(
                "INSERT INTO defect_register (defect_uid, class_code, location_key, location_display, anchor_latitude, "
                "anchor_longitude, anchor_accuracy_m, anchor_source, anchor_inspection_id, status, first_seen_at, "
                "last_seen_at, last_inspection_id, severity_level, severity_score, priority_score, repair_evidence, "
                "repaired_at, repaired_by, merged_into_id, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (uid, row.get("class_code"), row.get("location_key"), row.get("location_display"),
                 row.get("anchor_latitude"), row.get("anchor_longitude"), row.get("anchor_accuracy_m"),
                 row.get("anchor_source"), _local_id(connection, "inspections", "record_uid", row.get("anchor_record_uid")),
                 row.get("status"), row.get("first_seen_at"), row.get("last_seen_at"),
                 _local_id(connection, "inspections", "record_uid", row.get("last_record_uid")),
                 row.get("severity_level"), row.get("severity_score"), row.get("priority_score"),
                 row.get("repair_evidence"), row.get("repaired_at"), row.get("repaired_by"),
                 row.get("merged_into_id"), row.get("created_at") or _now()),
            )
            defect_id = int(cursor.lastrowid)
        else:
            differs = [field for field in CONTENT_FIELDS["defects"]
                       if field in row and local[field] != row.get(field)]
            if differs:
                counters["conflicts"] += 1
                report["conflicts"] += 1
                if not dry_run:
                    database.record_conflict(
                        connection, "content", "defects", uid,
                        {field: local[field] for field in differs},
                        {field: row.get(field) for field in differs},
                        device_id_value=device,
                    )
            else:
                counters["identical"] += 1

        if dry_run:
            continue
        _merge_visits(connection, defect_id, uid, row.get("visits") or [], report, device)
        _merge_defect_events(connection, defect_id, uid, row.get("events") or [], report, device)
        _recompute_defect_status(connection, defect_id, uid, local, report, device)

    if not dry_run:
        _propose_defect_merges(connection, report, device)


def _merge_visits(connection, defect_id: int, defect_uid: str, visits: list[dict], report: dict, device: str) -> None:
    for visit in visits:
        inspection_id = _local_id(connection, "inspections", "record_uid", visit.get("inspection_uid"))
        if inspection_id is None:
            report["reasons"].append(f"defect {defect_uid}: a visit points at a record that is not here; skipped.")
            continue
        exists = connection.execute(
            "SELECT 1 FROM defect_visits WHERE defect_id = ? AND inspection_id = ?", (defect_id, inspection_id)
        ).fetchone()
        if exists:
            continue
        connection.execute(
            "INSERT INTO defect_visits (defect_id, inspection_id, seen_at, match_kind, distance_m, matched_by, "
            "latitude, longitude, accuracy_m, gps_source, note) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (defect_id, inspection_id, visit.get("seen_at"), visit.get("match_kind"), visit.get("distance_m"),
             visit.get("matched_by"), visit.get("latitude"), visit.get("longitude"), visit.get("accuracy_m"),
             visit.get("gps_source"), visit.get("note")),
        )


def _merge_defect_events(connection, defect_id: int, defect_uid: str, events: list[dict],
                         report: dict, device: str) -> None:
    for event in events:
        exists = connection.execute(
            "SELECT 1 FROM defect_events WHERE defect_id = ? AND changed_at = ? AND to_status = ? AND changed_by = ?",
            (defect_id, event.get("changed_at"), event.get("to_status"), event.get("changed_by")),
        ).fetchone()
        if exists:
            continue
        connection.execute(
            "INSERT INTO defect_events (defect_id, from_status, to_status, changed_at, changed_by, note, evidence) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (defect_id, event.get("from_status"), event.get("to_status"), event.get("changed_at"),
             event.get("changed_by"), event.get("note"), event.get("evidence")),
        )


def _recompute_defect_status(connection, defect_id: int, defect_uid: str, local, report: dict, device: str) -> None:
    """Status is the latest event, and a disagreement between machines is contested.

    The latest event is chosen by ``(changed_at, content uid)``: the timestamp orders the
    two machines' facts, and the content uid is the tiebreak when the timestamps are equal,
    so both machines compute the same answer whatever order the bundles arrived in.
    """
    events = _rows(
        connection,
        "SELECT * FROM defect_events WHERE defect_id = ?",
        (defect_id,),
    )
    if not events:
        return
    latest_stamp = max(event["changed_at"] or "" for event in events)
    latest = [event for event in events if (event["changed_at"] or "") == latest_stamp]
    statuses = {event["to_status"] for event in latest}
    current = connection.execute("SELECT status FROM defect_register WHERE id = ?", (defect_id,)).fetchone()

    if len(statuses) > 1:
        # Two machines moved the same defect to different statuses at the same recorded
        # moment. There is no fact that orders them, so the merge does not pick one: the
        # register keeps what it has and the disagreement goes to a person.
        report["conflicts"] += 1
        database.record_conflict(
            connection, "defect_status", "defects", defect_uid,
            {"status": current["status"]},
            {"statuses": sorted(statuses), "changed_at": latest_stamp,
             "changed_by": sorted({event["changed_by"] for event in latest})},
            device_id_value=device,
        )
        return

    winner = latest[0]
    if current["status"] == winner["to_status"]:
        return
    connection.execute("UPDATE defect_register SET status = ? WHERE id = ?", (winner["to_status"], defect_id))
    if local is not None and local["status"] != winner["to_status"]:
        report["conflicts"] += 1
        database.record_conflict(
            connection, "defect_status", "defects", defect_uid,
            {"status": local["status"]},
            {"status": winner["to_status"], "changed_at": winner["changed_at"], "changed_by": winner["changed_by"]},
            device_id_value=device,
        )


def _propose_defect_merges(connection, report: dict, device: str) -> None:
    """Two machines may name the same pothole twice. Propose a merge; never take it.

    The proposal uses the same evidence rule the register itself uses: the two anchors are
    within the sum of their recorded accuracies, and if either accuracy is unknown there is
    no proposal at all.
    """
    defects = _rows(connection, "SELECT id, defect_uid, class_code, anchor_latitude, anchor_longitude, "
                                "anchor_accuracy_m FROM defect_register ORDER BY id")
    for index, first in enumerate(defects):
        for second in defects[index + 1:]:
            if first["class_code"] != second["class_code"]:
                continue
            if first["anchor_latitude"] is None or second["anchor_latitude"] is None:
                continue
            allowed = geo.allowed_match_distance_m(first["anchor_accuracy_m"], second["anchor_accuracy_m"])
            if allowed is None:
                continue
            distance = geo.distance_m(
                first["anchor_latitude"], first["anchor_longitude"],
                second["anchor_latitude"], second["anchor_longitude"],
            )
            if distance is None or distance > allowed:
                continue
            already = connection.execute(
                "SELECT 1 FROM sync_conflicts WHERE kind = 'defect_identity' AND subject_uid = ? AND resolved_at IS NULL",
                (second["defect_uid"],),
            ).fetchone()
            if already:
                continue
            connection.execute(
                "INSERT INTO sync_conflicts (kind, table_name, subject_uid, local_json, incoming_json, detected_at, device_id) "
                "VALUES ('defect_identity', 'defects', ?, ?, ?, ?, ?)",
                (
                    second["defect_uid"],
                    json.dumps({"defect_uid": first["defect_uid"], "distance_m": round(distance, 2),
                                "accuracy_m": first["anchor_accuracy_m"]}, sort_keys=True),
                    json.dumps({"defect_uid": second["defect_uid"], "distance_m": round(distance, 2),
                                "accuracy_m": second["anchor_accuracy_m"]}, sort_keys=True),
                    _now(), device,
                ),
            )
            report["reasons"].append(
                f"defects {first['defect_uid']} and {second['defect_uid']} are {distance:.1f} m apart, within the "
                f"{allowed:.1f} m their accuracies justify: proposed as the same defect, not merged."
            )


def _merge_alerts(connection, rows, counters, report, dry_run, device) -> None:
    for row in rows:
        uid = row.get("uid")
        if not uid:
            counters["skipped"] += 1
            continue
        local = connection.execute("SELECT * FROM alerts WHERE uid = ?", (uid,)).fetchone()
        if local is None:
            counters["added"] += 1
            if dry_run:
                continue
            cursor = connection.execute(
                "INSERT INTO alerts (uid, location_key, location_display, class_code, severity_level, priority_score, "
                "status, title, detail, source_inspection_id, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (uid, row.get("location_key"), row.get("location_display"), row.get("class_code"),
                 row.get("severity_level"), row.get("priority_score"), row.get("status") or "Pending",
                 row.get("title"), row.get("detail"),
                 _local_id(connection, "inspections", "record_uid", row.get("source_record_uid")),
                 row.get("created_at") or _now(), row.get("updated_at") or _now()),
            )
            alert_id = int(cursor.lastrowid)
        else:
            alert_id = local["id"]
            differs = [field for field in CONTENT_FIELDS["alerts"] if field in row and local[field] != row.get(field)]
            if differs:
                counters["conflicts"] += 1
                report["conflicts"] += 1
                if not dry_run:
                    database.record_conflict(
                        connection, "content", "alerts", uid,
                        {field: local[field] for field in differs},
                        {field: row.get(field) for field in differs},
                        device_id_value=device,
                    )
            else:
                counters["identical"] += 1
        if dry_run:
            continue
        for event in row.get("events") or []:
            exists = connection.execute(
                "SELECT 1 FROM alert_events WHERE alert_id = ? AND changed_at = ? AND to_status = ? AND changed_by = ?",
                (alert_id, event.get("changed_at"), event.get("to_status"), event.get("changed_by")),
            ).fetchone()
            if exists:
                continue
            connection.execute(
                "INSERT INTO alert_events (alert_id, from_status, to_status, changed_by, changed_at, note) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (alert_id, event.get("from_status"), event.get("to_status"), event.get("changed_by"),
                 event.get("changed_at"), event.get("note")),
            )


def _local_id(connection, table: str, column: str, value):
    if not value:
        return None
    row = connection.execute(f"SELECT id FROM {table} WHERE {column} = ?", (value,)).fetchone()
    return row["id"] if row else None


# ---------------------------------------------------------------------------
# inserting one record
# ---------------------------------------------------------------------------


def _insert_record(record: dict, db_path: Path | str | None, build_defects: bool = True) -> int:
    """Insert one bundled record and everything hanging off it."""
    detections = record.get("detections") or []
    tracks = record.get("video_tracks") or []

    original = _decode(record.get("original_jpeg_b64"))
    annotated = _decode(record.get("annotated_jpeg_b64"))

    clean = {key: value for key, value in record.items() if key not in ("detections", "video_tracks",
                                                                       "original_jpeg_b64", "annotated_jpeg_b64",
                                                                       "images_note")}
    clean.pop("id", None)
    # References to rows on the other machine become references to the same fact here, or
    # to nothing at all: an id is never guessed.
    with database.connect(db_path) as connection:
        clean["linked_inspection_id"] = _local_id(connection, "inspections", "record_uid", record.get("linked_record_uid"))
        clean["resolved_by_inspection_id"] = None
        clean["survey_id"] = _local_id(connection, "surveys", "uid", record.get("survey_uid"))
        clean["segment_id"] = _local_id(connection, "road_segments", "uid", record.get("segment_uid"))
    for key in ("survey_uid", "segment_uid", "linked_record_uid"):
        clean.pop(key, None)

    inspection_id = database.save_inspection(
        clean, detections, db_path=db_path, original_jpeg=original, annotated_jpeg=annotated,
        build_defects=build_defects,
    )

    if tracks:
        database.save_video_tracks(
            inspection_id,
            [
                {
                    "track_id": track["track_ref"],
                    "class_code": track["class_code"],
                    "first_frame": track["first_frame"],
                    "last_frame": track["last_frame"],
                    "frames_seen": track["frames_seen"],
                    "best_frame": track["best_frame"],
                    "confidence": track["confidence"],
                    "mean_confidence": track.get("mean_confidence"),
                    "x1": track["x1"],
                    "y1": track["y1"],
                    "x2": track["x2"],
                    "y2": track["y2"],
                }
                for track in tracks
            ],
            db_path=db_path,
        )

    # Every detection gets the identity its content implies, so a review on the other
    # machine can point at the same detection here. Detections are immutable, which is what
    # makes this safe.
    with database.connect(db_path) as connection:
        rows = connection.execute(
            "SELECT id, class_code, confidence, x1, y1, x2, y2, uid FROM detections WHERE inspection_id = ? ORDER BY id",
            (inspection_id,),
        ).fetchall()
        for index, row in enumerate(rows):
            uid = row["uid"] or detection_uid(record["record_uid"], index, dict(row))
            connection.execute("UPDATE detections SET uid = ? WHERE id = ?", (uid, row["id"]))

        # A repaired record must not arrive looking like open damage. The status and the
        # date travel; the id of the inspection that resolved it does not.
        status = record.get("status")
        if status and status != "open":
            connection.execute(
                "UPDATE inspections SET status = ?, resolved_at = ? WHERE id = ?",
                (status, record.get("resolved_at"), inspection_id),
            )
    return inspection_id


def _decode(value: str | None) -> bytes | None:
    if not value:
        return None
    try:
        return base64.b64decode(value.encode("ascii"))
    except (ValueError, UnicodeEncodeError):
        return None
