"""SQLite storage for inspection records.

Why a database at all: the specification asks for an inspection history and for
dashboard numbers that come from stored records rather than from whatever
happens to be on screen. A list in memory cannot do either.

How long the records live: the file survives a restart of a local install. A
hosted deployment with an ephemeral filesystem rebuilds it when the app restarts
or wakes, which is why the History and Backup pages state that lifetime instead
of promising persistence everywhere (see ``config.store_lifetime_note``).

Why SQLite: it is in the Python standard library, it is one file, and it needs
no server to install or keep running. For a single-user demonstration
application that is the right size of tool.

What is stored:

* One row per analysed image, or per analysed video frame, with the timestamp,
  the user-supplied location, the model and thresholds used, the image size, the
  detected categories, the severity indicator and a report reference.
* One row per detection, with its class, confidence and box.
* Optionally, the original and annotated images as compressed JPEGs. This is
  **off by default** and only happens when the person analysing the image ticks
  "keep the image with this record". The project plan says images are not
  retained permanently, so the default keeps that promise while still allowing
  a report that contains its pictures. The interface states the choice plainly
  and the history page shows which records kept their image.

The schema is created on demand, so a fresh clone needs no migration step.
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from app import geo
from app.config import DB_PATH
from app.identity import detection_uid

SCHEMA = """
CREATE TABLE IF NOT EXISTS inspections (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at       TEXT NOT NULL,
    source_type      TEXT NOT NULL CHECK (source_type IN ('image', 'video')),
    source_name      TEXT NOT NULL,
    frame_index      INTEGER,
    location         TEXT,
    model_weights    TEXT,
    imgsz            INTEGER,
    conf_threshold   REAL,
    iou_threshold    REAL,
    image_width      INTEGER,
    image_height     INTEGER,
    detection_count  INTEGER NOT NULL,
    severity_level   TEXT NOT NULL,
    severity_score   REAL NOT NULL,
    severity_reasons TEXT,
    recommendation   TEXT,
    report_reference TEXT,
    road_type        TEXT,
    priority_score   REAL,
    location_key     TEXT,
    linked_inspection_id INTEGER,
    status           TEXT NOT NULL DEFAULT 'open',
    resolved_at      TEXT,
    resolved_by_inspection_id INTEGER,
    survey_id        INTEGER,
    survey_position  INTEGER,
    latitude         REAL,
    longitude        REAL,
    gps_source       TEXT,
    district         TEXT,
    app_version      TEXT,
    model_version    TEXT,
    dataset_version  TEXT,
    checkpoint_id    TEXT,
    segment_id       INTEGER,
    created_by       TEXT,
    quality_status   TEXT,
    quality_json     TEXT,
    privacy_json     TEXT,
    record_uid       TEXT,
    gps_accuracy_m   REAL,
    gps_fixed_at     TEXT
);

