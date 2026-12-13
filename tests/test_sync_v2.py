"""Tests for two-way sync: identity, merging, conflicts and tombstones.

The situation is the real one: two machines hold records, each keeps working, and the
bundles travel both ways. These tests pin the rules that make that safe - a merge merges
facts and never fields, a disagreement becomes a conflict a person resolves, a deletion
travels as a tombstone, and the result does not depend on the order the bundles arrived.
"""

from __future__ import annotations

import json

import pytest

from app import database, defects, sync


def photo(db_path, location="Road A", severity="Low", score=10.0, latitude=None,
          longitude=None, accuracy=None) -> int:
    database.init_db(db_path)
    return database.save_inspection(
        {
            "source_type": "image",
            "source_name": "photo.jpg",
            "location": location,
            "severity_level": severity,
            "severity_score": score,
            "severity_reasons": ["a reason", "another reason"],
            "latitude": latitude,
            "longitude": longitude,
            "gps_accuracy_m": accuracy,
            "gps_source": "exif" if latitude is not None else None,
        },
        [
            {
                "class_code": "D40",
                "confidence": 0.7,
                "x1": 1.0,
                "y1": 2.0,
                "x2": 30.0,
                "y2": 40.0,
                "area_ratio": 0.01,
            }
        ],
        db_path=db_path,
    )


def detections_of(inspection_id: int, db_path) -> list[dict]:
    return database.get_inspection(inspection_id, db_path=db_path)["detections"]


def round_trip(source, target) -> dict:
    """Export from one database and import into the other."""
    return sync.import_bundle(sync.bundle_to_bytes(sync.export_bundle(db_path=source)), db_path=target)


def rows(db_path, table: str) -> list[dict]:
    with database.connect(db_path) as connection:
        return [dict(row) for row in connection.execute(f"SELECT * FROM {table}").fetchall()]


# -- what a bundle carries --------------------------------------------------


def test_a_bundle_carries_the_related_tables(tmp_path):
    laptop = tmp_path / "laptop.db"
    inspection_id = photo(laptop, latitude=30.0, longitude=31.0, accuracy=8.0)
    detection_id = detections_of(inspection_id, laptop)[0]["id"]
    database.review_detection(detection_id, "confirmed", "Ali", db_path=laptop)
    road_id = database.create_road("Ring Road", db_path=laptop)
    database.create_segment(road_id, "km 1-2", start=(30.0, 31.0), db_path=laptop)
    database.create_survey("March pass", location="Ring Road", db_path=laptop)
    alert_id = database.create_alert("ring road", "High", location_display="Ring Road", db_path=laptop)
    database.update_alert_status(alert_id, "Under Review", "Ali", note="looking", db_path=laptop)

    bundle = sync.export_bundle(db_path=laptop)
    assert bundle["bundle_version"] == 2
    assert bundle["device"]["device_id"]
    assert bundle["device"]["seq"] == 1
    assert len(bundle["roads"]) == 1 and bundle["roads"][0]["uid"]
    assert len(bundle["road_segments"]) == 1 and bundle["road_segments"][0]["road_uid"] == bundle["roads"][0]["uid"]
    assert len(bundle["surveys"]) == 1
    assert len(bundle["reviews"]) == 1 and bundle["reviews"][0]["inspection_uid"] == bundle["inspections"][0]["record_uid"]
    assert len(bundle["detection_reviews"]) == 1
    assert bundle["detection_reviews"][0]["detection_uid"] == bundle["inspections"][0]["detections"][0]["uid"]
    assert len(bundle["defects"]) == 1 and bundle["defects"][0]["visits"]
    assert len(bundle["alerts"]) == 1 and len(bundle["alerts"][0]["events"]) == 2


def test_a_second_export_advances_the_device_sequence(tmp_path):
    laptop = tmp_path / "laptop.db"
    photo(laptop)
    first = sync.export_bundle(db_path=laptop)
    second = sync.export_bundle(db_path=laptop)
    assert second["device"]["seq"] == first["device"]["seq"] + 1


def test_records_only_still_exports_the_version_1_shape(tmp_path):
    laptop = tmp_path / "laptop.db"
    photo(laptop)
    bundle = sync.export_bundle(db_path=laptop, include_related=False)
    assert bundle["includes_related"] is False
    assert "defects" not in bundle and "reviews" not in bundle


# -- the merge --------------------------------------------------------------


