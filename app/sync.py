"""Move records between machines as a file, without duplicating them.

Why this exists: the desktop application is built for a laptop with no network.
Its records are written to that laptop's own SQLite file, and they have to reach
the main database later. Copying the file over is not an option once both sides
have records, so the unit of transfer is a bundle.

Rules this module keeps:

* **Identity is ``record_uid``**, a random identifier stored on every record, not
  the local row id - every database starts counting at 1, so ids collide.
* **Import only adds.** A record that is already present is skipped, never updated
  and never deleted. A merge cannot silently change a result somebody reviewed.
* **Every import reports what it did**: added, already present, rejected, and the
  reason for each rejection. A bundle that is not this format is refused outright.
* **Images are optional.** They are large, and most records do not keep them.

Not carried in this version, and said so in ``docs/API.md`` and ``TASK_STATE.md``:
detection reviews and their audit trail, alerts, surveys, roads and segments, and
the resolving-inspection link on a repaired defect. The defect register *is*
rebuilt for every imported record, because ``save_inspection`` does that itself.
"""

from __future__ import annotations

import base64
import json
from datetime import datetime, timezone
from pathlib import Path

from app import database
from app.config import APP_VERSION

BUNDLE_VERSION = 1
BUNDLE_KIND = "road-inspection-platform-bundle"

# Fields a record cannot be imported without. Anything else may be missing.
REQUIRED_FIELDS = ("record_uid", "source_type", "source_name", "severity_level", "severity_score")

# Columns that point at a local row id and therefore cannot travel.
LOCAL_ONLY_FIELDS = ("id", "linked_inspection_id", "resolved_by_inspection_id", "survey_id")


class SyncError(RuntimeError):
    """Raised when a bundle is not readable or not this format."""


def _rows(connection, query: str, params: tuple = ()) -> list[dict]:
    return [dict(row) for row in connection.execute(query, params).fetchall()]


def export_bundle(
    db_path: Path | str | None = None,
    inspection_ids: list[int] | None = None,
    include_images: bool = False,
) -> dict:
    """Build a bundle of stored inspections, with their detections and tracks."""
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
                connection, "SELECT * FROM detections WHERE inspection_id = ? ORDER BY confidence DESC", (local_id,)
            )
            tracks = _rows(connection, "SELECT * FROM video_tracks WHERE inspection_id = ? ORDER BY track_ref", (local_id,))

            record = {key: value for key, value in inspection.items() if key not in LOCAL_ONLY_FIELDS}
            record["detections"] = [
                {key: value for key, value in detection.items() if key not in ("id", "inspection_id")}
                for detection in detections
            ]
            record["video_tracks"] = [
                {key: value for key, value in track.items() if key not in ("id", "inspection_id")} for track in tracks
            ]
            if include_images:
                image_row = connection.execute(
                    "SELECT original_jpeg, annotated_jpeg FROM inspection_images WHERE inspection_id = ?", (local_id,)
                ).fetchone()
                if image_row:
                    for kind in ("original", "annotated"):
                        payload = image_row[f"{kind}_jpeg"]
                        if payload:
                            record[f"{kind}_jpeg_b64"] = base64.b64encode(bytes(payload)).decode("ascii")
            records.append(record)

    return {
        "kind": BUNDLE_KIND,
        "bundle_version": BUNDLE_VERSION,
        "app_version": APP_VERSION,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "record_count": len(records),
        "includes_images": bool(include_images),
        "inspections": records,
    }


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
    if version != BUNDLE_VERSION:
        raise SyncError(
            f"Bundle version {version!r} cannot be read by this build, which understands version {BUNDLE_VERSION}."
        )
    if not isinstance(bundle.get("inspections"), list):
        raise SyncError("A bundle must carry an 'inspections' list.")
    return bundle


def import_bundle(
    payload: bytes | str | dict,
    db_path: Path | str | None = None,
    dry_run: bool = False,
) -> dict:
    """Merge a bundle into a database, adding only what is missing.

    With ``dry_run`` nothing is written and the report says what would have
    happened, so a person can look before a merge changes their database.
    """
    bundle = read_bundle(payload)
    database.init_db(db_path)

    report = {
        "dry_run": bool(dry_run),
        "bundle_created_at": bundle.get("created_at"),
        "in_bundle": len(bundle["inspections"]),
        "added": 0,
        "already_present": 0,
        "rejected": 0,
        "reasons": [],
        "added_ids": [],
    }

    with database.connect(db_path) as connection:
        existing = {row[0] for row in connection.execute("SELECT record_uid FROM inspections").fetchall()}

    for record in bundle["inspections"]:
        missing = [field for field in REQUIRED_FIELDS if not record.get(field)]
        if missing:
            report["rejected"] += 1
            report["reasons"].append(f"A record is missing {', '.join(missing)}; it was skipped.")
            continue
        if record["record_uid"] in existing:
            report["already_present"] += 1
            continue
        if dry_run:
            report["added"] += 1
            existing.add(record["record_uid"])
            continue

        try:
            inspection_id = _insert_record(record, db_path)
        except Exception as error:  # noqa: BLE001 - one bad record must not stop the bundle
            report["rejected"] += 1
            report["reasons"].append(f"{record.get('record_uid')}: {error}")
            continue
        report["added"] += 1
        report["added_ids"].append(inspection_id)
        existing.add(record["record_uid"])

    return report


def _insert_record(record: dict, db_path: Path | str | None) -> int:
    """Insert one bundled record and everything hanging off it."""
    detections = record.get("detections") or []
    tracks = record.get("video_tracks") or []

    original = _decode(record.get("original_jpeg_b64"))
    annotated = _decode(record.get("annotated_jpeg_b64"))

    clean = {key: value for key, value in record.items() if key not in ("detections", "video_tracks",
                                                                       "original_jpeg_b64", "annotated_jpeg_b64")}
    clean.pop("id", None)
    # A repair link points at a row id in the database this came from.
    clean["linked_inspection_id"] = None
    clean["resolved_by_inspection_id"] = None

    inspection_id = database.save_inspection(
        clean, detections, db_path=db_path, original_jpeg=original, annotated_jpeg=annotated
    )

    if tracks:
        # save_video_tracks expects the tracker's own field name for the row.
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

    # A repaired record must not arrive looking like open damage. The status and the
    # date travel; the id of the inspection that resolved it does not, because it is
    # a row id from the other machine.
    status = record.get("status")
    if status and status != "open":
        with database.connect(db_path) as connection:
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