-- A road is a named, durable identity for a stretch of carriageway. Inspections
-- attach to it (and optionally to a segment of it) so history no longer depends on
-- the exact string somebody typed into a location box.
CREATE TABLE IF NOT EXISTS roads (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    uid          TEXT,
    name         TEXT NOT NULL,
    name_key     TEXT NOT NULL UNIQUE,
    district     TEXT,
    road_type    TEXT,
    notes        TEXT,
    created_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS road_segments (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    uid          TEXT,
    tolerance_m  REAL,
    road_id      INTEGER NOT NULL REFERENCES roads(id) ON DELETE CASCADE,
    label        TEXT NOT NULL,
    start_lat    REAL,
    start_lon    REAL,
    end_lat      REAL,
    end_lon      REAL,
    notes        TEXT,
    created_at   TEXT NOT NULL,
    UNIQUE (road_id, label)
);

-- A segment's geometry, as an ordered path. Two points is a straight chord between the ends
-- a person typed; more points is a real path, and every projection walks the legs. Nothing
-- here is inferred: a point exists because a coordinate was given.
CREATE TABLE IF NOT EXISTS segment_points (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    segment_id  INTEGER NOT NULL REFERENCES road_segments(id) ON DELETE CASCADE,
    position    INTEGER NOT NULL,
    latitude    REAL NOT NULL,
    longitude   REAL NOT NULL,
    accuracy_m  REAL,
    created_at  TEXT NOT NULL,
    UNIQUE (segment_id, position)
);

CREATE INDEX IF NOT EXISTS idx_segment_points_segment ON segment_points(segment_id);

-- Human review. The model's own rows are never rewritten: a reviewer's decision lives
-- in detection_reviews, and every decision is appended to reviews as an audit row with
-- who did it, when, and the before and after state.
CREATE TABLE IF NOT EXISTS detection_reviews (
    detection_id INTEGER PRIMARY KEY REFERENCES detections(id) ON DELETE CASCADE,
    status       TEXT NOT NULL CHECK (status IN ('confirmed', 'rejected', 'corrected')),
    class_code   TEXT,
    x1           REAL,
    y1           REAL,
    x2           REAL,
    y2           REAL,
    reviewer     TEXT NOT NULL,
    reviewed_at  TEXT NOT NULL,
    note         TEXT
);

CREATE TABLE IF NOT EXISTS reviews (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    inspection_id INTEGER REFERENCES inspections(id) ON DELETE CASCADE,
    detection_id  INTEGER,
    action        TEXT NOT NULL,
    reviewer      TEXT NOT NULL,
    created_at    TEXT NOT NULL,
    before_json   TEXT,
    after_json    TEXT,
    note          TEXT
);

-- Risk alerts. An alert is a maintenance priority raised against a place and a
-- severity, with four statuses and an append-only status history. It is not a
-- prediction of accidents and nothing in this schema claims one.
CREATE TABLE IF NOT EXISTS alerts (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    uid                  TEXT,
    location_key         TEXT NOT NULL,
    location_display     TEXT,
    class_code           TEXT,
    severity_level       TEXT NOT NULL,
    priority_score       REAL,
    status               TEXT NOT NULL DEFAULT 'Pending'
                         CHECK (status IN ('Pending', 'Under Review', 'Action Required', 'Resolved')),
    title                TEXT,
    detail               TEXT,
    source_inspection_id INTEGER,
    created_at           TEXT NOT NULL,
    updated_at           TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS alert_events (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    alert_id   INTEGER NOT NULL REFERENCES alerts(id) ON DELETE CASCADE,
    from_status TEXT,
    to_status  TEXT NOT NULL,
    changed_by TEXT NOT NULL,
    changed_at TEXT NOT NULL,
    note       TEXT
);

-- A survey is one pass along one road: several photos, analysed together, with
-- one summary. The inspections keep their own records; the survey only groups
-- them, so deleting a survey never loses an inspection.
CREATE TABLE IF NOT EXISTS surveys (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    uid          TEXT,
    name         TEXT NOT NULL,
    location     TEXT,
    location_key TEXT,
    road_type    TEXT,
    notes        TEXT,
    created_at   TEXT NOT NULL
);

-- The defect register: one row per defect, not per (location text, class). A defect
-- carries an anchor coordinate taken from its first sighting and never moved, its
-- current status, and the evidence behind a confirmed repair.
CREATE TABLE IF NOT EXISTS defect_register (
    id                   INTEGER PRIMARY KEY AUTOINCREMENT,
    defect_uid           TEXT NOT NULL UNIQUE,
    class_code           TEXT NOT NULL,
    location_key         TEXT,
    location_display     TEXT,
    anchor_latitude      REAL,
    anchor_longitude     REAL,
    anchor_accuracy_m    REAL,
    anchor_source        TEXT,
    anchor_inspection_id INTEGER,
    status               TEXT NOT NULL,
    first_seen_at        TEXT NOT NULL,
    last_seen_at         TEXT NOT NULL,
    last_inspection_id   INTEGER,
    severity_level       TEXT NOT NULL,
    severity_score       REAL NOT NULL,
    priority_score       REAL,
    repair_evidence      TEXT,
    repaired_at          TEXT,
    repaired_by          TEXT,
    merged_into_id       INTEGER,
    created_at           TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_defect_register_status ON defect_register(status);

-- One row per time a defect was seen. match_kind says whether the system or a person
-- decided that this inspection is the same defect.
CREATE TABLE IF NOT EXISTS defect_visits (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    defect_id     INTEGER NOT NULL REFERENCES defect_register(id) ON DELETE CASCADE,
    inspection_id INTEGER NOT NULL,
    seen_at       TEXT NOT NULL,
    match_kind    TEXT NOT NULL CHECK (match_kind IN ('first-sighting', 'automatic', 'manual')),
    distance_m    REAL,
    matched_by    TEXT,
    latitude      REAL,
    longitude     REAL,
    accuracy_m    REAL,
    gps_source    TEXT,
    note          TEXT
);

CREATE INDEX IF NOT EXISTS idx_defect_visits_defect ON defect_visits(defect_id);
CREATE INDEX IF NOT EXISTS idx_defect_visits_inspection ON defect_visits(inspection_id);

-- Every status change, append-only. The two triggers below make that a property of
-- the database rather than a promise in a docstring: an update or a delete on this
-- table is refused by SQLite itself.
CREATE TABLE IF NOT EXISTS defect_events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    defect_id   INTEGER NOT NULL,
    from_status TEXT,
    to_status   TEXT NOT NULL,
    changed_at  TEXT NOT NULL,
    changed_by  TEXT NOT NULL,
    note        TEXT,
    evidence    TEXT
);

CREATE INDEX IF NOT EXISTS idx_defect_events_defect ON defect_events(defect_id);

-- A proposal is a pair of defects a person was asked to judge, because the recorded
-- accuracies could not tell them apart. The decision is kept for the same reason a
-- status change is: so the register can say who decided, and so a rejected pair is not
-- put back in front of somebody every time the same inspection is opened.
CREATE TABLE IF NOT EXISTS defect_proposal_decisions (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    new_defect_id INTEGER NOT NULL,
    candidate_id  INTEGER NOT NULL,
    decision      TEXT NOT NULL,
    decided_at    TEXT NOT NULL,
    decided_by    TEXT NOT NULL,
    note          TEXT,
    UNIQUE (new_defect_id, candidate_id)
);

CREATE TRIGGER IF NOT EXISTS defect_proposal_decisions_append_only_update
BEFORE UPDATE ON defect_proposal_decisions
BEGIN
    SELECT RAISE(ABORT, 'defect_proposal_decisions is append-only: a decision is never rewritten');
END;

CREATE TRIGGER IF NOT EXISTS defect_proposal_decisions_append_only_delete
BEFORE DELETE ON defect_proposal_decisions
BEGIN
    SELECT RAISE(ABORT, 'defect_proposal_decisions is append-only: a decision is never deleted');
END;

CREATE TRIGGER IF NOT EXISTS defect_events_append_only_update
BEFORE UPDATE ON defect_events
BEGIN
    SELECT RAISE(ABORT, 'defect_events is append-only: a status change is never rewritten');
END;

CREATE TRIGGER IF NOT EXISTS defect_events_append_only_delete
BEFORE DELETE ON defect_events
BEGIN
    SELECT RAISE(ABORT, 'defect_events is append-only: a status change is never deleted');
END;

-- Two-way sync. Identity is what makes a merge a merge and not a guess: a record is
-- the same record on two machines because it carries the same uid, never because it
-- looks similar. Rows a person can edit carry a stored uid; rows that are written once
-- and never edited are identified by their content (see app/sync.py), so they need no
-- column here. Nothing in this block changes an existing table's meaning.
CREATE TABLE IF NOT EXISTS sync_tombstones (
    uid         TEXT PRIMARY KEY,
    table_name  TEXT NOT NULL,
    deleted_at  TEXT NOT NULL,
    deleted_by  TEXT,
    device_id   TEXT
);

CREATE TABLE IF NOT EXISTS sync_conflicts (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    kind          TEXT NOT NULL,
    table_name    TEXT NOT NULL,
    subject_uid   TEXT NOT NULL,
    local_json    TEXT,
    incoming_json TEXT,
    detected_at   TEXT NOT NULL,
    device_id     TEXT,
    resolved_at   TEXT,
    resolved_by   TEXT,
    resolution    TEXT,
    note          TEXT
);

CREATE INDEX IF NOT EXISTS idx_sync_conflicts_subject ON sync_conflicts(subject_uid);

-- A contested subject is one where two machines disagreed. It is not an error and not
-- a resolved value: it is a thing a person has to settle. Contested detections are kept
-- out of the training export until they are.
-- Installation settings that change what a stored number means, with an append-only history.
-- A threshold that can move without a record of who moved it is how a project loses the
-- ability to explain its own past, so the history is written on every change and never edited.
CREATE TABLE IF NOT EXISTS settings (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    updated_by TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS settings_events (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    key        TEXT NOT NULL,
    from_value TEXT,
    to_value   TEXT NOT NULL,
    changed_by TEXT NOT NULL,
    changed_at TEXT NOT NULL
);

CREATE TRIGGER IF NOT EXISTS settings_events_append_only_update
BEFORE UPDATE ON settings_events
BEGIN
    SELECT RAISE(ABORT, 'settings_events is append-only: a threshold change is never rewritten');
END;

CREATE TRIGGER IF NOT EXISTS settings_events_append_only_delete
BEFORE DELETE ON settings_events
BEGIN
    SELECT RAISE(ABORT, 'settings_events is append-only: a threshold change is never deleted');
END;

CREATE TABLE IF NOT EXISTS sync_contested (
    subject_uid TEXT PRIMARY KEY,
    table_name  TEXT NOT NULL,
    kind        TEXT NOT NULL,
    since       TEXT NOT NULL,
    conflict_id INTEGER
);

CREATE TABLE IF NOT EXISTS sync_state (
    peer_device_id  TEXT PRIMARY KEY,
    last_seq        INTEGER NOT NULL DEFAULT 0,
    last_bundle_at  TEXT
);

CREATE TABLE IF NOT EXISTS sync_runs (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id         TEXT,
    bundle_created_at TEXT,
    dry_run           INTEGER NOT NULL DEFAULT 0,
    added             INTEGER NOT NULL DEFAULT 0,
    identical         INTEGER NOT NULL DEFAULT 0,
    conflicts         INTEGER NOT NULL DEFAULT 0,
    suppressed        INTEGER NOT NULL DEFAULT 0,
    rejected          INTEGER NOT NULL DEFAULT 0,
    created_at        TEXT NOT NULL
);

-- Which shape changes have already been applied here. A pre-migration copy is written once
-- per change, not once per start: the point is to have the rows before the shape moves, and
-- that only happens the first time.
CREATE TABLE IF NOT EXISTS schema_migrations (
    name       TEXT PRIMARY KEY,
    applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS device (
    id         TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    seq        INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS detections (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    inspection_id INTEGER NOT NULL REFERENCES inspections(id) ON DELETE CASCADE,
    class_code    TEXT NOT NULL,
    confidence    REAL NOT NULL,
    x1            REAL NOT NULL,
    y1            REAL NOT NULL,
    x2            REAL NOT NULL,
    y2            REAL NOT NULL,
    area_ratio    REAL NOT NULL,
    uid           TEXT
);

CREATE TABLE IF NOT EXISTS inspection_images (
    inspection_id  INTEGER PRIMARY KEY REFERENCES inspections(id) ON DELETE CASCADE,
    original_jpeg  BLOB,
    annotated_jpeg BLOB,
    stored_at      TEXT NOT NULL
);

-- One row per tracked defect in a video clip. The clip's boxes are already in the
-- detections table; this table keeps the identity a single frame cannot: which
-- frames the defect was seen in, so "one pothole, seen in 18 frames" is recorded
-- rather than inferred from a count of boxes.
CREATE TABLE IF NOT EXISTS video_tracks (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    inspection_id   INTEGER NOT NULL REFERENCES inspections(id) ON DELETE CASCADE,
    track_ref       INTEGER NOT NULL,
    class_code      TEXT NOT NULL,
    first_frame     INTEGER NOT NULL,
    last_frame      INTEGER NOT NULL,
    frames_seen     INTEGER NOT NULL,
    best_frame      INTEGER NOT NULL,
    confidence      REAL NOT NULL,
    mean_confidence REAL,
    x1              REAL,
    y1              REAL,
    x2              REAL,
    y2              REAL,
    UNIQUE (inspection_id, track_ref)
);

CREATE INDEX IF NOT EXISTS idx_detections_inspection ON detections(inspection_id);
CREATE INDEX IF NOT EXISTS idx_video_tracks_inspection ON video_tracks(inspection_id);
CREATE INDEX IF NOT EXISTS idx_inspections_created ON inspections(created_at);
CREATE INDEX IF NOT EXISTS idx_inspections_severity ON inspections(severity_level);
"""

# Rows a person can edit, so their identity cannot be their content: each gets a stored
# uid, filled for existing rows once and by a trigger for any later insert. Rows that are
# written once and never edited are identified by content instead and need no column.
_UID_TABLES = {
    "roads": "id",
    "road_segments": "id",
    "surveys": "id",
    "alerts": "id",
}

# The same for a table that already exists: detections are written once and never
# edited, so their uid is derived from their content at insert time, and rows written
# before this column existed get a random one here.
_UID_COLUMNS_ONLY = {
    "detections": "id",
}

# Columns added to a table other than inspections, with the table they belong to. A
# segment's tolerance is here rather than in the schema alone so an existing database gets
# it too; it is deliberately left NULL, because a tolerance a person has not stated is not
# a tolerance this project may invent.
_EXTRA_COLUMNS = {
    "road_segments": [("tolerance_m", "REAL"), ("seeded", "TEXT")],
    "roads": [("seeded", "TEXT")],
    "alerts": [("seeded", "TEXT")],
    "detections": [("seeded", "TEXT")],
}

# Columns added after the first version of the schema. They are listed here so
# an existing inspections.db from an earlier run is upgraded in place instead of
# failing with "no such column".
_ADDED_COLUMNS = [
    ("location", "TEXT"),
    ("recommendation", "TEXT"),
    ("report_reference", "TEXT"),
    ("road_type", "TEXT"),
    ("priority_score", "REAL"),
    ("location_key", "TEXT"),
    ("backfilled_at", "TEXT"),
    ("bands_json", "TEXT"),
    ("gps_judged_against", "TEXT"),
    # The name of the seed that wrote this row, or NULL for a row that came from a real
    # inspection. It lives on the row so it travels with it through an export, a sync bundle or a
    # copied file: a seeded number must not be able to pass as a measured one off this machine.
    ("seeded", "TEXT"),
    ("linked_inspection_id", "INTEGER"),
    ("status", "TEXT NOT NULL DEFAULT 'open'"),
    ("resolved_at", "TEXT"),
    ("resolved_by_inspection_id", "INTEGER"),
    ("survey_id", "INTEGER"),
    ("survey_position", "INTEGER"),
    ("latitude", "REAL"),
    ("longitude", "REAL"),
    ("gps_source", "TEXT"),
    ("district", "TEXT"),
    ("app_version", "TEXT"),
    ("model_version", "TEXT"),
    ("dataset_version", "TEXT"),
    ("checkpoint_id", "TEXT"),
    ("segment_id", "INTEGER"),
    ("created_by", "TEXT"),
    ("quality_status", "TEXT"),
    ("quality_json", "TEXT"),
    ("privacy_json", "TEXT"),
    ("record_uid", "TEXT"),
    ("gps_accuracy_m", "REAL"),
    ("gps_fixed_at", "TEXT"),
    ("along_m", "REAL"),
    ("offset_m", "REAL"),
]


@contextmanager
def connect(db_path: Path | str | None = None):
    """Open a connection that commits on success and always closes.

    ``row_factory`` makes rows behave like dictionaries, which keeps the
    Streamlit code readable: ``row["severity_level"]`` instead of ``row[11]``.
    Foreign keys are enabled per connection because SQLite defaults them off,
    and we rely on the cascade to remove a record's detections with it.
    """
    path = Path(db_path) if db_path else DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        yield connection
        connection.commit()
    finally:
        connection.close()


def init_db(db_path: Path | str | None = None) -> None:
    """Create the tables if they are not there yet. Safe to call on every run."""
    path = Path(db_path) if db_path else DB_PATH
    # Whether there is anything worth protecting: a file that did not exist before this call
    # has no rows, so a copy of it would be a copy of nothing.
    had_a_database = path.is_file() and path.stat().st_size > 0
    with connect(db_path) as connection:
        connection.executescript(SCHEMA)
        existing = {row["name"] for row in connection.execute("PRAGMA table_info(inspections)")}
        pending = [(column, column_type) for column, column_type in _ADDED_COLUMNS if column not in existing]
        for table in _UID_TABLES:
            columns = {row["name"] for row in connection.execute(f"PRAGMA table_info({table})")}
            if "uid" not in columns:
                pending.append(("uid", "TEXT"))
        for table, columns_wanted in _EXTRA_COLUMNS.items():
            columns = {row["name"] for row in connection.execute(f"PRAGMA table_info({table})")}
            for column, _type in columns_wanted:
                if column not in columns:
                    pending.append((column, _type))
        signature = "|".join(sorted(f"{name}" for name in pending))
        already_applied = bool(pending) and connection.execute(
            "SELECT 1 FROM schema_migrations WHERE name = ?", (signature,)
        ).fetchone() is not None
        if pending and had_a_database and not already_applied:
            # An older database is about to change shape. The rows are the only
            # thing here that cannot be rebuilt, so a dated copy is written first.
            # A fresh database has no pending columns, so nothing is copied then.
            from app.backup import backup_database

            backup_database(path, label="pre-migration")
        for column, column_type in _ADDED_COLUMNS:
            if column not in existing:
                connection.execute(f"ALTER TABLE inspections ADD COLUMN {column} {column_type}")
        if pending:
            connection.execute(
                "INSERT OR IGNORE INTO schema_migrations (name, applied_at) VALUES (?, ?)", (signature, _now())
            )

        # A record needs an identity that survives being exported from one machine
        # and imported into another; the row id does not, because every database
        # starts counting at 1. Existing rows get one here, once.
        for row in connection.execute("SELECT id FROM inspections WHERE record_uid IS NULL OR record_uid = ''").fetchall():
            connection.execute("UPDATE inspections SET record_uid = ? WHERE id = ?", (uuid.uuid4().hex, row["id"]))
        connection.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_inspections_uid ON inspections(record_uid)")

        # Stored uids for the tables a person can edit, and a trigger so no code path can
        # insert a row without one. The trigger is the same idea as the append-only
        # triggers on defect_events: a property of the database, not a promise in a
        # docstring.
        for table, key in _UID_TABLES.items():
            columns = {row["name"] for row in connection.execute(f"PRAGMA table_info({table})")}
            if "uid" not in columns:
                connection.execute(f"ALTER TABLE {table} ADD COLUMN uid TEXT")
                for row in connection.execute(f"SELECT {key} FROM {table} WHERE uid IS NULL").fetchall():
                    connection.execute(
                        f"UPDATE {table} SET uid = ? WHERE {key} = ?", (uuid.uuid4().hex, row[key])
                    )
            connection.execute(f"CREATE UNIQUE INDEX IF NOT EXISTS idx_{table}_uid ON {table}(uid)")
            connection.execute(
                f"""
                CREATE TRIGGER IF NOT EXISTS {table}_uid_after_insert
                AFTER INSERT ON {table}
                WHEN NEW.uid IS NULL OR NEW.uid = ''
                BEGIN
                    UPDATE {table} SET uid = lower(hex(randomblob(16))) WHERE {key} = NEW.{key};
                END;
                """
            )

        for table, columns_wanted in _EXTRA_COLUMNS.items():
            columns = {row["name"] for row in connection.execute(f"PRAGMA table_info({table})")}
            for column, column_type in columns_wanted:
                if column not in columns:
                    connection.execute(f"ALTER TABLE {table} ADD COLUMN {column} {column_type}")

        for table, key in _UID_COLUMNS_ONLY.items():
            columns = {row["name"] for row in connection.execute(f"PRAGMA table_info({table})")}
            if "uid" not in columns:
                connection.execute(f"ALTER TABLE {table} ADD COLUMN uid TEXT")
                for row in connection.execute(f"SELECT {key} FROM {table} WHERE uid IS NULL").fetchall():
                    connection.execute(f"UPDATE {table} SET uid = ? WHERE {key} = ?", (uuid.uuid4().hex, row[key]))
            connection.execute(f"CREATE UNIQUE INDEX IF NOT EXISTS idx_{table}_uid ON {table}(uid)")

        # A bundle used to carry severity_reasons as the joined string the column holds, and
        # save_inspection joined it again, spreading one reason over its own characters
        # ("a |   | r | e | a | s | o | n"). The damage is exactly reversible, because the
        # parts are the characters, so any row written that way is repaired on open.
        columns = {row["name"] for row in connection.execute("PRAGMA table_info(inspections)")}
        for row in (connection.execute(
            "SELECT id, severity_reasons FROM inspections WHERE severity_reasons LIKE '% | %'"
        ).fetchall() if "severity_reasons" in columns else []):
            parts = row["severity_reasons"].split(" | ")
            if len(parts) >= 3 and all(len(part) <= 1 for part in parts):
                connection.execute(
                    "UPDATE inspections SET severity_reasons = ? WHERE id = ?", ("".join(parts), row["id"])
                )

        _migrate_segment_points(connection)

        # The location-keyed register is superseded. Its rows are copied into the new
        # register once, mapped to the new statuses, and the old table is kept under a
        # legacy name: nothing is dropped, and the history stays readable.
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        if "defects" in tables:
            _migrate_legacy_defects(connection)


def segment_points(segment_id: int, db_path: Path | str | None = None) -> list[dict]:
    """The ordered geometry of one segment, as the projection expects it."""
    with connect(db_path) as connection:
        return _segment_points(connection, segment_id)


def _segment_points(connection, segment_id: int) -> list[dict]:
    return [
        dict(row)
        for row in connection.execute(
            "SELECT position, latitude, longitude, accuracy_m FROM segment_points "
            "WHERE segment_id = ? ORDER BY position",
            (int(segment_id),),
        ).fetchall()
    ]


def add_segment_points(
    segment_id: int,
    points: list[tuple[float, float]],
    accuracy_m: float | None = None,
    replace: bool = True,
    db_path: Path | str | None = None,
) -> int:
    """Store a segment's path: an ordered list of (latitude, longitude) pairs.

    Replacing is the default because a path is edited as a whole: a person pastes the
    coordinates they have and that is the geometry. Coordinates are validated here, so a
    point outside the valid range never reaches the table.
    """
    clean = []
    for latitude, longitude in points:
        if not geo.valid_coordinate(latitude, longitude):
            raise ValueError(f"{latitude}, {longitude} is not a valid coordinate.")
        clean.append((float(latitude), float(longitude)))
    if len(clean) < 2:
        raise ValueError("A segment's path needs at least two points.")
    with connect(db_path) as connection:
        if replace:
            connection.execute("DELETE FROM segment_points WHERE segment_id = ?", (int(segment_id),))
        base = connection.execute(
            "SELECT COALESCE(MAX(position), -1) + 1 FROM segment_points WHERE segment_id = ?", (int(segment_id),)
        ).fetchone()[0]
        now = _now()
        for offset, (latitude, longitude) in enumerate(clean):
            connection.execute(
                "INSERT INTO segment_points (segment_id, position, latitude, longitude, accuracy_m, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (int(segment_id), base + offset, latitude, longitude, accuracy_m, now),
            )
    return len(clean)


SEEDED_TABLES = ("inspections", "detections", "alerts", "roads", "road_segments")


def seeded_counts(db_path: Path | str | None = None) -> dict:
    """How many rows in each table came from a seed, and how many there are in total.

    A demo database is useful and a demo database that looks like field data is not, so every
    page that shows a seeded row can say how many it is showing and where they came from.
    """
    counts: dict[str, dict] = {}
    with connect(db_path) as connection:
        for table in SEEDED_TABLES:
            columns = {row["name"] for row in connection.execute(f"PRAGMA table_info({table})")}
            if "seeded" not in columns:
                continue
            row = connection.execute(
                f"SELECT COUNT(*) AS total, COUNT(seeded) AS seeded FROM {table}"
            ).fetchone()
            counts[table] = {"total": int(row["total"]), "seeded": int(row["seeded"])}
    return counts


def seeded_names(db_path: Path | str | None = None) -> set[str]:
    """Every seed name present in this database, so a seed can refuse to mix with another."""
    names: set[str] = set()
    with connect(db_path) as connection:
        for table in SEEDED_TABLES:
            columns = {row["name"] for row in connection.execute(f"PRAGMA table_info({table})")}
            if "seeded" not in columns:
                continue
            for row in connection.execute(f"SELECT DISTINCT seeded FROM {table} WHERE seeded IS NOT NULL"):
                names.add(str(row["seeded"]))
    return names


def table_totals(db_path: Path | str | None = None) -> dict[str, int]:
    """Row counts for the tables a seed would write, so it can refuse to overwrite real work."""
    totals: dict[str, int] = {}
    with connect(db_path) as connection:
        for table in ("inspections", "detections", "alerts", "alert_events", "roads", "road_segments", "segment_points"):
            try:
                totals[table] = int(connection.execute(f"SELECT COUNT(*) AS n FROM {table}").fetchone()["n"])
            except Exception:
                totals[table] = 0
    return totals


def clear_seeded(db_path: Path | str | None = None) -> dict:
    """Remove every row a seed wrote, and nothing else.

    Only rows carrying a seed name are deleted, so a database that holds real inspections keeps
    them even when a demo seed is replaced.
    """
    removed: dict[str, int] = {}
    with connect(db_path) as connection:
        seeded_inspections = [row["id"] for row in connection.execute(
            "SELECT id FROM inspections WHERE seeded IS NOT NULL"
        )]
        if seeded_inspections:
            marks = ",".join("?" for _ in seeded_inspections)
            removed["detections"] = connection.execute(
                f"DELETE FROM detections WHERE inspection_id IN ({marks})", seeded_inspections
            ).rowcount
            removed["inspections"] = connection.execute(
                f"DELETE FROM inspections WHERE id IN ({marks})", seeded_inspections
            ).rowcount
        removed["alerts"] = connection.execute("DELETE FROM alerts WHERE seeded IS NOT NULL").rowcount
        removed["road_segments"] = connection.execute("DELETE FROM road_segments WHERE seeded IS NOT NULL").rowcount
        removed["roads"] = connection.execute("DELETE FROM roads WHERE seeded IS NOT NULL").rowcount
    return removed


def segment_lengths(db_path: Path | str | None = None) -> dict[int, float]:
    """Each segment's length in metres, from its own points. Absent when it has no geometry.

    The same points the projection walks, so a length and a distance along it cannot disagree.
    """
    with connect(db_path) as connection:
        rows = connection.execute("SELECT id FROM road_segments ORDER BY id").fetchall()
        lengths: dict[int, float] = {}
        for row in rows:
            points = _segment_points(connection, int(row["id"]))
            if len(points) >= 2:
                lengths[int(row["id"])] = round(geo.path_length_m(points), 1)
        return lengths


def backfill_along_positions(db_path: Path | str | None = None, when: str | None = None) -> dict:
    """Give records saved before along-road placement a position, and say that it was worked out.

    A position computed months after the photo was taken is not the same claim as one recorded
    when it was taken, so every row this fills carries ``backfilled_at``: the pass view can then
    tell a placed record from a recomputed one. Rows the projection refuses are left alone and
    reported with their reasons. No coordinate is moved and nothing is guessed.
    """
    stamp = when or _now()
    placed: list[dict] = []
    refused: list[dict] = []
    skipped = 0
    with connect(db_path) as connection:
        rows = connection.execute(
            "SELECT id, segment_id, latitude, longitude, gps_accuracy_m, report_reference "
            "FROM inspections WHERE along_m IS NULL ORDER BY id"
        ).fetchall()
        for row in rows:
            if row["segment_id"] is None:
                skipped += 1
                continue
            points = _segment_points(connection, int(row["segment_id"]))
            segment = connection.execute(
                "SELECT tolerance_m FROM road_segments WHERE id = ?", (int(row["segment_id"]),)
            ).fetchone()
            answer = geo.project_onto_path(
                row["latitude"], row["longitude"], row["gps_accuracy_m"], points,
                segment["tolerance_m"] if segment is not None else None,
            )
            if answer["placed"]:
                connection.execute(
                    "UPDATE inspections SET along_m = ?, offset_m = ?, backfilled_at = ? WHERE id = ?",
                    (answer["along_m"], answer["offset_m"], stamp, int(row["id"])),
                )
                placed.append({"id": int(row["id"]), "record": row["report_reference"],
                               "along_m": answer["along_m"], "offset_m": answer["offset_m"]})
            else:
                refused.append({"id": int(row["id"]), "record": row["report_reference"],
                                "reason": answer["reason"]})
    return {"when": stamp, "considered": len(rows), "placed": placed, "refused": refused,
            "skipped_no_segment": skipped}


def segment_pass(segment_id: int, db_path: Path | str | None = None) -> dict:
    """One segment's records in along-road order, and the ones that could not be placed.

    The order is a projection onto the segment's own points, not the order they were driven
    in: a record with no trusted position is not sorted by a guess, it is listed separately
    with the reason, so a reader can see the gaps rather than a smooth list that hides them.
    """
    with connect(db_path) as connection:
        segment = connection.execute(
            "SELECT s.*, r.name AS road_name FROM road_segments s JOIN roads r ON r.id = s.road_id WHERE s.id = ?",
            (int(segment_id),),
        ).fetchone()
        if segment is None:
            raise ValueError(f"No segment with id {segment_id}.")
        points = _segment_points(connection, int(segment_id))
        rows = connection.execute(
            "SELECT id, report_reference, created_at, severity_level, severity_score, along_m, offset_m, "
                   "latitude, longitude, gps_accuracy_m, detection_count, backfilled_at "
            "FROM inspections WHERE segment_id = ? ORDER BY (along_m IS NULL), along_m, created_at",
            (int(segment_id),),
        ).fetchall()
    placed = []
    unplaced = []
    computed_now = 0
    for row in rows:
        record = dict(row)
        if record["along_m"] is None:
            # A record saved before along-road placement existed carries no position, and
            # saying it is "off the road" would be a claim nothing supports. Project it from
            # the stored coordinate for this view only - the row is not rewritten - and count
            # it, so the page can say which positions were worked out now rather than then.
            answer = geo.project_onto_path(
                record["latitude"], record["longitude"], record["gps_accuracy_m"], points,
                segment["tolerance_m"],
            )
            if answer["placed"]:
                record["along_m"] = answer["along_m"]
                record["offset_m"] = answer["offset_m"]
                record["computed_now"] = True
                computed_now += 1
                placed.append(record)
            else:
                record["reason"] = answer["reason"]
                unplaced.append(record)
        else:
            record["computed_now"] = False
            placed.append(record)
    placed.sort(key=lambda entry: (entry["along_m"], entry["created_at"] or ""))
    return {
        "segment": dict(segment),
        "points": len(points),
        "length_m": geo.path_length_m(points),
        "tolerance_m": segment["tolerance_m"],
        "placed": placed,
        "unplaced": unplaced,
        "computed_now": computed_now,
    }


def segment_tolerance(segment_id: int, db_path: Path | str | None = None) -> float | None:
    """The tolerance a person stated for this segment, or None if they have not."""
    with connect(db_path) as connection:
        row = connection.execute("SELECT tolerance_m FROM road_segments WHERE id = ?", (int(segment_id),)).fetchone()
    return None if row is None else row["tolerance_m"]


def set_segment_tolerance(segment_id: int, tolerance_m: float | None, db_path: Path | str | None = None) -> None:
    """State how wide this road is. A negative or absurd tolerance is refused."""
    if tolerance_m is not None:
        tolerance_m = float(tolerance_m)
        if tolerance_m < 0 or tolerance_m > 500:
            raise ValueError("A segment tolerance is a width in metres, between 0 and 500.")
    with connect(db_path) as connection:
        cursor = connection.execute(
            "UPDATE road_segments SET tolerance_m = ? WHERE id = ?", (tolerance_m, int(segment_id))
        )
        if cursor.rowcount == 0:
            raise ValueError(f"No segment with id {segment_id}.")


def place_on_segment(inspection_id: int, db_path: Path | str | None = None) -> dict:
    """Project one stored record onto its segment and keep the result, or keep nothing.

    Called after every save, so no code path can store a record attached to a segment
    without asking where along it the record sits. When the projection refuses, both
    columns stay NULL and the reason is returned for the interface to show.
    """
    with connect(db_path) as connection:
        row = connection.execute(
            "SELECT id, segment_id, latitude, longitude, gps_accuracy_m FROM inspections WHERE id = ?",
            (int(inspection_id),),
        ).fetchone()
        if row is None:
            raise ValueError(f"No inspection with id {inspection_id}.")
        if row["segment_id"] is None:
            return {"placed": False, "reason": "no segment on this record"}
        points = _segment_points(connection, row["segment_id"])
        tolerance = connection.execute(
            "SELECT tolerance_m FROM road_segments WHERE id = ?", (row["segment_id"],)
        ).fetchone()["tolerance_m"]
        placed = geo.project_onto_path(row["latitude"], row["longitude"], row["gps_accuracy_m"], points, tolerance)
        if placed["placed"]:
            connection.execute(
                "UPDATE inspections SET along_m = ?, offset_m = ? WHERE id = ?",
                (placed["along_m"], placed["offset_m"], int(inspection_id)),
            )
        else:
            connection.execute("UPDATE inspections SET along_m = NULL, offset_m = NULL WHERE id = ?", (int(inspection_id),))
        return placed


def _migrate_segment_points(connection) -> dict:
    """Give every segment that has two endpoints a two-point path, once.

    A segment created before paths existed has a start and an end and nothing else. Those
    two coordinates become its first and last point, which is exactly the geometry it had -
    a chord - so nothing changes meaning. A segment whose endpoints are missing or invalid
    is **kept**, not dropped: it simply has no geometry yet, and the report says which ones
    so a person can fill them in.
    """
    segments = connection.execute(
        "SELECT id, label, start_lat, start_lon, end_lat, end_lon FROM road_segments ORDER BY id"
    ).fetchall()
    converted, without_geometry = 0, []
    for segment in segments:
        existing = connection.execute(
            "SELECT COUNT(*) FROM segment_points WHERE segment_id = ?", (segment["id"],)
        ).fetchone()[0]
        if existing:
            continue
        corners = [(segment["start_lat"], segment["start_lon"]), (segment["end_lat"], segment["end_lon"])]
        if all(geo.valid_coordinate(lat, lon) for lat, lon in corners):
            now = _now()
            for position, (latitude, longitude) in enumerate(corners):
                connection.execute(
                    "INSERT INTO segment_points (segment_id, position, latitude, longitude, accuracy_m, created_at) "
                    "VALUES (?, ?, ?, ?, NULL, ?)",
                    (segment["id"], position, float(latitude), float(longitude), now),
                )
            converted += 1
        else:
            without_geometry.append(f'{segment["id"]}: {segment["label"]}')
    # Printed only when something actually changed: a message on every start is noise, and
    # a segment that still has no geometry is shown on the roads page instead, where a
    # person can do something about it.
    without_tolerance = [
        f'{row["id"]}: {row["label"]}'
        for row in connection.execute("SELECT id, label, tolerance_m FROM road_segments ORDER BY id").fetchall()
        if row["tolerance_m"] is None
    ]
    if converted:
        print(f"segment geometry: {converted} segment(s) now have a two-point path")
    if without_tolerance:
        print(
            f"segment tolerance: {len(without_tolerance)} segment(s) have no stated tolerance, so no record can be "
            f"placed on them until one is given ({', '.join(without_tolerance)})"
        )
    return {"converted": converted, "without_geometry": without_geometry, "without_tolerance": without_tolerance}


def _migrate_legacy_defects(connection) -> int:
    """Copy the old location-keyed register into the defect register, once.

    Mapping, chosen so no row silently changes meaning: an old "open" row seen once
    becomes New and one seen again becomes Existing; an old "resolved" row becomes
    Confirmed Repaired, because in the old model only a person could resolve it. The
    old rows carry no coordinates, so the new rows start with no anchor and the
    register says so rather than inventing one.
    """
    rows = connection.execute("SELECT * FROM defects").fetchall()
    for row in rows:
        status = (
            "Confirmed Repaired"
            if row["status"] == "resolved"
            else ("New" if row["first_seen_at"] == row["last_seen_at"] else "Existing")
        )
        defect_uid = uuid.uuid5(uuid.NAMESPACE_URL, f"legacy:{row['location_key']}:{row['class_code']}").hex
        cursor = connection.execute(
            """
            INSERT OR IGNORE INTO defect_register (
                defect_uid, class_code, location_key, location_display,
                anchor_latitude, anchor_longitude, anchor_accuracy_m, anchor_source, anchor_inspection_id,
                status, first_seen_at, last_seen_at, last_inspection_id,
                severity_level, severity_score, priority_score, created_at
            ) VALUES (?, ?, ?, ?, NULL, NULL, NULL, NULL, NULL, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                defect_uid,
                row["class_code"],
                row["location_key"],
                row["location_display"],
                status,
                row["first_seen_at"],
                row["last_seen_at"],
                row["last_inspection_id"],
                row["severity_level"],
                row["severity_score"],
                row["priority_score"],
                _now(),
            ),
        )
        if cursor.rowcount:
            connection.execute(
                "INSERT INTO defect_events (defect_id, from_status, to_status, changed_at, changed_by, note) "
                "VALUES (?, NULL, ?, ?, 'migration', ?)",
                (
                    int(cursor.lastrowid),
                    status,
                    _now(),
                    f"migrated from the location-keyed register (was {row['status']!r}); no coordinate was recorded",
                ),
            )
    connection.execute("ALTER TABLE defects RENAME TO defects_legacy")
    return len(rows)


def _reasons_text(reasons) -> str:
    """The severity reasons as they are stored: one joined string.

    A bundle carries what the column holds, which is already joined. Joining it again
    would spread one reason over its own characters, which is what an import used to do.
    """
    if isinstance(reasons, str):
        return reasons
    return " | ".join(reasons or [])


def save_inspection(
    record: dict,
    detections: list[dict],
    db_path: Path | str | None = None,
    original_jpeg: bytes | None = None,
    annotated_jpeg: bytes | None = None,
    build_defects: bool = True,
) -> int:
    """Store one inspection with its detections, and return the new id.

    Everything is written in one transaction, so a record can never exist
    without its detections. Images are written only when bytes are supplied,
    which is what the opt-in checkbox controls.
    """
    created_at = record.get("created_at") or datetime.now(timezone.utc).isoformat(timespec="seconds")
    record_uid = record.get("record_uid") or uuid.uuid4().hex
    with connect(db_path) as connection:
        cursor = connection.execute(
            """
            INSERT INTO inspections (
                created_at, source_type, source_name, frame_index, location, model_weights,
                imgsz, conf_threshold, iou_threshold, image_width, image_height,
                detection_count, severity_level, severity_score, severity_reasons,
                recommendation, report_reference, road_type, priority_score, location_key,
                linked_inspection_id, survey_id, survey_position, latitude, longitude, gps_source, district,
                app_version, model_version, dataset_version, checkpoint_id, segment_id, created_by, quality_status, quality_json, privacy_json, record_uid, gps_accuracy_m, gps_fixed_at, bands_json, gps_judged_against
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                created_at,
                record["source_type"],
                record["source_name"],
                record.get("frame_index"),
                (record.get("location") or "").strip() or None,
                record.get("model_weights"),
                record.get("imgsz"),
                record.get("conf_threshold"),
                record.get("iou_threshold"),
                record.get("image_width"),
                record.get("image_height"),
                len(detections),
                record["severity_level"],
                record["severity_score"],
                _reasons_text(record.get("severity_reasons")),
                record.get("recommendation"),
                record.get("report_reference"),
                record.get("road_type"),
                record.get("priority_score"),
                normalise_location(record.get("location")),
                record.get("linked_inspection_id"),
                record.get("survey_id"),
                record.get("survey_position"),
                record.get("latitude"),
                record.get("longitude"),
                record.get("gps_source"),
                (record.get("district") or "").strip() or None,
                record.get("app_version"),
                record.get("model_version"),
                record.get("dataset_version"),
                record.get("checkpoint_id"),
                record.get("segment_id"),
                record.get("created_by"),
                record.get("quality_status"),
                record.get("quality_json"),
                record.get("privacy_json"),
                record_uid,
                record.get("gps_accuracy_m"),
                record.get("gps_fixed_at"),
                record.get("bands_json"),
                record.get("gps_judged_against"),
            ),
        )
        inspection_id = int(cursor.lastrowid)

        if detections:
            connection.executemany(
                """
                INSERT INTO detections (inspection_id, class_code, confidence, x1, y1, x2, y2, area_ratio, uid)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        inspection_id,
                        item["class_code"],
                        item["confidence"],
                        item["x1"],
                        item["y1"],
                        item["x2"],
                        item["y2"],
                        item["area_ratio"],
                        # A detection is never edited, so its content is its identity. Every
                        # detection gets one at birth, which is what lets a review recorded on
                        # another machine point at the same detection here.
                        item.get("uid") or detection_uid(record_uid, index, item),
                    )
                    for index, item in enumerate(detections)
                ],
            )

        if original_jpeg or annotated_jpeg:
            connection.execute(
                "INSERT OR REPLACE INTO inspection_images (inspection_id, original_jpeg, annotated_jpeg, stored_at) "
                "VALUES (?, ?, ?, ?)",
                (inspection_id, original_jpeg, annotated_jpeg, created_at),
            )

        # The report reference is filled in after the row exists, so a printed
        # report can always be matched back to its record.
        connection.execute(
            "UPDATE inspections SET report_reference = ? WHERE id = ?",
            (f"RIP-{created_at[:10].replace('-', '')}-{inspection_id:05d}", inspection_id),
        )

    # Keep the open-defect register current in the same call, so no code path can
    # save an inspection without it. A sync import passes build_defects=False when the
    # bundle carries the register itself: building it here as well would give the same
    # pothole a second identity on this machine.
    if build_defects:
        update_defect_register(inspection_id, db_path=db_path)
    # Where along the segment this record sits, if the segment has geometry and the fix has
    # an accuracy to judge it with. A refusal leaves both columns NULL.
    place_on_segment(inspection_id, db_path=db_path)
    return inspection_id


def list_inspections(
    limit: int = 50,
    severity: str | None = None,
    class_code: str | None = None,
    text: str | None = None,
    order: str = "newest",
    since: str | None = None,
    until: str | None = None,
    db_path: Path | str | None = None,
) -> list[dict]:
    """Inspection rows for the history page, with the filters it offers.

    ``order`` is "newest" for the history list or "severity" for the priority
    view the specification asks for, which puts the worst records first and
    breaks ties with the most recent.
    """
    clauses = []
    params: list = []
    if severity:
        clauses.append("i.severity_level = ?")
        params.append(severity)
    if class_code:
        clauses.append("EXISTS (SELECT 1 FROM detections d WHERE d.inspection_id = i.id AND d.class_code = ?)")
        params.append(class_code)
    if text:
        clauses.append("(i.location LIKE ? OR i.source_name LIKE ?)")
        params.extend([f"%{text}%", f"%{text}%"])
    # created_at is stored as an ISO 8601 UTC string, so a string comparison is
    # also a date comparison as long as the caller sends the same shape.
    if since:
        clauses.append("i.created_at >= ?")
        params.append(since)
    if until:
        clauses.append("i.created_at <= ?")
        params.append(until)

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    order_sql = (
        "ORDER BY CASE i.severity_level WHEN 'High' THEN 0 WHEN 'Medium' THEN 1 ELSE 2 END, "
        "i.severity_score DESC, i.created_at DESC"
        if order == "severity"
        else "ORDER BY i.created_at DESC, i.id DESC"
    )

    query = (
        "SELECT i.*, (SELECT COUNT(*) FROM inspection_images im WHERE im.inspection_id = i.id) AS has_image "
        f"FROM inspections i {where} {order_sql} LIMIT ?"
    )
    params.append(limit)

    with connect(db_path) as connection:
        rows = connection.execute(query, params).fetchall()
    return [dict(row) for row in rows]


def get_inspection(inspection_id: int, db_path: Path | str | None = None) -> dict | None:
    """One inspection with its detections attached."""
    with connect(db_path) as connection:
        row = connection.execute("SELECT * FROM inspections WHERE id = ?", (inspection_id,)).fetchone()
        if row is None:
            return None
        detection_rows = connection.execute(
            "SELECT * FROM detections WHERE inspection_id = ? ORDER BY confidence DESC", (inspection_id,)
        ).fetchall()
        image_row = connection.execute(
            "SELECT original_jpeg, annotated_jpeg FROM inspection_images WHERE inspection_id = ?", (inspection_id,)
        ).fetchone()
    record = dict(row)
    record["detections"] = [dict(item) for item in detection_rows]
    record["original_jpeg"] = bytes(image_row["original_jpeg"]) if image_row and image_row["original_jpeg"] else None
    record["annotated_jpeg"] = bytes(image_row["annotated_jpeg"]) if image_row and image_row["annotated_jpeg"] else None
    return record


def delete_inspection(
    inspection_id: int,
    db_path: Path | str | None = None,
    deleted_by: str | None = None,
) -> bool:
    """Remove one inspection. Returns True when a row was actually deleted.

    The delete is still a delete: the row goes and the file stays small. What is added
    is a tombstone, so the same record cannot be imported back from another machine on
    the next sync. A deletion is a fact, and facts travel.
    """
    with connect(db_path) as connection:
        row = connection.execute("SELECT record_uid FROM inspections WHERE id = ?", (inspection_id,)).fetchone()
        cursor = connection.execute("DELETE FROM inspections WHERE id = ?", (inspection_id,))
        if cursor.rowcount and row and row["record_uid"]:
            write_tombstone(connection, row["record_uid"], "inspections", deleted_by=deleted_by)
    return cursor.rowcount > 0


def device_id(db_path: Path | str | None = None) -> str:
    """This installation's identity, created once and then stable.

    Sync needs to say which machine a fact came from: not to decide anything by it, but
    so two machines can be told apart in the record and so a display order exists that
    does not depend on a clock that may be wrong.
    """
    with connect(db_path) as connection:
        row = connection.execute("SELECT id FROM device LIMIT 1").fetchone()
        if row:
            return row["id"]
        identifier = uuid.uuid4().hex
        connection.execute("INSERT INTO device (id, created_at) VALUES (?, ?)", (identifier, _now()))
        return identifier


def write_tombstone(
    connection,
    uid: str,
    table_name: str,
    deleted_by: str | None = None,
    device_id_value: str | None = None,
) -> None:
    """Record that a row with this uid is dead, so no import can bring it back."""
    connection.execute(
        "INSERT OR IGNORE INTO sync_tombstones (uid, table_name, deleted_at, deleted_by, device_id) "
        "VALUES (?, ?, ?, ?, ?)",
        (uid, table_name, _now(), (deleted_by or "").strip() or None, device_id_value),
    )


def tombstones(db_path: Path | str | None = None) -> list[dict]:
    with connect(db_path) as connection:
        return [dict(row) for row in connection.execute("SELECT * FROM sync_tombstones ORDER BY deleted_at")]


def is_tombstoned(uid: str, db_path: Path | str | None = None) -> bool:
    with connect(db_path) as connection:
        return connection.execute("SELECT 1 FROM sync_tombstones WHERE uid = ?", (uid,)).fetchone() is not None


def record_conflict(
    connection,
    kind: str,
    table_name: str,
    subject_uid: str,
    local: dict | None,
    incoming: dict | None,
    device_id_value: str | None = None,
) -> int:
    """Write down a disagreement, with both versions, and mark the subject contested.

    Nothing is overwritten by a conflict: the local row stays as it is, the incoming
    version is kept here so a person can compare them, and the subject is flagged so the
    interface can show it and the training export can leave it out.
    """
    import json as _json

    cursor = connection.execute(
        "INSERT INTO sync_conflicts (kind, table_name, subject_uid, local_json, incoming_json, detected_at, device_id) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            kind,
            table_name,
            subject_uid,
            _json.dumps(local, sort_keys=True, default=str) if local is not None else None,
            _json.dumps(incoming, sort_keys=True, default=str) if incoming is not None else None,
            _now(),
            device_id_value,
        ),
    )
    conflict_id = int(cursor.lastrowid)
    connection.execute(
        "INSERT OR IGNORE INTO sync_contested (subject_uid, table_name, kind, since, conflict_id) "
        "VALUES (?, ?, ?, ?, ?)",
        (subject_uid, table_name, kind, _now(), conflict_id),
    )
    return conflict_id


def contested_subjects(db_path: Path | str | None = None) -> list[dict]:
    with connect(db_path) as connection:
        return [dict(row) for row in connection.execute("SELECT * FROM sync_contested ORDER BY since")]


def sync_peers(db_path: Path | str | None = None) -> list[dict]:
    """The machines this one has imported a bundle from, newest first."""
    with connect(db_path) as connection:
        return [dict(row) for row in connection.execute(
            "SELECT * FROM sync_state ORDER BY last_bundle_at DESC, peer_device_id"
        )]


def sync_runs(limit: int = 50, db_path: Path | str | None = None) -> list[dict]:
    """Every import this machine has made, newest first, with its counts."""
    with connect(db_path) as connection:
        return [dict(row) for row in connection.execute(
            "SELECT * FROM sync_runs ORDER BY created_at DESC, id DESC LIMIT ?", (int(limit),)
        )]


def conflicts(db_path: Path | str | None = None, unresolved_only: bool = True) -> list[dict]:
    query = "SELECT * FROM sync_conflicts"
    if unresolved_only:
        query += " WHERE resolved_at IS NULL"
    query += " ORDER BY detected_at, id"
    with connect(db_path) as connection:
        return [dict(row) for row in connection.execute(query)]


def resolve_conflict(
    conflict_id: int,
    resolved_by: str,
    resolution: str,
    note: str | None = None,
    db_path: Path | str | None = None,
) -> bool:
    """Record a person's decision on a conflict and clear the contested flag.

    The decision is written, never inferred: who resolved it, which side they chose, and
    what they said. A conflict is not closed by a later import overwriting it.
    """
    with connect(db_path) as connection:
        row = connection.execute("SELECT * FROM sync_conflicts WHERE id = ?", (conflict_id,)).fetchone()
        if row is None or row["resolved_at"]:
            return False
        connection.execute(
            "UPDATE sync_conflicts SET resolved_at = ?, resolved_by = ?, resolution = ?, note = ? WHERE id = ?",
            (_now(), (resolved_by or "").strip() or "unknown", resolution, (note or "").strip() or None, conflict_id),
        )
        connection.execute("DELETE FROM sync_contested WHERE subject_uid = ?", (row["subject_uid"],))
    return True


def clear_history(db_path: Path | str | None = None) -> int:
    """Delete every inspection. Returns how many were removed."""
    with connect(db_path) as connection:
        cursor = connection.execute("DELETE FROM inspections")
    return cursor.rowcount


def location_summary(limit: int = 50, db_path: Path | str | None = None) -> list[dict]:
    """Locations with at least one inspection, worst first.

    This is the prioritisation view the specification asks for: which reported
    locations keep coming back, and how bad are they. The location is whatever
    the user typed, matched case-insensitively after trimming. No coordinates
    are invented and nothing is geocoded.
    """
    with connect(db_path) as connection:
        rows = connection.execute(
            """
            SELECT TRIM(location) AS location,
                   COUNT(*) AS inspections,
                   SUM(CASE WHEN severity_level = 'High' THEN 1 ELSE 0 END) AS high_count,
                   SUM(CASE WHEN severity_level = 'Medium' THEN 1 ELSE 0 END) AS medium_count,
                   MAX(severity_score) AS worst_score,
                   MAX(created_at) AS last_seen,
                   GROUP_CONCAT(DISTINCT severity_level) AS levels
            FROM inspections
            WHERE location IS NOT NULL AND TRIM(location) <> ''
            GROUP BY LOWER(TRIM(location))
            ORDER BY high_count DESC, worst_score DESC, inspections DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [dict(row) for row in rows]


def summary(db_path: Path | str | None = None) -> dict:
    """Aggregate numbers for the dashboard.

    Every figure is computed with SQL over the stored rows. Nothing here is a
    constant, so an empty database shows zeros rather than a plausible-looking
    demo number.
    """
    with connect(db_path) as connection:
        totals = connection.execute(
            """
            SELECT COUNT(*) AS inspections,
                   COALESCE(SUM(detection_count), 0) AS detections,
                   COALESCE(AVG(detection_count), 0) AS avg_detections,
                   COALESCE(AVG(severity_score), 0) AS avg_severity,
                   COALESCE(SUM(CASE WHEN severity_level = 'High' THEN 1 ELSE 0 END), 0) AS high_severity
            FROM inspections
            """
        ).fetchone()

        per_class = connection.execute(
            """
            SELECT d.class_code AS class_code, COUNT(*) AS count, AVG(d.confidence) AS avg_confidence
            FROM detections d JOIN inspections i ON i.id = d.inspection_id
            GROUP BY d.class_code ORDER BY count DESC
            """
        ).fetchall()

        per_severity = connection.execute(
            "SELECT severity_level, COUNT(*) AS count FROM inspections GROUP BY severity_level"
        ).fetchall()

        per_day = connection.execute(
            """
            SELECT substr(created_at, 1, 10) AS day, COUNT(*) AS inspections,
                   COALESCE(SUM(detection_count), 0) AS detections
            FROM inspections GROUP BY day ORDER BY day DESC LIMIT 14
            """
        ).fetchall()

        by_source = connection.execute(
            "SELECT source_type, COUNT(*) AS count FROM inspections GROUP BY source_type"
        ).fetchall()

        confidence_bins = connection.execute(
            """
            SELECT CAST(MIN(9, CAST(confidence * 10 AS INTEGER)) AS INTEGER) AS bin, COUNT(*) AS count
            FROM detections GROUP BY bin ORDER BY bin
            """
        ).fetchall()

    return {
        "inspections": totals["inspections"],
        "detections": totals["detections"],
        "avg_detections": round(totals["avg_detections"], 2),
        "avg_severity": round(totals["avg_severity"], 1),
        "high_severity": totals["high_severity"],
        "per_class": [dict(row) for row in per_class],
        "per_severity": {row["severity_level"]: row["count"] for row in per_severity},
        "per_day": [dict(row) for row in per_day][::-1],
        "by_source": {row["source_type"]: row["count"] for row in by_source},
        "confidence_bins": [dict(row) for row in confidence_bins],
    }


def normalise_location(text: str | None) -> str | None:
    """The matching key for a location: trimmed, lowercased, spaces collapsed.

    The inspector types a place name in their own words, so "Ring Road",
    "ring road " and "Ring  Road" have to mean the same place. The typed text is
    still stored as it was entered, for display; this key is only for matching,
    grouping and the defect register. Nothing is geocoded and no coordinates are
    invented.
    """
    if not text:
        return None
    collapsed = " ".join(str(text).split()).strip().lower()
    return collapsed or None


def list_locations(limit: int = 100, db_path: Path | str | None = None) -> list[dict]:
    """Previously used locations, most recently used first, for the picker.

    Returns both the display text and the normalised key so the interface can
    offer a choice without the inspector retyping a name.
    """
    with connect(db_path) as connection:
        rows = connection.execute(
            """
            SELECT location_key,
                   MAX(location) AS location_display,
                   COUNT(*) AS inspections,
                   MAX(created_at) AS last_used
            FROM inspections
            WHERE location_key IS NOT NULL
            GROUP BY location_key
            ORDER BY last_used DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [dict(row) for row in rows]


def inspections_at_location(location_key: str, limit: int = 20, db_path: Path | str | None = None) -> list[dict]:
    """Earlier inspections at one location, newest first, for before/after linking."""
    with connect(db_path) as connection:
        rows = connection.execute(
            "SELECT * FROM inspections WHERE location_key = ? ORDER BY created_at DESC, id DESC LIMIT ?",
            (location_key, limit),
        ).fetchall()
    return [dict(row) for row in rows]


def link_inspection(
    inspection_id: int,
    earlier_id: int,
    db_path: Path | str | None = None,
) -> dict:
    """Link a new inspection to an earlier one, and say what was not seen again.

    The rule, decided once and applied here so the interface cannot invent a
    different one: a defect recorded at the earlier inspection that this newer,
    linked inspection does not find becomes **Potentially Repaired**. It is not
    resolved and it is not repaired - losing sight of a defect is not evidence that
    somebody fixed it, and only a person with evidence can confirm a repair.

    Linking is deliberate: the application never guesses that two visits are the
    same road. A class that is still detected keeps its defect open, with a newer
    last-seen date.
    """
    from app import defects as register

    with connect(db_path) as connection:
        newer = connection.execute("SELECT * FROM inspections WHERE id = ?", (inspection_id,)).fetchone()
        earlier = connection.execute("SELECT * FROM inspections WHERE id = ?", (earlier_id,)).fetchone()
        if newer is None or earlier is None:
            raise ValueError("Both inspections must exist before they can be linked.")

        new_classes = {
            row["class_code"]
            for row in connection.execute(
                "SELECT DISTINCT class_code FROM detections WHERE inspection_id = ?", (inspection_id,)
            )
        }

        connection.execute(
            "UPDATE inspections SET linked_inspection_id = ? WHERE id = ?", (earlier_id, inspection_id)
        )

        not_seen: list[str] = []
        still_present: list[str] = []
        potentially_repaired: list[int] = []

        recorded = connection.execute(
            """
            SELECT DISTINCT d.* FROM defect_register d
              JOIN defect_visits v ON v.defect_id = d.id
             WHERE v.inspection_id = ? AND d.merged_into_id IS NULL
            """,
            (earlier_id,),
        ).fetchall()

        for defect in recorded:
            if defect["class_code"] in new_classes:
                still_present.append(defect["class_code"])
                connection.execute(
                    "UPDATE defect_register SET last_seen_at = ?, last_inspection_id = ? WHERE id = ?",
                    (newer["created_at"], inspection_id, defect["id"]),
                )
                continue
            not_seen.append(defect["class_code"])
            if defect["status"] in register.OPEN_STATUSES:
                register.append_event(
                    connection,
                    defect["id"],
                    defect["status"],
                    "Potentially Repaired",
                    "system",
                    note=f"not found in linked inspection {inspection_id}; nobody has confirmed a repair",
                )
                connection.execute(
                    "UPDATE defect_register SET status = 'Potentially Repaired' WHERE id = ?", (defect["id"],)
                )
                potentially_repaired.append(int(defect["id"]))

        if not recorded:
            earlier_classes = {
                row["class_code"]
                for row in connection.execute(
                    "SELECT DISTINCT class_code FROM detections WHERE inspection_id = ?", (earlier_id,)
                )
            }
            not_seen = sorted(earlier_classes - new_classes)
            still_present = sorted(earlier_classes & new_classes)

        connection.execute(
            "UPDATE inspections SET status = ? WHERE id = ?",
            ("resolved" if not_seen and not still_present else "open", earlier_id),
        )

    return {
        "linked_inspection_id": earlier_id,
        "not_seen_classes": not_seen,
        "still_present_classes": still_present,
        "potentially_repaired_defect_ids": potentially_repaired,
        "earlier_status": "resolved" if not_seen and not still_present else "open",
    }


def update_defect_register(inspection_id: int, db_path: Path | str | None = None) -> None:
    """Record this inspection's defects in the register.

    Thin wrapper over ``app.defects.register_inspection`` so the call site in
    ``save_inspection`` stays the same and no code path can store an inspection
    without updating the register.
    """
    from app import defects

    defects.register_inspection(inspection_id, db_path=db_path)


def open_defects(limit: int = 50, severity: str | None = None, db_path: Path | str | None = None) -> list[dict]:
    """Open defects (New, Existing, Under Review), oldest first, with their age."""
    from app import defects

    return defects.open_defects(limit=limit, severity=severity, db_path=db_path)


def defect_counts(db_path: Path | str | None = None) -> dict:
    """How many defects sit in each status, for the dashboard."""
    from app import defects

    return defects.defect_counts(db_path=db_path)


def get_defect(defect_id: int, db_path: Path | str | None = None) -> dict | None:
    from app import defects

    return defects.get_defect(defect_id, db_path=db_path)


def defect_history(defect_id: int, db_path: Path | str | None = None) -> list[dict]:
    """Every status change for one defect, oldest first. Append-only."""
    from app import defects

    return defects.history_for(defect_id, db_path=db_path)


def defect_visits(defect_id: int, db_path: Path | str | None = None) -> list[dict]:
    """Every inspection that recorded this defect, with how it was matched."""
    from app import defects

    return defects.visits_for(defect_id, db_path=db_path)


def defect_proposals(inspection_id: int, db_path: Path | str | None = None) -> list[dict]:
    """Near misses a person should look at before accepting this inspection's defects."""
    from app import defects

    return defects.proposals_for_inspection(inspection_id, db_path=db_path)


def link_defect(
    defect_id: int,
    inspection_id: int,
    matched_by: str,
    note: str | None = None,
    db_path: Path | str | None = None,
) -> dict:
    """Attach an inspection to an existing defect because a person said they match."""
    from app import defects

    return defects.link_manually(defect_id, inspection_id, matched_by, note=note, db_path=db_path)


def set_defect_status(
    defect_id: int,
    status: str,
    changed_by: str,
    note: str | None = None,
    evidence: str | None = None,
    db_path: Path | str | None = None,
) -> dict:
    """Move a defect to another status, appending the change to its history."""
    from app import defects

    return defects.set_status(defect_id, status, changed_by, note=note, evidence=evidence, db_path=db_path)


def all_defects(status: str | None = None, limit: int = 200, db_path: Path | str | None = None) -> list[dict]:
    from app import defects

    return defects.all_defects(status=status, limit=limit, db_path=db_path)


# ---------------------------------------------------------------------------
# surveys: one pass along one road
# ---------------------------------------------------------------------------

def create_survey(
    name: str,
    location: str | None = None,
    road_type: str | None = None,
    notes: str | None = None,
    db_path: Path | str | None = None,
) -> int:
    """Create a survey and return its id.

    A survey is deliberately thin: a name, where it was, and what kind of road.
    Everything measured about it is derived from the inspections linked to it, so
    the summary can never disagree with the records behind it.
    """
    clean_name = (name or "").strip()
    if not clean_name:
        raise ValueError("A survey needs a name.")
    with connect(db_path) as connection:
        cursor = connection.execute(
            "INSERT INTO surveys (name, location, location_key, road_type, notes, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (
                clean_name,
                (location or "").strip() or None,
                normalise_location(location),
                road_type,
                (notes or "").strip() or None,
                datetime.now(timezone.utc).isoformat(timespec="seconds"),
            ),
        )
        return int(cursor.lastrowid)


def list_surveys(limit: int = 50, db_path: Path | str | None = None) -> list[dict]:
    """Every survey with how many inspections it holds, newest first."""
    with connect(db_path) as connection:
        rows = connection.execute(
            """
            SELECT s.*, COUNT(i.id) AS inspection_count,
                   COALESCE(SUM(i.detection_count), 0) AS detection_count
            FROM surveys s
            LEFT JOIN inspections i ON i.survey_id = s.id
            GROUP BY s.id
            ORDER BY s.id DESC
            LIMIT ?
            """,
            (int(limit),),
        ).fetchall()
    return [dict(row) for row in rows]


def get_survey(survey_id: int, db_path: Path | str | None = None) -> dict | None:
    with connect(db_path) as connection:
        row = connection.execute("SELECT * FROM surveys WHERE id = ?", (int(survey_id),)).fetchone()
    return dict(row) if row else None


def survey_inspections(survey_id: int, db_path: Path | str | None = None) -> list[dict]:
    """The inspections in one survey, in the order they were analysed."""
    with connect(db_path) as connection:
        rows = connection.execute(
            """
            SELECT id, report_reference, created_at, source_name, survey_position,
                   detection_count, severity_level, severity_score, priority_score, road_type
            FROM inspections
            WHERE survey_id = ?
            ORDER BY COALESCE(survey_position, 999999), id
            """,
            (int(survey_id),),
        ).fetchall()
    return [dict(row) for row in rows]


def survey_summary(survey_id: int, db_path: Path | str | None = None) -> dict:
    """Everything the survey page reports, computed from the stored records.

    Nothing here is estimated: every number is a COUNT, SUM or MAX over rows that
    were written when the images were analysed.
    """
    with connect(db_path) as connection:
        survey = connection.execute("SELECT * FROM surveys WHERE id = ?", (int(survey_id),)).fetchone()
        if survey is None:
            return {}
        totals = connection.execute(
            """
            SELECT COUNT(*) AS images,
                   COALESCE(SUM(detection_count), 0) AS detections,
                   COALESCE(MAX(severity_score), 0) AS worst_severity_score,
                   COALESCE(MAX(priority_score), 0) AS top_priority,
                   MIN(created_at) AS first_at,
                   MAX(created_at) AS last_at
            FROM inspections WHERE survey_id = ?
            """,
            (int(survey_id),),
        ).fetchone()
        per_class = connection.execute(
            """
            SELECT d.class_code, COUNT(*) AS count
            FROM detections d JOIN inspections i ON i.id = d.inspection_id
            WHERE i.survey_id = ?
            GROUP BY d.class_code ORDER BY count DESC
            """,
            (int(survey_id),),
        ).fetchall()
        per_severity = connection.execute(
            """
            SELECT severity_level, COUNT(*) AS count
            FROM inspections WHERE survey_id = ?
            GROUP BY severity_level
            """,
            (int(survey_id),),
        ).fetchall()
        worst = connection.execute(
            """
            SELECT id, report_reference, source_name, severity_level, severity_score
            FROM inspections WHERE survey_id = ?
            ORDER BY severity_score DESC, id ASC LIMIT 1
            """,
            (int(survey_id),),
        ).fetchone()
    return {
        "survey": dict(survey),
        "images": totals["images"],
        "detections": totals["detections"],
        "per_class": [dict(row) for row in per_class],
        "per_severity": {row["severity_level"]: row["count"] for row in per_severity},
        "worst_severity_score": totals["worst_severity_score"],
        "top_priority": totals["top_priority"],
        "first_at": totals["first_at"],
        "last_at": totals["last_at"],
        "worst": dict(worst) if worst else None,
    }


# ---------------------------------------------------------------------------
# geography: where the inspections are, and where they are not
# ---------------------------------------------------------------------------

def geo_points(
    limit: int = 5000,
    severity: str | None = None,
    class_code: str | None = None,
    district: str | None = None,
    since: str | None = None,
    until: str | None = None,
    db_path: Path | str | None = None,
) -> list[dict]:
    """Inspections that have a coordinate, newest first, with the map's filters.

    Only rows with a real coordinate come back. The caller reports the rest as
    "no position recorded" rather than the map quietly omitting them.

    The filters are the same ones the history page offers, so the two views cannot
    disagree about what "High severity since Monday" means.
    """
    clauses = ["latitude IS NOT NULL", "longitude IS NOT NULL"]
    params: list = []
    if severity:
        clauses.append("severity_level = ?")
        params.append(severity)
    if class_code:
        clauses.append("EXISTS (SELECT 1 FROM detections d WHERE d.inspection_id = inspections.id AND d.class_code = ?)")
        params.append(class_code)
    if district:
        clauses.append("district = ?")
        params.append(district)
    if since:
        clauses.append("created_at >= ?")
        params.append(since)
    if until:
        clauses.append("created_at <= ?")
        params.append(until)
    params.append(int(limit))

    with connect(db_path) as connection:
        rows = connection.execute(
            f"""
            SELECT id, report_reference, created_at, source_name, location, district,
                   latitude, longitude, gps_source, gps_accuracy_m, gps_fixed_at, detection_count,
                   severity_level, severity_score, priority_score, road_type
            FROM inspections
            WHERE {' AND '.join(clauses)}
            ORDER BY id DESC
            LIMIT ?
            """,
            tuple(params),
        ).fetchall()
    return [dict(row) for row in rows]


def geo_summary(db_path: Path | str | None = None) -> dict:
    """How many inspections have a position, how many do not, and their bounds."""
    with connect(db_path) as connection:
        row = connection.execute(
            """
            SELECT COUNT(*) AS total,
                   SUM(CASE WHEN latitude IS NOT NULL AND longitude IS NOT NULL THEN 1 ELSE 0 END) AS positioned,
                   SUM(CASE WHEN latitude IS NOT NULL AND longitude IS NOT NULL
                             AND gps_accuracy_m IS NOT NULL THEN 1 ELSE 0 END) AS with_accuracy,
                   SUM(CASE WHEN gps_fixed_at IS NOT NULL THEN 1 ELSE 0 END) AS with_fix_time,
                   MIN(latitude) AS min_lat, MAX(latitude) AS max_lat,
                   MIN(longitude) AS min_lon, MAX(longitude) AS max_lon
            FROM inspections
            """
        ).fetchone()
    positioned = int(row["positioned"] or 0)
    return {
        "total": int(row["total"] or 0),
        "positioned": positioned,
        "missing": int(row["total"] or 0) - positioned,
        "with_accuracy": int(row["with_accuracy"] or 0),
        "without_accuracy": positioned - int(row["with_accuracy"] or 0),
        "with_fix_time": int(row["with_fix_time"] or 0),
        "min_lat": row["min_lat"],
        "max_lat": row["max_lat"],
        "min_lon": row["min_lon"],
        "max_lon": row["max_lon"],
    }


def district_counts(db_path: Path | str | None = None) -> list[dict]:
    """Inspections and defects per district, where a district was recorded.

    The district is typed by the inspector, not geocoded: there is no offline
    boundary file in this project, and inventing one would put a road in the wrong
    district. Rows without a district are counted under "not given" so the totals
    still add up.
    """
    with connect(db_path) as connection:
        rows = connection.execute(
            """
            SELECT COALESCE(NULLIF(TRIM(district), ''), 'not given') AS district,
                   COUNT(*) AS inspections,
                   COALESCE(SUM(detection_count), 0) AS defects,
                   COALESCE(MAX(severity_score), 0) AS worst_severity,
                   SUM(CASE WHEN latitude IS NOT NULL THEN 1 ELSE 0 END) AS positioned
            FROM inspections
            GROUP BY 1
            ORDER BY defects DESC
            """
        ).fetchall()
    return [dict(row) for row in rows]


# ---------------------------------------------------------------------------
# road condition: one row per road, from its inspections
# ---------------------------------------------------------------------------

def road_profiles(db_path: Path | str | None = None) -> list[dict]:
    """Per road (normalised location), the per-inspection facts the index needs.

    One query for the inspections and one for their detections, joined in Python,
    so the index is computed from the same rows every other page shows. A road is
    the normalised location key, which is how the defect register already groups
    them; inspections with no location are grouped under an empty key and reported
    separately rather than being dropped.
    """
    with connect(db_path) as connection:
        inspections = connection.execute(
            """
            SELECT id, location_key, location, severity_score, detection_count, created_at, survey_id,
                   segment_id, along_m
            FROM inspections
            ORDER BY id
            """
        ).fetchall()
        detections = connection.execute(
            """
            SELECT inspection_id, class_code, COUNT(*) AS count, COALESCE(SUM(area_ratio), 0) AS area_share
            FROM detections
            GROUP BY inspection_id, class_code
            """
        ).fetchall()

    by_inspection: dict[int, dict] = {}
    for row in detections:
        entry = by_inspection.setdefault(int(row["inspection_id"]), {"counts": {}, "area": 0.0})
        entry["counts"][row["class_code"]] = int(row["count"])
        entry["area"] += float(row["area_share"])

    roads: dict[str, dict] = {}
    for row in inspections:
        key = row["location_key"] or ""
        road = roads.setdefault(
            key,
            {"location_key": key, "location_display": row["location"] or "no location given", "inspections": []},
        )
        detail = by_inspection.get(int(row["id"]), {"counts": {}, "area": 0.0})
        road["inspections"].append(
            {
                "id": int(row["id"]),
                "class_counts": detail["counts"],
                "area_share": detail["area"],
                "severity_score": float(row["severity_score"] or 0.0),
                "created_at": row["created_at"],
                "detection_count": int(row["detection_count"] or 0),
                "survey_id": row["survey_id"],
                "segment_id": row["segment_id"],
                "along_m": row["along_m"],
            }
        )
    return sorted(roads.values(), key=lambda road: road["location_key"])


def gps_source_counts(db_path: Path | str | None = None) -> list[dict]:
    """How many positioned inspections came from each provenance value.

    Counted over positioned rows only: a record with no coordinate has no source to
    report, and mixing the two would make the table add up to more than the map shows.
    """
    with connect(db_path) as connection:
        rows = connection.execute(
            """
            SELECT COALESCE(NULLIF(TRIM(gps_source), ''), '') AS gps_source, COUNT(*) AS inspections
            FROM inspections
            WHERE latitude IS NOT NULL AND longitude IS NOT NULL
            GROUP BY 1
            ORDER BY inspections DESC
            """
        ).fetchall()
    return [dict(row) for row in rows]


def road_history(location_key: str, db_path: Path | str | None = None) -> list[dict]:
    """Every inspection at one road, oldest first, with its class presence.

    This is what a trend needs: one row per inspection with when it happened, how bad
    it was, and which classes were detected in it. The class list comes from the
    detections table, so it is the same evidence the register and the reports use.
    """
    with connect(db_path) as connection:
        inspections = connection.execute(
            """
            SELECT id, report_reference, created_at, source_name, severity_level, severity_score,
                   priority_score, detection_count, road_type,
                   checkpoint_id, model_version, dataset_version, app_version
            FROM inspections
            WHERE COALESCE(location_key, '') = ?
            ORDER BY id
            """,
            (location_key or "",),
        ).fetchall()
        rows = connection.execute(
            """
            SELECT i.id AS inspection_id, d.class_code, COUNT(*) AS count
            FROM inspections i JOIN detections d ON d.inspection_id = i.id
            WHERE COALESCE(i.location_key, '') = ?
            GROUP BY i.id, d.class_code
            """,
            (location_key or "",),
        ).fetchall()

    per_inspection: dict[int, dict[str, int]] = {}
    for row in rows:
        per_inspection.setdefault(int(row["inspection_id"]), {})[row["class_code"]] = int(row["count"])

    history = []
    for row in inspections:
        item = dict(row)
        item["class_counts"] = per_inspection.get(int(row["id"]), {})
        item["area_share"] = 0.0
        history.append(item)
    return history


def class_change(history: list[dict]) -> list[dict]:
    """Which classes are new, still there, or no longer detected since the last visit.

    "No longer detected" is exactly that and nothing more. It is **not** "repaired":
    the model failing to find a defect is not evidence that somebody fixed it, and
    only a person can confirm a repair. The interface repeats that sentence.
    """
    if len(history) < 2:
        # With one inspection there is no earlier visit to compare against, so
        # calling everything new would invent a change nobody observed.
        return []
    latest = history[-1]
    earlier = history[:-1]
    latest_counts = latest.get("class_counts") or {}
    classes = sorted({code for item in history for code in (item.get("class_counts") or {})})

    changes = []
    for code in classes:
        seen_before = [item for item in earlier if code in (item.get("class_counts") or {})]
        in_latest = code in latest_counts
        if in_latest and not seen_before:
            status = "new"
        elif in_latest and seen_before:
            status = "persisting"
        elif not in_latest and seen_before:
            status = "not detected in the latest inspection"
        else:
            continue
        changes.append(
            {
                "class_code": code,
                "status": status,
                "in_latest": int(latest_counts.get(code, 0)),
                "earlier_inspections": len(seen_before),
                "first_seen": seen_before[0]["created_at"] if seen_before else latest["created_at"],
                "last_seen_before": seen_before[-1]["created_at"] if seen_before else None,
            }
        )
    return changes


# ---------------------------------------------------------------------------
# roads and segments: a durable identity for a stretch of road
# ---------------------------------------------------------------------------

def create_road(
    name: str,
    district: str | None = None,
    road_type: str | None = None,
    notes: str | None = None,
    db_path: Path | str | None = None,
) -> int:
    """Create a road, or return the existing one with the same normalised name.

    Returning the existing id rather than failing keeps the interface simple: typing a
    road that already exists selects it instead of raising an error, and the unique
    key on the normalised name is what stops two spellings becoming two roads.
    """
    clean = (name or "").strip()
    if not clean:
        raise ValueError("A road needs a name.")
    key = normalise_location(clean) or clean.lower()
    with connect(db_path) as connection:
        existing = connection.execute("SELECT id FROM roads WHERE name_key = ?", (key,)).fetchone()
        if existing:
            return int(existing["id"])
        cursor = connection.execute(
            "INSERT INTO roads (name, name_key, district, road_type, notes, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (
                clean,
                key,
                (district or "").strip() or None,
                road_type,
                (notes or "").strip() or None,
                datetime.now(timezone.utc).isoformat(timespec="seconds"),
            ),
        )
        return int(cursor.lastrowid)