def test_roads_segments_surveys_and_alerts_travel(tmp_path):
    laptop, server = tmp_path / "laptop.db", tmp_path / "server.db"
    database.init_db(laptop)
    database.init_db(server)
    road_id = database.create_road("Ring Road", district="Nasr City", db_path=laptop)
    database.create_segment(road_id, "km 1-2", start=(30.0, 31.0), db_path=laptop)
    database.create_survey("March pass", location="Ring Road", db_path=laptop)
    alert_id = database.create_alert("ring road", "High", location_display="Ring Road", db_path=laptop)
    database.update_alert_status(alert_id, "Action Required", "Ali", note="crew", db_path=laptop)

    report = round_trip(laptop, server)
    assert report["tables"]["roads"]["added"] == 1
    assert report["tables"]["road_segments"]["added"] == 1
    assert report["tables"]["surveys"]["added"] == 1
    assert report["tables"]["alerts"]["added"] == 1
    assert len(rows(server, "roads")) == 1
    assert len(rows(server, "road_segments")) == 1
    assert [row["to_status"] for row in rows(server, "alert_events")] == ["Pending", "Action Required"]


def test_reviews_and_their_decisions_travel(tmp_path):
    laptop, server = tmp_path / "laptop.db", tmp_path / "server.db"
    inspection_id = photo(laptop)
    detection_id = detections_of(inspection_id, laptop)[0]["id"]
    database.review_detection(detection_id, "confirmed", "Ali", note="clear", db_path=laptop)

    round_trip(laptop, server)
    assert len(rows(server, "reviews")) == 1
    assert rows(server, "reviews")[0]["reviewer"] == "Ali"
    decision = rows(server, "detection_reviews")
    assert len(decision) == 1 and decision[0]["status"] == "confirmed"
    # The detection the decision points at is the imported one, not a new local row.
    assert decision[0]["detection_id"] == detections_of(database.list_inspections(db_path=server)[0]["id"], server)[0]["id"]


def test_a_defect_travels_with_its_visits_and_events(tmp_path):
    laptop, server = tmp_path / "laptop.db", tmp_path / "server.db"
    photo(laptop, latitude=30.0, longitude=31.0, accuracy=8.0)
    defect = defects.all_defects(db_path=laptop)[0]
    defects.set_status(defect["id"], "Under Review", "Ali", note="checking", db_path=laptop)

    round_trip(laptop, server)
    imported = defects.all_defects(db_path=server)
    assert len(imported) == 1
    assert imported[0]["defect_uid"] == defect["defect_uid"]
    assert imported[0]["status"] == "Under Review"
    assert len(defects.visits_for(imported[0]["id"], db_path=server)) == 1
    assert [event["to_status"] for event in defects.history_for(imported[0]["id"], db_path=server)] == [
        "New", "Under Review",
    ]
    # Importing the register means the record does not get a second, local defect.
    assert len(rows(server, "defect_register")) == 1


def test_the_merge_is_the_same_in_either_order(tmp_path):
    first, second = tmp_path / "a.db", tmp_path / "b.db"
    photo(first, location="Road A")
    photo(second, location="Road B")
    bundle_a = sync.bundle_to_bytes(sync.export_bundle(db_path=first))
    bundle_b = sync.bundle_to_bytes(sync.export_bundle(db_path=second))

    # A into B, then B's result back into a fresh copy of A's state.
    forward, backward = tmp_path / "forward.db", tmp_path / "backward.db"
    sync.import_bundle(bundle_a, db_path=forward)
    sync.import_bundle(bundle_b, db_path=forward)
    sync.import_bundle(bundle_b, db_path=backward)
    sync.import_bundle(bundle_a, db_path=backward)

    def state(db_path):
        return sorted(row["record_uid"] for row in rows(db_path, "inspections"))

    assert state(forward) == state(backward)
    assert len(state(forward)) == 2
    assert sorted(row["defect_uid"] for row in rows(forward, "defect_register")) == sorted(
        row["defect_uid"] for row in rows(backward, "defect_register")
    )


def test_a_content_difference_is_recorded_and_the_local_row_stays(tmp_path):
    laptop, server = tmp_path / "laptop.db", tmp_path / "server.db"
    inspection_id = photo(laptop, location="Typed on the laptop")
    round_trip(laptop, server)
    with database.connect(server) as connection:
        connection.execute("UPDATE inspections SET location = ? WHERE id = ?", ("Edited on the server", inspection_id))

    report = round_trip(laptop, server)
    assert report["conflicts"] == 1
    assert report["already_present"] == 0
    stored = rows(server, "inspections")[0]
    assert stored["location"] == "Edited on the server"
    conflict = database.conflicts(db_path=server)[0]
    assert conflict["kind"] == "content"
    assert json.loads(conflict["incoming_json"])["location"] == "Typed on the laptop"
    assert database.contested_subjects(db_path=server)[0]["subject_uid"] == stored["record_uid"]


