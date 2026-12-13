"""Tests for the sync report layer and the defect merge a person triggers.

The page has to show a conflict as two versions of a fact, not as two ids, so the data it
renders is built and tested here: the subject in words, both sides field by field, which
fields actually differ, and what is contested. The merge is tested too, because a person's
confirmation is the only way two defect identities become one.
"""

from __future__ import annotations

import pytest

from app import database, defects, sync, sync_report


def photo(db_path, location, latitude=None, longitude=None, accuracy=None) -> int:
    database.init_db(db_path)
    return database.save_inspection(
        {
            "source_type": "image",
            "source_name": "photo.jpg",
            "location": location,
            "severity_level": "Medium",
            "severity_score": 40.0,
            "severity_reasons": ["one defect detected"],
            "latitude": latitude,
            "longitude": longitude,
            "gps_accuracy_m": accuracy,
            "gps_source": "exif" if latitude is not None else None,
        },
        [{"class_code": "D40", "confidence": 0.6, "x1": 10.0, "y1": 10.0, "x2": 50.0, "y2": 60.0, "area_ratio": 0.02}],
        db_path=db_path,
    )


def make_conflict(tmp_path):
    """Two machines, one record, two different locations for it."""
    laptop, server = tmp_path / "laptop.db", tmp_path / "server.db"
    photo(laptop, "Ring Road")
    sync.import_bundle(sync.bundle_to_bytes(sync.export_bundle(db_path=laptop)), db_path=server)
    with database.connect(server) as connection:
        connection.execute("UPDATE inspections SET location = 'Ring Road, northbound'")
    sync.import_bundle(sync.bundle_to_bytes(sync.export_bundle(db_path=laptop)), db_path=server)
    return laptop, server


def test_a_conflict_is_reported_with_its_subject_in_words(tmp_path):
    _, server = make_conflict(tmp_path)
    rows = sync_report.conflict_rows(db_path=server)
    assert len(rows) == 1
    row = rows[0]
    assert row["kind"] == "content"
    assert "Ring Road, northbound" in row["subject"]
    assert "location" in row["differing"]


def test_both_versions_are_shown_field_by_field(tmp_path):
    _, server = make_conflict(tmp_path)
    row = sync_report.conflict_rows(db_path=server)[0]
    table = sync_report.side_by_side(row)
    fields = [line["field"] for line in table]
    assert fields[0] in row["differing"], "differing fields come first"
    location = next(line for line in table if line["field"] == "location")
    assert location["this machine"] == "Ring Road, northbound"
    assert location["the other machine"] == "Ring Road"
    assert location["differs"] == "yes"
    # Only the fields that differ are carried in the conflict: everything else is equal by
    # definition, and showing it would bury the one line a person has to judge.
    assert [line["field"] for line in table] == row["differing"]
    assert all(line["differs"] == "yes" for line in table)


def test_a_review_conflict_names_the_detection_and_its_box(tmp_path):
    laptop, server = tmp_path / "laptop.db", tmp_path / "server.db"
    inspection_id = photo(laptop, "Ring Road")
    detection_id = database.get_inspection(inspection_id, db_path=laptop)["detections"][0]["id"]
    database.review_detection(detection_id, "rejected", "Sara", db_path=laptop)
    sync.import_bundle(sync.bundle_to_bytes(sync.export_bundle(db_path=laptop)), db_path=server)
    server_detection = database.get_inspection(database.list_inspections(db_path=server)[0]["id"], db_path=server)["detections"][0]["id"]
    database.review_detection(server_detection, "confirmed", "Ali", db_path=server)
    sync.import_bundle(sync.bundle_to_bytes(sync.export_bundle(db_path=laptop)), db_path=server)

    rows = sync_report.conflict_rows(db_path=server)
    review = [row for row in rows if row["kind"] == "review_decision"][0]
    assert "D40 detection at Ring Road" in review["subject"]
    assert "(10,10)-(50,60)" in review["subject"]
    assert review["local"]["status"] == "confirmed"
    assert review["incoming"]["status"] == "rejected"


def test_the_contested_summary_counts_by_table(tmp_path):
    _, server = make_conflict(tmp_path)
    summary = sync_report.contested_summary(db_path=server)
    assert summary["total"] == 1
    assert summary["by_table"] == {"inspections": 1}


def test_a_resolved_conflict_leaves_the_list(tmp_path):
    _, server = make_conflict(tmp_path)
    row = sync_report.conflict_rows(db_path=server)[0]
    database.resolve_conflict(row["id"], "Sara", "kept this machine's version", "checked the sign", db_path=server)
    assert sync_report.conflict_rows(db_path=server) == []
    assert len(sync_report.conflict_rows(db_path=server, unresolved_only=False)) == 1


# -- merging two defect identities, by a person -----------------------------


def two_defects(tmp_path):
    laptop, server = tmp_path / "laptop.db", tmp_path / "server.db"
    photo(laptop, "Ring Road", latitude=30.0, longitude=31.0, accuracy=8.0)
    photo(server, "Ring Road", latitude=30.00005, longitude=31.00005, accuracy=8.0)
    sync.import_bundle(sync.bundle_to_bytes(sync.export_bundle(db_path=laptop)), db_path=server)
    return server, defects.all_defects(db_path=server)


def test_merging_two_defects_moves_the_visits_and_keeps_both_histories(tmp_path):
    server, found = two_defects(tmp_path)
    keep, merge = found[1], found[0]
    result = defects.merge_defects(keep["id"], merge["id"], "Sara", "same pothole, seen twice", db_path=server)
    assert result["merged"] == merge["id"]
    assert len(defects.visits_for(keep["id"], db_path=server)) == 2
    assert defects.visits_for(merge["id"], db_path=server) == []
    merged_row = database.get_defect(merge["id"], db_path=server)
    assert merged_row["merged_into_id"] == keep["id"]
    notes = " ".join(event["note"] or "" for event in defects.history_for(merge["id"], db_path=server))
    assert "merged into defect" in notes and "Sara" in " ".join(
        event["changed_by"] for event in defects.history_for(merge["id"], db_path=server)
    )


def test_a_merge_needs_a_person_a_note_and_two_different_defects(tmp_path):
    server, found = two_defects(tmp_path)
    keep, merge = found[0], found[1]
    with pytest.raises(ValueError):
        defects.merge_defects(keep["id"], merge["id"], "", "same", db_path=server)
    with pytest.raises(ValueError):
        defects.merge_defects(keep["id"], merge["id"], "Sara", "", db_path=server)
    with pytest.raises(ValueError):
        defects.merge_defects(keep["id"], keep["id"], "Sara", "same", db_path=server)
    with pytest.raises(ValueError):
        defects.merge_defects(keep["id"], 9999, "Sara", "same", db_path=server)