def create_segment(
    road_id: int,
    label: str,
    start: tuple[float, float] | None = None,
    end: tuple[float, float] | None = None,
    notes: str | None = None,
    db_path: Path | str | None = None,
) -> int:
    """Add a segment to a road. Coordinates are optional and never invented."""
    clean = (label or "").strip()
    if not clean:
        raise ValueError("A segment needs a label.")
    with connect(db_path) as connection:
        cursor = connection.execute(
            """
            INSERT INTO road_segments (road_id, label, start_lat, start_lon, end_lat, end_lon, notes, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                int(road_id),
                clean,
                start[0] if start else None,
                start[1] if start else None,
                end[0] if end else None,
                end[1] if end else None,
                (notes or "").strip() or None,
                datetime.now(timezone.utc).isoformat(timespec="seconds"),
            ),
        )
        return int(cursor.lastrowid)


def list_roads(db_path: Path | str | None = None) -> list[dict]:
    """Every road with its segment count and how many inspections point at it."""
    with connect(db_path) as connection:
        rows = connection.execute(
            """
            SELECT r.*,
                   (SELECT COUNT(*) FROM road_segments s WHERE s.road_id = r.id) AS segments,
                   (SELECT COUNT(*) FROM inspections i WHERE i.segment_id IN
                        (SELECT id FROM road_segments s WHERE s.road_id = r.id)) AS inspections
            FROM roads r
            ORDER BY r.name
            """
        ).fetchall()
    return [dict(row) for row in rows]


def list_segments(road_id: int | None = None, db_path: Path | str | None = None) -> list[dict]:
    """Segments, optionally for one road, with how many inspections each holds."""
    with connect(db_path) as connection:
        if road_id is None:
            rows = connection.execute(
                """
                SELECT s.*, r.name AS road_name,
                       (SELECT COUNT(*) FROM inspections i WHERE i.segment_id = s.id) AS inspections
                FROM road_segments s JOIN roads r ON r.id = s.road_id
                ORDER BY r.name, s.label
                """
            ).fetchall()
        else:
            rows = connection.execute(
                """
                SELECT s.*, r.name AS road_name,
                       (SELECT COUNT(*) FROM inspections i WHERE i.segment_id = s.id) AS inspections
                FROM road_segments s JOIN roads r ON r.id = s.road_id
                WHERE s.road_id = ?
                ORDER BY s.label
                """,
                (int(road_id),),
            ).fetchall()
    return [dict(row) for row in rows]


def segment_history(segment_id: int, db_path: Path | str | None = None) -> list[dict]:
    """Inspections attached to one segment, oldest first, with their classes."""
    with connect(db_path) as connection:
        inspections = connection.execute(
            """
            SELECT id, report_reference, created_at, source_name, severity_level, severity_score,
                   priority_score, detection_count, road_type,
                   checkpoint_id, model_version, dataset_version, app_version
            FROM inspections WHERE segment_id = ? ORDER BY id
            """,
            (int(segment_id),),
        ).fetchall()
        rows = connection.execute(
            """
            SELECT d.inspection_id, d.class_code, COUNT(*) AS count
            FROM detections d JOIN inspections i ON i.id = d.inspection_id
            WHERE i.segment_id = ? GROUP BY d.inspection_id, d.class_code
            """,
            (int(segment_id),),
        ).fetchall()
    per_inspection: dict[int, dict[str, int]] = {}
    for row in rows:
        per_inspection.setdefault(int(row["inspection_id"]), {})[row["class_code"]] = int(row["count"])
    history = []
    for row in inspections:
        item = dict(row)
        item["class_counts"] = per_inspection.get(int(row["id"]), {})
        item["area_share"] = 0.0
        history.append(item)
    return history


# ---------------------------------------------------------------------------
# human review: decisions kept apart from the model's own output
# ---------------------------------------------------------------------------

REVIEW_ACTIONS = (
    "confirm",
    "reject",
    "correct_class",
    "adjust_box",
    "note",
    "approve_record",
    "confirm_repair",
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _append_review(
    connection,
    inspection_id: int | None,
    detection_id: int | None,
    action: str,
    reviewer: str,
    before: dict | None,
    after: dict | None,
    note: str | None,
) -> int:
    """Write one audit row. Every review action goes through here, so no decision can
    be made without leaving a trace of who made it and what changed."""
    cursor = connection.execute(
        """
        INSERT INTO reviews (inspection_id, detection_id, action, reviewer, created_at, before_json, after_json, note)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            inspection_id,
            detection_id,
            action,
            (reviewer or "unknown").strip() or "unknown",
            _now(),
            json.dumps(before, sort_keys=True) if before is not None else None,
            json.dumps(after, sort_keys=True) if after is not None else None,
            (note or "").strip() or None,
        ),
    )
    return int(cursor.lastrowid)