def test_a_dry_run_writes_nothing_in_any_table(tmp_path):
    laptop, server = tmp_path / "laptop.db", tmp_path / "server.db"
    photo(laptop, latitude=30.0, longitude=31.0, accuracy=8.0)
    database.create_road("Ring Road", db_path=laptop)
    bundle = sync.export_bundle(db_path=laptop)
    report = sync.import_bundle(bundle, db_path=server, dry_run=True)
    assert report["added"] == 1 and report["dry_run"] is True
    for table in ("inspections", "defect_register", "defect_visits", "defect_events", "roads", "reviews",
                  "sync_runs", "sync_conflicts"):
        assert rows(server, table) == [], table


def test_every_import_is_recorded(tmp_path):
    laptop, server = tmp_path / "laptop.db", tmp_path / "server.db"
    photo(laptop)
    round_trip(laptop, server)
    runs = rows(server, "sync_runs")
    assert len(runs) == 1
    assert runs[0]["added"] == 1
    assert runs[0]["device_id"]


# -- deletions --------------------------------------------------------------


def test_a_deleted_record_is_not_resurrected_by_an_older_bundle(tmp_path):
    """A bundle made before the deletion still carries the record; it must not come back."""
    laptop, server = tmp_path / "laptop.db", tmp_path / "server.db"
    photo(laptop)
    old_bundle = sync.bundle_to_bytes(sync.export_bundle(db_path=laptop))
    sync.import_bundle(old_bundle, db_path=server)

    server_inspection = database.list_inspections(db_path=server)[0]["id"]
    assert database.delete_inspection(server_inspection, db_path=server, deleted_by="Sara") is True
    tombstone = rows(server, "sync_tombstones")
    assert len(tombstone) == 1 and tombstone[0]["table_name"] == "inspections"

    report = sync.import_bundle(old_bundle, db_path=server)
    assert report["suppressed"] == 1
    assert rows(server, "inspections") == []


def test_a_tombstone_deletes_the_record_on_the_other_machine(tmp_path):
    laptop, server = tmp_path / "laptop.db", tmp_path / "server.db"
    inspection_id = photo(laptop)
    sync.import_bundle(sync.bundle_to_bytes(sync.export_bundle(db_path=laptop)), db_path=server)
    assert len(rows(server, "inspections")) == 1

    database.delete_inspection(inspection_id, db_path=laptop, deleted_by="Ali")
    report = sync.import_bundle(sync.bundle_to_bytes(sync.export_bundle(db_path=laptop)), db_path=server)
    assert len(rows(server, "inspections")) == 0
    assert len(rows(server, "sync_tombstones")) == 1
    assert report["tables"]  # the merge still ran


def test_a_tombstone_for_history_is_refused(tmp_path):
    laptop, server = tmp_path / "laptop.db", tmp_path / "server.db"
    photo(laptop)
    bundle = sync.export_bundle(db_path=laptop)
    bundle["tombstones"] = [{"uid": "abc", "table_name": "reviews", "deleted_at": "2026-12-13T00:00:00+00:00"}]
    report = sync.import_bundle(bundle, db_path=server)
    assert report["rejected"] == 1
    assert "can be deleted by a sync" in report["reasons"][0]
    assert rows(server, "sync_tombstones") == []


# -- the three contested states --------------------------------------------


def test_divergent_review_decisions_are_kept_as_a_conflict(tmp_path):
    laptop, server = tmp_path / "laptop.db", tmp_path / "server.db"
    inspection_id = photo(laptop)
    detection_id = detections_of(inspection_id, laptop)[0]["id"]
    database.review_detection(detection_id, "confirmed", "Ali", db_path=laptop)
    sync.import_bundle(sync.bundle_to_bytes(sync.export_bundle(db_path=laptop)), db_path=server)

    server_detection = detections_of(database.list_inspections(db_path=server)[0]["id"], server)[0]["id"]
    database.review_detection(server_detection, "rejected", "Sara", db_path=server)
    report = sync.import_bundle(sync.bundle_to_bytes(sync.export_bundle(db_path=laptop)), db_path=server)

    assert report["conflicts"] == 1
    conflict = [item for item in database.conflicts(db_path=server) if item["kind"] == "review_decision"][0]
    assert json.loads(conflict["local_json"])["status"] == "rejected"
    assert json.loads(conflict["incoming_json"])["status"] == "confirmed"
    assert json.loads(conflict["incoming_json"])["reviewer"] == "Ali"
    # Both audit rows exist: two people did two things.
    assert {row["reviewer"] for row in rows(server, "reviews")} == {"Ali", "Sara"}
    assert database.contested_subjects(db_path=server)[0]["kind"] == "review_decision"


