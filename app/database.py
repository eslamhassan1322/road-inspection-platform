"""SQLite storage for inspection records.

Why a database at all: the specification asks for an inspection history that
survives restarting the application, and for dashboard numbers that come from
stored records rather than from whatever happens to be on screen. A list in
memory cannot do either.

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

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from app.config import DB_PATH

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
    report_reference TEXT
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
    area_ratio    REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS inspection_images (
    inspection_id  INTEGER PRIMARY KEY REFERENCES inspections(id) ON DELETE CASCADE,
    original_jpeg  BLOB,
    annotated_jpeg BLOB,
    stored_at      TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_detections_inspection ON detections(inspection_id);
CREATE INDEX IF NOT EXISTS idx_inspections_created ON inspections(created_at);
CREATE INDEX IF NOT EXISTS idx_inspections_severity ON inspections(severity_level);
"""

# Columns added after the first version of the schema. They are listed here so
# an existing inspections.db from an earlier run is upgraded in place instead of
# failing with "no such column".
_ADDED_COLUMNS = [
    ("location", "TEXT"),
    ("recommendation", "TEXT"),
    ("report_reference", "TEXT"),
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
    with connect(db_path) as connection:
        connection.executescript(SCHEMA)
        existing = {row["name"] for row in connection.execute("PRAGMA table_info(inspections)")}
        for column, column_type in _ADDED_COLUMNS:
            if column not in existing:
                connection.execute(f"ALTER TABLE inspections ADD COLUMN {column} {column_type}")


def save_inspection(
    record: dict,
    detections: list[dict],
    db_path: Path | str | None = None,
    original_jpeg: bytes | None = None,
    annotated_jpeg: bytes | None = None,
) -> int:
    """Store one inspection with its detections, and return the new id.

    Everything is written in one transaction, so a record can never exist
    without its detections. Images are written only when bytes are supplied,
    which is what the opt-in checkbox controls.
    """
    created_at = record.get("created_at") or datetime.now(timezone.utc).isoformat(timespec="seconds")
    with connect(db_path) as connection:
        cursor = connection.execute(
            """
            INSERT INTO inspections (
                created_at, source_type, source_name, frame_index, location, model_weights,
                imgsz, conf_threshold, iou_threshold, image_width, image_height,
                detection_count, severity_level, severity_score, severity_reasons,
                recommendation, report_reference
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                " | ".join(record.get("severity_reasons", [])),
                record.get("recommendation"),
                record.get("report_reference"),
            ),
        )
        inspection_id = int(cursor.lastrowid)

        if detections:
            connection.executemany(
                """
                INSERT INTO detections (inspection_id, class_code, confidence, x1, y1, x2, y2, area_ratio)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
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
                    )
                    for item in detections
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
    return inspection_id


def list_inspections(
    limit: int = 50,
    severity: str | None = None,
    class_code: str | None = None,
    text: str | None = None,
    order: str = "newest",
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


def delete_inspection(inspection_id: int, db_path: Path | str | None = None) -> bool:
    """Remove one inspection. Returns True when a row was actually deleted."""
    with connect(db_path) as connection:
        cursor = connection.execute("DELETE FROM inspections WHERE id = ?", (inspection_id,))
    return cursor.rowcount > 0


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