def review_detection(
    detection_id: int,
    status: str,
    reviewer: str,
    class_code: str | None = None,
    box: tuple[float, float, float, float] | None = None,
    note: str | None = None,
    db_path: Path | str | None = None,
) -> int:
    """Record a reviewer's decision about one detection.

    The detection row itself is never modified: the decision, the corrected class and
    any corrected box live in ``detection_reviews``. That separation is what lets the
    model's original output be audited later, and it is why a correction cannot leak
    into training by accident.
    """
    if status not in {"confirmed", "rejected", "corrected"}:
        raise ValueError("A detection review must be confirmed, rejected or corrected.")
    with connect(db_path) as connection:
        detection = connection.execute(
            "SELECT * FROM detections WHERE id = ?", (int(detection_id),)
        ).fetchone()
        if detection is None:
            raise ValueError("That detection does not exist.")
        before = dict(detection)
        connection.execute(
            """
            INSERT INTO detection_reviews (detection_id, status, class_code, x1, y1, x2, y2, reviewer, reviewed_at, note)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(detection_id) DO UPDATE SET
                status = excluded.status, class_code = excluded.class_code,
                x1 = excluded.x1, y1 = excluded.y1, x2 = excluded.x2, y2 = excluded.y2,
                reviewer = excluded.reviewer, reviewed_at = excluded.reviewed_at, note = excluded.note
            """,
            (
                int(detection_id),
                status,
                class_code,
                box[0] if box else None,
                box[1] if box else None,
                box[2] if box else None,
                box[3] if box else None,
                (reviewer or "unknown").strip() or "unknown",
                _now(),
                (note or "").strip() or None,
            ),
        )
        action = "confirm" if status == "confirmed" else "reject" if status == "rejected" else (
            "adjust_box" if box else "correct_class"
        )
        after = {"status": status, "class_code": class_code, "box": list(box) if box else None, "note": note}
        return _append_review(
            connection, int(before["inspection_id"]), int(detection_id), action, reviewer, before, after, note
        )