def test_divergent_defect_status_keeps_both_events_and_is_contested(tmp_path):
    laptop, server = tmp_path / "laptop.db", tmp_path / "server.db"
    photo(laptop, latitude=30.0, longitude=31.0, accuracy=8.0)
    defect = defects.all_defects(db_path=laptop)[0]
    sync.import_bundle(sync.bundle_to_bytes(sync.export_bundle(db_path=laptop)), db_path=server)

    defects.set_status(defect["id"], "Under Review", "Ali", note="laptop says review", db_path=laptop)
    server_defect = defects.all_defects(db_path=server)[0]
    defects.set_status(server_defect["id"], "Potentially Repaired", "Sara", note="server says gone", db_path=server)

    report = sync.import_bundle(sync.bundle_to_bytes(sync.export_bundle(db_path=laptop)), db_path=server)
    assert report["conflicts"] >= 1
    events = {row["to_status"] for row in rows(server, "defect_events")}
    assert {"Under Review", "Potentially Repaired"} <= events
    assert [item for item in database.conflicts(db_path=server) if item["kind"] == "defect_status"]
    # Both moves happened at the same recorded second, so nothing orders them: the merge
    # keeps the register's status and sends the disagreement to a person.
    assert rows(server, "defect_register")[0]["status"] in {"Under Review", "Potentially Repaired"}


def test_two_machines_naming_one_pothole_is_proposed_not_merged(tmp_path):
    laptop, server = tmp_path / "laptop.db", tmp_path / "server.db"
    photo(laptop, location="Same street", latitude=30.0, longitude=31.0, accuracy=8.0)
    photo(server, location="Same street", latitude=30.00005, longitude=31.00005, accuracy=8.0)

    report = sync.import_bundle(sync.bundle_to_bytes(sync.export_bundle(db_path=laptop)), db_path=server)
    assert len(rows(server, "defect_register")) == 2  # nothing was merged
    assert any("proposed as the same defect" in reason for reason in report["reasons"])
    proposal = [item for item in database.conflicts(db_path=server) if item["kind"] == "defect_identity"]
    assert len(proposal) == 1
    # A proposal is not a disagreement: neither defect is contested by it.
    assert database.contested_subjects(db_path=server) == []


def test_two_potholes_further_apart_than_their_accuracies_are_not_proposed(tmp_path):
    laptop, server = tmp_path / "laptop.db", tmp_path / "server.db"
    photo(laptop, latitude=30.0, longitude=31.0, accuracy=5.0)
    photo(server, latitude=30.001, longitude=31.0, accuracy=5.0)  # about 111 m apart
    report = sync.import_bundle(sync.bundle_to_bytes(sync.export_bundle(db_path=laptop)), db_path=server)
    assert not any("proposed as the same defect" in reason for reason in report["reasons"])


def test_a_contested_detection_is_withheld_from_the_training_export(tmp_path):
    laptop, server = tmp_path / "laptop.db", tmp_path / "server.db"
    inspection_id = photo(laptop)
    detection_id = detections_of(inspection_id, laptop)[0]["id"]
    database.review_detection(detection_id, "rejected", "Sara", db_path=laptop)
    sync.import_bundle(sync.bundle_to_bytes(sync.export_bundle(db_path=laptop)), db_path=server)

    # The server's reviewer confirms what the laptop's rejected, which is the disagreement.
    server_detection = detections_of(database.list_inspections(db_path=server)[0]["id"], server)[0]["id"]
    database.review_detection(server_detection, "confirmed", "Ali", db_path=server)
    before = database.training_export(db_path=server)
    assert len(before["rows"]) == 1 and before["withheld_contested"] == 0

    sync.import_bundle(sync.bundle_to_bytes(sync.export_bundle(db_path=laptop)), db_path=server)

    after = database.training_export(db_path=server)
    assert after["rows"] == []
    assert after["confirmed_total"] == 1
    assert after["withheld_contested"] == 1
    assert "not a label" in after["reason"]


