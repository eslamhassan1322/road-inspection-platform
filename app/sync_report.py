"""Turn sync conflicts into rows a person can read and decide on.

Why this module exists: a conflict row holds two JSON blobs and two ids. That is the right
thing to store and the wrong thing to show. What a person needs is which record or defect
is in question, what each machine says about it, and which fields actually differ - so the
page can show both versions side by side and the decision is about the facts, not about
picking an id.
"""

from __future__ import annotations

import json
from pathlib import Path

from app import database

# Fields that are never worth showing in a comparison: they are plumbing, not content.
HIDDEN_FIELDS = {"id", "record_uid", "defect_uid", "uid", "created_at"}


def _short(uid: str | None, length: int = 8) -> str:
    return (uid or "")[:length]


def subject_label(conflict: dict, connection) -> str:
    """The thing in question, in words: a record, a defect, an alert or a detection."""
    kind, table, uid = conflict["kind"], conflict["table_name"], conflict["subject_uid"]
    if kind == "review_decision":
        row = connection.execute(
            "SELECT d.x1, d.y1, d.x2, d.y2, d.class_code, i.location, i.report_reference "
            "FROM detections d JOIN inspections i ON i.id = d.inspection_id WHERE d.uid = ?", (uid,)
        ).fetchone()
        if row:
            place = row["location"] or row["report_reference"] or "a record"
            return (f'{row["class_code"]} detection at {place} '
                    f'({row["x1"]:.0f},{row["y1"]:.0f})-({row["x2"]:.0f},{row["y2"]:.0f})')
        return f"detection {_short(uid)}"
    if table == "inspections":
        row = connection.execute(
            "SELECT location, report_reference FROM inspections WHERE record_uid = ?", (uid,)
        ).fetchone()
        if row:
            return f'{row["location"] or "no location given"} ({row["report_reference"] or _short(uid)})'
        return f"record {_short(uid)}"
    if table == "defects":
        row = connection.execute(
            "SELECT class_code, location_display, location_key, status FROM defect_register WHERE defect_uid = ?", (uid,)
        ).fetchone()
        if row:
            place = row["location_display"] or row["location_key"] or "no location"
            return f'{row["class_code"]} defect at {place} ({row["status"]})'
        return f"defect {_short(uid)}"
    if table == "alerts":
        row = connection.execute(
            "SELECT location_display, location_key, severity_level FROM alerts WHERE uid = ?", (uid,)
        ).fetchone()
        if row:
            return f'{row["severity_level"]} alert at {row["location_display"] or row["location_key"]}'
        return f"alert {_short(uid)}"
    return f"{table} {_short(uid)}"


def _parse(value: str | None) -> dict:
    if not value:
        return {}
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def conflict_rows(db_path: Path | str | None = None, unresolved_only: bool = True) -> list[dict]:
    """Every conflict as a row the page can render: subject, both sides, and what differs."""
    out = []
    with database.connect(db_path) as connection:
        for conflict in database.conflicts(db_path=db_path, unresolved_only=unresolved_only):
            local = _parse(conflict["local_json"])
            incoming = _parse(conflict["incoming_json"])
            fields = sorted({key for key in list(local) + list(incoming) if key not in HIDDEN_FIELDS})
            differing = [key for key in fields if local.get(key) != incoming.get(key)]
            out.append({
                "id": conflict["id"],
                "kind": conflict["kind"],
                "subject": subject_label(conflict, connection),
                "detected_at": conflict["detected_at"],
                "device": _short(conflict.get("device_id")),
                "local": local,
                "incoming": incoming,
                "fields": fields,
                "differing": differing,
                "resolved_at": conflict["resolved_at"],
                "resolved_by": conflict["resolved_by"],
                "resolution": conflict["resolution"],
            })
    return out


def _show(value) -> str:
    if value is None:
        return "-"
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def side_by_side(row: dict) -> list[dict]:
    """The two versions of one conflict, one line per field, differing fields first."""
    fields = sorted(row["fields"], key=lambda name: (name not in row["differing"], name))
    return [
        {
            "field": name,
            "this machine": _show(row["local"].get(name)),
            "the other machine": _show(row["incoming"].get(name)),
            "differs": "yes" if name in row["differing"] else "",
        }
        for name in fields
    ]


def contested_summary(db_path: Path | str | None = None) -> dict:
    """How many subjects are contested, and which tables they belong to."""
    with database.connect(db_path) as connection:
        rows = [dict(row) for row in connection.execute("SELECT * FROM sync_contested").fetchall()]
    by_table: dict[str, int] = {}
    for row in rows:
        by_table[row["table_name"]] = by_table.get(row["table_name"], 0) + 1
    return {
        "total": len(rows),
        "by_table": by_table,
        "subjects": {row["subject_uid"] for row in rows},
    }