def approve_record(inspection_id: int, reviewer: str, note: str | None = None,
                   db_path: Path | str | None = None) -> int:
    """Mark a record as reviewed and approved by a named person."""
    with connect(db_path) as connection:
        record = connection.execute("SELECT * FROM inspections WHERE id = ?", (int(inspection_id),)).fetchone()
        if record is None:
            raise ValueError("That inspection does not exist.")
        connection.execute("UPDATE inspections SET status = 'reviewed' WHERE id = ?", (int(inspection_id),))
        return _append_review(
            connection, int(inspection_id), None, "approve_record", reviewer,
            {"status": record["status"]}, {"status": "reviewed"}, note,
        )


def add_note(inspection_id: int, reviewer: str, note: str, db_path: Path | str | None = None) -> int:
    """Attach a reviewer's note to a record, as an audit row."""
    if not (note or "").strip():
        raise ValueError("A note needs some text.")
    with connect(db_path) as connection:
        return _append_review(connection, int(inspection_id), None, "note", reviewer, None, None, note)


def reviews_for(inspection_id: int, db_path: Path | str | None = None) -> list[dict]:
    """The audit trail for one record, oldest first."""
    with connect(db_path) as connection:
        rows = connection.execute(
            "SELECT * FROM reviews WHERE inspection_id = ? ORDER BY id", (int(inspection_id),)
        ).fetchall()
    return [dict(row) for row in rows]