def test_resolving_a_conflict_clears_the_flag_and_keeps_the_record(tmp_path):
    laptop, server = tmp_path / "laptop.db", tmp_path / "server.db"
    photo(laptop, location="Typed on the laptop")
    round_trip(laptop, server)
    with database.connect(server) as connection:
        connection.execute("UPDATE inspections SET location = 'Edited on the server'")
    round_trip(laptop, server)
    conflict = database.conflicts(db_path=server)[0]

    assert database.resolve_conflict(conflict["id"], "Sara", "kept the server's wording", note="checked", db_path=server)
    assert database.conflicts(db_path=server) == []
    assert database.contested_subjects(db_path=server) == []
    resolved = rows(server, "sync_conflicts")[0]
    assert resolved["resolved_by"] == "Sara" and resolved["resolution"] == "kept the server's wording"
    assert not database.resolve_conflict(conflict["id"], "Ali", "again", db_path=server)


# -- the reasons bug the merge found ---------------------------------------


def test_an_import_does_not_spread_a_reason_over_its_characters(tmp_path):
    laptop, server = tmp_path / "laptop.db", tmp_path / "server.db"
    photo(laptop)
    round_trip(laptop, server)
    stored = rows(server, "inspections")[0]["severity_reasons"]
    assert stored == "a reason | another reason"


def test_a_spread_out_reason_is_repaired_when_the_database_is_opened(tmp_path):
    path = tmp_path / "old.db"
    database.init_db(path)
    with database.connect(path) as connection:
        connection.execute(
            "INSERT INTO inspections (created_at, source_type, source_name, detection_count, severity_level, "
            "severity_score, severity_reasons) VALUES ('2026-12-01T10:00:00+00:00', 'image', 'x.jpg', 1, 'Low', 5.0, ?)",
            ("a |   | r | e | a | s | o | n",),
        )
    database.init_db(path)
    assert rows(path, "inspections")[0]["severity_reasons"] == "a reason"


# -- the old format ---------------------------------------------------------


def test_a_version_1_bundle_still_imports_and_builds_the_register(tmp_path):
    laptop, server = tmp_path / "laptop.db", tmp_path / "server.db"
    photo(laptop, latitude=30.0, longitude=31.0, accuracy=8.0)
    old = sync.export_bundle(db_path=laptop, include_related=False)
    old["bundle_version"] = 1
    report = sync.import_bundle(old, db_path=server)
    assert report["added"] == 1
    assert report["bundle_version"] == 1
    # Without a register in the bundle, the importing machine builds its own, as before.
    assert len(rows(server, "defect_register")) == 1


def test_a_bundle_version_this_build_does_not_know_is_refused(tmp_path):
    laptop = tmp_path / "laptop.db"
    photo(laptop)
    bundle = sync.export_bundle(db_path=laptop)
    bundle["bundle_version"] = 99
    with pytest.raises(sync.SyncError) as error:
        sync.read_bundle(bundle)
    assert "cannot be read by this build" in str(error.value)


def test_a_bundle_that_carries_photos_says_so_inside_each_record(tmp_path):
    """A recipient opens a record, not a manifest. The record has to say what it is holding."""
    path = tmp_path / "db.db"
    database.init_db(path)
    inspection_id = database.save_inspection(
        {
            "source_type": "image",
            "source_name": "photo.jpg",
            "location": "Ring Road",
            "severity_level": "Low",
            "severity_score": 10.0,
            "severity_reasons": ["one defect detected"],
        },
        [],
        db_path=path,
        original_jpeg=b"\xff\xd8\xff\xe0 original",
        annotated_jpeg=b"\xff\xd8\xff\xe0 annotated",
    )
    with_images = sync.export_bundle(db_path=path, inspection_ids=[inspection_id], include_images=True)
    assert with_images["includes_images"] is True
    assert "base64" in with_images["images_note"]
    record = with_images["inspections"][0]
    assert "images_note" in record
    assert "blurred if face blurring was asked for" in record["images_note"]
    assert "no retention rule reaches them" in record["images_note"]

    without = sync.export_bundle(db_path=path, inspection_ids=[inspection_id], include_images=False)
    assert without["includes_images"] is False
    assert without["images_note"] == "This bundle carries no photos."
    assert "images_note" not in without["inspections"][0]
