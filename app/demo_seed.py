"""Build a reproducible demo database, with every row it writes marked as seeded.

Why this exists: the demonstration needs records that look like a survey - roads, segments with
geometry, placed and unplaced inspections, alerts, a conflict between two machines - and none of
that can come from a real inspection in a checkout with no field data. Hand-seeding a database is
fine until somebody ships it, copies it, or demonstrates from it and forgets which rows were real.

So this command writes only rows that carry a seed name in their own row, prints what it made,
and refuses the two ways it could do damage:

* it will not touch a database that already holds rows unless ``--replace`` is passed;
* it will not touch a database whose seeded rows came from a **different** seed name, even with
  ``--replace``, unless ``--force-other-seed`` is passed as well. Replacing somebody's real work
  with a demo is the one mistake a note in a document cannot undo.

Everything here is deterministic: fixed coordinates, fixed timestamps, fixed confidences, so the
same command produces the same database and the screenshots stay reproducible.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from app import config, database, severity

SEED_NAME = "demo-2026-12-13"

# Fixed, not random: the same command must produce the same database.
# Its own road name, so a seed never collides with a road somebody typed by hand.
ROAD = "Demo Ring Road"
SEGMENTS = (
    ("Northbound, bridge to ring junction", [(30.000000, 31.000000), (30.000000, 31.005000), (30.001000, 31.008000)], 8.0),
    ("Southbound, ring junction to bridge", [(30.001000, 31.008000), (30.000500, 31.004000), (30.000000, 31.000000)], 12.0),
)


class DemoSeedError(Exception):
    """A refusal with a sentence a person can read."""


def _stamp(day: int, hour: int) -> str:
    return f"2026-12-{day:02d}T{hour:02d}:00:00+00:00"


def seed(db_path: Path | str, replace: bool = False, force_other_seed: bool = False) -> dict:
    """Write the demo dataset and return a summary of what was written."""
    database.init_db(db_path)

    others = {name for name in database.seeded_names(db_path) if name != SEED_NAME}
    if others and not force_other_seed:
        raise DemoSeedError(
            f"This database already holds rows seeded by {', '.join(sorted(others))}. Pass "
            "--force-other-seed to replace them as well, which deletes those seeded rows and nothing else."
        )

    totals = database.table_totals(db_path)
    if sum(totals.values()) and not replace:
        raise DemoSeedError(
            "This database already holds records. Pass --replace to remove the seeded demo rows and write "
            "them again; rows that came from a real inspection are left alone."
        )
    removed = database.clear_seeded(db_path) if replace else {}

    road_id = database.create_road(ROAD, db_path=db_path)
    segments = []
    for label, points, tolerance in SEGMENTS:
        segment_id = database.create_segment(road_id, label, db_path=db_path)
        database.add_segment_points(segment_id, points, db_path=db_path)
        database.set_segment_tolerance(segment_id, tolerance, db_path=db_path)
        segments.append(segment_id)

    # Two records on the northbound segment that can be placed, and one that cannot: the pass view
    # needs both states, and a gap is part of what it is for.
    placed = database.save_inspection(
        {
            "source_type": "image", "source_name": "northbound-01.jpg", "location": ROAD,
            "severity_level": "Medium", "severity_score": 42.0,
            "severity_reasons": ["seeded demo record"], "road_type": "arterial",
            "segment_id": segments[0], "latitude": 30.0, "longitude": 31.004, "gps_accuracy_m": 5.0,
            "created_at": _stamp(13, 2), "report_reference": "RIP-DEMO-0001",
        },
        [{"class_code": "D00", "confidence": 0.91, "x1": 10, "y1": 10, "x2": 70, "y2": 60, "area_ratio": 0.02},
         {"class_code": "D40", "confidence": 0.38, "x1": 20, "y1": 20, "x2": 50, "y2": 45, "area_ratio": 0.01}],
        db_path=db_path,
    )
    unplaced = database.save_inspection(
        {
            "source_type": "image", "source_name": "northbound-02.jpg", "location": ROAD,
            "severity_level": "High", "severity_score": 68.0,
            "severity_reasons": ["seeded demo record"], "road_type": "highway",
            "segment_id": segments[0], "latitude": 30.004, "longitude": 31.004, "gps_accuracy_m": 5.0,
            "created_at": _stamp(13, 3), "report_reference": "RIP-DEMO-0002",
        },
        [{"class_code": "D10", "confidence": 0.55, "x1": 30, "y1": 30, "x2": 90, "y2": 80, "area_ratio": 0.03}],
        db_path=db_path,
    )
    # A first pass on the same segment on an earlier day, so the joined view has two passes to
    # compare: one defect at the same place as the later pass (still open), one seen only then
    # (not seen again), and a stretch at the far end that neither pass placed a record on.
    first_pass = database.save_inspection(
        {
            "source_type": "image", "source_name": "northbound-early.jpg", "location": ROAD,
            "severity_level": "Medium", "severity_score": 38.0,
            "severity_reasons": ["seeded demo record"], "road_type": "arterial",
            "segment_id": segments[0], "latitude": 30.0, "longitude": 31.004, "gps_accuracy_m": 5.0,
            "created_at": _stamp(10, 3), "report_reference": "RIP-DEMO-0004",
        },
        [{"class_code": "D00", "confidence": 0.88, "x1": 10, "y1": 10, "x2": 70, "y2": 60, "area_ratio": 0.02},
         {"class_code": "D10", "confidence": 0.61, "x1": 15, "y1": 15, "x2": 45, "y2": 40, "area_ratio": 0.01}],
        db_path=db_path,
    )
    other = database.save_inspection(
        {
            "source_type": "image", "source_name": "southbound-01.jpg", "location": ROAD,
            "severity_level": "Medium", "severity_score": 51.0,
            "severity_reasons": ["seeded demo record"], "road_type": "arterial",
            "segment_id": segments[1], "latitude": 30.0005, "longitude": 31.004, "gps_accuracy_m": 6.0,
            "created_at": _stamp(12, 4), "report_reference": "RIP-DEMO-0003",
        },
        [{"class_code": "D20", "confidence": 0.72, "x1": 40, "y1": 40, "x2": 100, "y2": 90, "area_ratio": 0.04}],
        db_path=db_path,
    )

    alert_id = database.create_alert(
        database.normalise_location(ROAD) or "ring road", "High", location_display=ROAD,
        priority_score=95.0, source_inspection_id=unplaced,
        title="Seeded demo alert on the northbound stretch", db_path=db_path,
    )
    database.update_alert_status(alert_id, "Under Review", "demo seed", note="Seeded for the demonstration.",
                                 db_path=db_path)

    written = {
        "roads": [road_id],
        "segments": segments,
        "inspections": [placed, unplaced, other, first_pass],
        "alerts": [alert_id],
    }
    with database.connect(db_path) as connection:
        # The priority the application would have computed for each record, from its own severity
        # and road type: seeded rows should exercise the real rule, not a number typed here.
        for inspection_id in (placed, unplaced, other, first_pass):
            row = connection.execute(
                "SELECT severity_score, road_type FROM inspections WHERE id = ?", (inspection_id,)
            ).fetchone()
            if row is not None:
                connection.execute(
                    "UPDATE inspections SET priority_score = ? WHERE id = ?",
                    (severity.priority(float(row["severity_score"] or 0.0), row["road_type"] or "local")["priority_score"],
                     inspection_id),
                )
        for table, ids in (
            ("roads", [road_id]),
            ("road_segments", segments),
            ("inspections", [placed, unplaced, other, first_pass]),
            ("alerts", [alert_id]),
        ):
            marks = ",".join("?" for _ in ids)
            connection.execute(f"UPDATE {table} SET seeded = ? WHERE id IN ({marks})", [SEED_NAME, *ids])
        connection.execute(
            "UPDATE detections SET seeded = ? WHERE inspection_id IN (?, ?, ?, ?)",
            (SEED_NAME, placed, unplaced, other, first_pass),
        )

    return {
        "seed": SEED_NAME,
        "database": str(db_path),
        "removed_first": removed,
        "written": written,
        "counts": database.seeded_counts(db_path),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", default=None, help="path to the database (default: the app's own)")
    parser.add_argument("--replace", action="store_true", help="remove seeded demo rows and write them again")
    parser.add_argument(
        "--force-other-seed",
        action="store_true",
        help="also replace rows written by a different seed name (deletes seeded rows only)",
    )
    arguments = parser.parse_args()
    path = Path(arguments.db) if arguments.db else config.DB_PATH
    try:
        summary = seed(path, replace=arguments.replace, force_other_seed=arguments.force_other_seed)
    except DemoSeedError as error:
        print(f"refused: {error}")
        return 2
    print(f"database: {summary['database']}")
    print(f"seed: {summary['seed']}")
    if summary["removed_first"]:
        print("removed first: " + ", ".join(f"{table} {count}" for table, count in summary["removed_first"].items()))
    print(f"roads {len(summary['written']['roads'])}, segments {len(summary['written']['segments'])}, "
          f"inspections {len(summary['written']['inspections'])}, alerts {len(summary['written']['alerts'])}")
    for table, counts in summary["counts"].items():
        print(f"  {table}: {counts['seeded']} seeded of {counts['total']}")
    print("Every row written by this command carries the seed name in its own row; a row without it came from "
          "a real inspection.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