def detection_reviews_for(inspection_id: int, db_path: Path | str | None = None) -> dict[int, dict]:
    """The current review decision per detection, keyed by detection id."""
    with connect(db_path) as connection:
        rows = connection.execute(
            """
            SELECT r.* FROM detection_reviews r
            JOIN detections d ON d.id = r.detection_id
            WHERE d.inspection_id = ?
            """,
            (int(inspection_id),),
        ).fetchall()
    return {int(row["detection_id"]): dict(row) for row in rows}


def confirm_repair(
    defect_id: int,
    reviewer: str,
    note: str,
    evidence: str,
    db_path: Path | str | None = None,
) -> int:
    """A person states that a defect has actually been repaired, with evidence.

    This is the only path that turns a defect into Confirmed Repaired, and it needs
    more than a click: the note says what was done and the evidence says how it was
    verified. The model not detecting a class is not evidence of a repair. The status
    change is appended to the defect's own history and the action is also written to
    the review audit trail, so both records agree.
    """
    from app import defects as register

    if not (evidence or "").strip():
        raise ValueError("A confirmed repair needs evidence: what was seen, a crew report, or a photo of the repair.")
    if not (note or "").strip():
        raise ValueError("A confirmed repair needs a note saying what was done.")
    if not (reviewer or "").strip():
        raise ValueError("A confirmed repair needs the name of the person confirming it.")

    change = register.confirm_repair(defect_id, reviewer, note, evidence, db_path=db_path)
    with connect(db_path) as connection:
        row = connection.execute("SELECT * FROM defect_register WHERE id = ?", (defect_id,)).fetchone()
        before = dict(row) if row else {}
        after = {"status": change["to_status"], "reviewer": reviewer, "note": note, "evidence": evidence}
        return _append_review(connection, None, None, "confirm_repair", reviewer, before, after, note)


def verified_training_rows(db_path: Path | str | None = None) -> list[dict]:
    """Detections a person has confirmed, in a form a training set could use.

    Deliberately narrow: only detections whose review status is ``confirmed``, with a
    named reviewer. Rejected and corrected rows are excluded, because a correction is a
    claim about the model that has not been verified against a second reviewer, and
    nothing here is exported automatically - a training run must ask for this list.
    """
    with connect(db_path) as connection:
        rows = connection.execute(
            """
            SELECT d.id AS detection_id, d.inspection_id, d.class_code, d.confidence,
                   d.x1, d.y1, d.x2, d.y2, i.source_name, r.reviewer, r.reviewed_at
            FROM detection_reviews r
            JOIN detections d ON d.id = r.detection_id
            JOIN inspections i ON i.id = d.inspection_id
            WHERE r.status = 'confirmed' AND r.reviewer IS NOT NULL AND TRIM(r.reviewer) <> ''
              AND COALESCE(d.uid, '') NOT IN (SELECT subject_uid FROM sync_contested)
              AND COALESCE(i.record_uid, '') NOT IN (SELECT subject_uid FROM sync_contested)
            ORDER BY r.reviewed_at
            """
        ).fetchall()
    return [dict(row) for row in rows]


def training_export(db_path: Path | str | None = None) -> dict:
    """The confirmed detections, with a manifest saying what was withheld and why.

    A contested decision is not a label. When two machines disagree about a detection, the
    row stays out of the export until a person settles it, and the count travels with the
    export so nobody has to guess why the number is smaller than the confirmed total.
    """
    rows = verified_training_rows(db_path=db_path)
    with connect(db_path) as connection:
        contested = connection.execute("SELECT COUNT(*) FROM sync_contested").fetchone()[0]
        confirmed = connection.execute(
            "SELECT COUNT(*) FROM detection_reviews WHERE status = 'confirmed' AND reviewer IS NOT NULL "
            "AND TRIM(reviewer) <> ''"
        ).fetchone()[0]
    return {
        "rows": rows,
        "confirmed_total": int(confirmed),
        "withheld_contested": int(confirmed) - len(rows),
        "contested_subjects": int(contested),
        "reason": (
            "A detection is withheld when two machines recorded different decisions for it. "
            "A contested decision is not a label; a person has to resolve it first."
        ),
    }


# ---------------------------------------------------------------------------
# risk alerts: a maintenance priority with a status, and a history of it
# ---------------------------------------------------------------------------

ALERT_STATUSES = ("Pending", "Under Review", "Action Required", "Resolved")


def create_alert(
    location_key: str,
    severity_level: str,
    location_display: str | None = None,
    class_code: str | None = None,
    priority_score: float | None = None,
    title: str | None = None,
    detail: str | None = None,
    source_inspection_id: int | None = None,
    created_by: str = "system",
    db_path: Path | str | None = None,
) -> int:
    """Raise an alert at a place, starting in Pending, and log its creation."""
    with connect(db_path) as connection:
        now = _now()
        cursor = connection.execute(
            """
            INSERT INTO alerts (location_key, location_display, class_code, severity_level, priority_score,
                                status, title, detail, source_inspection_id, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, 'Pending', ?, ?, ?, ?, ?)
            """,
            (
                location_key,
                location_display,
                class_code,
                severity_level,
                priority_score,
                title,
                detail,
                source_inspection_id,
                now,
                now,
            ),
        )
        alert_id = int(cursor.lastrowid)
        connection.execute(
            "INSERT INTO alert_events (alert_id, from_status, to_status, changed_by, changed_at, note) "
            "VALUES (?, NULL, 'Pending', ?, ?, ?)",
            (alert_id, (created_by or "system").strip(), now, "alert raised"),
        )
        return alert_id


def update_alert_status(
    alert_id: int,
    status: str,
    changed_by: str,
    note: str | None = None,
    db_path: Path | str | None = None,
) -> None:
    """Move an alert to another status, appending to its history.

    A status change without a person's name is refused: an alert that moved to
    "Resolved" with nobody's name against it is not an audit trail.
    """
    if status not in ALERT_STATUSES:
        raise ValueError(f"Status must be one of {', '.join(ALERT_STATUSES)}.")
    if not (changed_by or "").strip():
        raise ValueError("A status change needs the name of the person making it.")
    with connect(db_path) as connection:
        row = connection.execute("SELECT * FROM alerts WHERE id = ?", (int(alert_id),)).fetchone()
        if row is None:
            raise ValueError("That alert does not exist.")
        now = _now()
        connection.execute(
            "UPDATE alerts SET status = ?, updated_at = ? WHERE id = ?", (status, now, int(alert_id))
        )
        connection.execute(
            "INSERT INTO alert_events (alert_id, from_status, to_status, changed_by, changed_at, note) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (int(alert_id), row["status"], status, changed_by.strip(), now, (note or "").strip() or None),
        )


def list_alerts(status: str | None = None, limit: int = 200, db_path: Path | str | None = None) -> list[dict]:
    """Alerts, newest first, optionally filtered by status."""
    with connect(db_path) as connection:
        if status:
            rows = connection.execute(
                "SELECT * FROM alerts WHERE status = ? ORDER BY id DESC LIMIT ?", (status, int(limit))
            ).fetchall()
        else:
            rows = connection.execute("SELECT * FROM alerts ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()
    return [dict(row) for row in rows]


def alert_events(alert_id: int, db_path: Path | str | None = None) -> list[dict]:
    """The status history of one alert, oldest first."""
    with connect(db_path) as connection:
        rows = connection.execute(
            "SELECT * FROM alert_events WHERE alert_id = ? ORDER BY id", (int(alert_id),)
        ).fetchall()
    return [dict(row) for row in rows]


def alert_counts(db_path: Path | str | None = None) -> dict:
    """How many alerts sit in each status."""
    with connect(db_path) as connection:
        rows = connection.execute("SELECT status, COUNT(*) AS count FROM alerts GROUP BY status").fetchall()
    counts = {status: 0 for status in ALERT_STATUSES}
    for row in rows:
        counts[row["status"]] = int(row["count"])
    return counts


def alert_candidates(db_path: Path | str | None = None) -> list[dict]:
    """High-severity inspections at a place that has no open alert yet.

    Candidates are suggestions, not alerts: somebody presses the button that raises
    them, so the register never fills itself with things nobody agreed to.
    """
    with connect(db_path) as connection:
        rows = connection.execute(
            """
            SELECT i.id, i.report_reference, i.created_at, i.location, i.location_key,
                   i.severity_level, i.severity_score, i.priority_score, i.detection_count
            FROM inspections i
            WHERE i.severity_level = 'High'
              AND NOT EXISTS (
                  SELECT 1 FROM alerts a
                  WHERE a.location_key = COALESCE(i.location_key, '')
                    AND a.status <> 'Resolved'
              )
            -- Records with a named place come first: an alert whose place reads
            -- "unrecorded" is not actionable, so it should not be the default
            -- suggestion even when its severity score is highest.
            ORDER BY (COALESCE(i.location_key, '') = '') ASC, i.severity_score DESC, i.id DESC
            LIMIT 50
            """
        ).fetchall()
    return [dict(row) for row in rows]


def save_video_tracks(
    inspection_id: int,
    tracks: list[dict],
    db_path: Path | str | None = None,
) -> int:
    """Store the tracked defects of one clip. Returns how many rows were written.

    ``tracks`` is the list ``app.video.summarise`` returns. Re-saving the same
    inspection replaces its tracks rather than appending a second copy, so a
    re-run of the same clip cannot double-count its defects.
    """
    if not tracks:
        return 0
    with connect(db_path) as connection:
        connection.execute("DELETE FROM video_tracks WHERE inspection_id = ?", (inspection_id,))
        connection.executemany(
            """
            INSERT INTO video_tracks (
                inspection_id, track_ref, class_code, first_frame, last_frame,
                frames_seen, best_frame, confidence, mean_confidence, x1, y1, x2, y2
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    inspection_id,
                    int(track["track_id"]),
                    track["class_code"],
                    int(track["first_frame"]),
                    int(track["last_frame"]),
                    int(track["frames_seen"]),
                    int(track["best_frame"]),
                    float(track["confidence"]),
                    float(track["mean_confidence"]) if track.get("mean_confidence") is not None else None,
                    float(track["x1"]),
                    float(track["y1"]),
                    float(track["x2"]),
                    float(track["y2"]),
                )
                for track in tracks
            ],
        )
    return len(tracks)


def video_tracks_for(inspection_id: int, db_path: Path | str | None = None) -> list[dict]:
    """The tracked defects stored for one clip, earliest first."""
    with connect(db_path) as connection:
        rows = connection.execute(
            "SELECT * FROM video_tracks WHERE inspection_id = ? ORDER BY first_frame, track_ref",
            (inspection_id,),
        ).fetchall()
    return [dict(row) for row in rows]


def version_fingerprints(db_path: Path | str | None = None) -> list[dict]:
    """Every distinct set of version stamps in the database, with how many records carry it.

    One row means every result in the database came from the same model and the same
    application build, and a comparison across records is a comparison of roads. More than
    one row means a comparison may be a comparison of models, and the caller has to say so.
    """
    with connect(db_path) as connection:
        rows = connection.execute(
            """
            SELECT COALESCE(NULLIF(TRIM(checkpoint_id), ''), 'unversioned') AS checkpoint_id,
                   COALESCE(NULLIF(TRIM(model_version), ''), 'unversioned') AS model_version,
                   COALESCE(NULLIF(TRIM(dataset_version), ''), 'unversioned') AS dataset_version,
                   COALESCE(NULLIF(TRIM(app_version), ''), 'unversioned') AS app_version,
                   COUNT(*) AS inspections,
                   MIN(created_at) AS first_seen,
                   MAX(created_at) AS last_seen
            FROM inspections
            GROUP BY 1, 2, 3, 4
            ORDER BY last_seen DESC
            """
        ).fetchall()
    return [dict(row) for row in rows]
