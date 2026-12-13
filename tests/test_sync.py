"""Tests for app/sync.py: moving records between two databases without duplicating them.

The situation being tested is the real one: a laptop with its own database exports a
bundle, and a second database imports it. Importing twice must not double the
records, and a record that is already there must never be changed by the import.
"""

from __future__ import annotations

import json

import pytest

from app import database, sync


def _photo(db_path, location="Road A", severity="Low", score=10.0, detections=None) -> int:
    database.init_db(db_path)
    return database.save_inspection(
        {
            "source_type": "image",
            "source_name": "photo.jpg",
            "location": location,
            "severity_level": severity,
            "severity_score": score,
            "severity_reasons": ["a reason"],
        },
        detections
        if detections is not None
        else [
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


def _clip(db_path) -> int:
    database.init_db(db_path)
    inspection_id = database.save_inspection(
        {
            "source_type": "video",
            "source_name": "clip.mp4",
            "location": "Ring Road",
            "severity_level": "Medium",
            "severity_score": 40.0,
            "severity_reasons": [],
        },
        [
            {"class_code": "D40", "confidence": 0.8, "x1": 5.0, "y1": 5.0, "x2": 50.0, "y2": 50.0, "area_ratio": 0.02}
        ],
        db_path=db_path,
    )
    database.save_video_tracks(
        inspection_id,
        [
            {
                "track_id": 1,
                "class_code": "D40",
                "first_frame": 0,
                "last_frame": 40,
                "frames_seen": 6,
                "best_frame": 20,
                "confidence": 0.8,
                "mean_confidence": 0.75,
                "x1": 5.0,
                "y1": 5.0,
                "x2": 50.0,
                "y2": 50.0,
            }
        ],
        db_path=db_path,
    )
    return inspection_id


def test_a_bundle_carries_the_records_and_their_detections(tmp_path):
    laptop = tmp_path / "laptop.db"
    _photo(laptop)
    _clip(laptop)
    bundle = sync.export_bundle(db_path=laptop)

    assert bundle["kind"] == sync.BUNDLE_KIND
    assert bundle["bundle_version"] == sync.BUNDLE_VERSION
    assert bundle["record_count"] == 2
    assert all("record_uid" in record for record in bundle["inspections"])
    assert all("id" not in record for record in bundle["inspections"])
    video = next(record for record in bundle["inspections"] if record["source_type"] == "video")
    assert len(video["video_tracks"]) == 1
    assert video["video_tracks"][0]["frames_seen"] == 6


def test_import_adds_everything_and_keeps_identity(tmp_path):
    laptop = tmp_path / "laptop.db"
    server = tmp_path / "server.db"
    _photo(laptop)
    _clip(laptop)
    payload = sync.bundle_to_bytes(sync.export_bundle(db_path=laptop))

    report = sync.import_bundle(payload, db_path=server)
    assert report["added"] == 2
    assert report["already_present"] == 0
    assert report["rejected"] == 0

    with database.connect(server) as connection:
        records = [dict(row) for row in connection.execute("SELECT * FROM inspections ORDER BY id")]
    assert len(records) == 2
    # Same identity as the source, different local ids.
    source_uids = {
        record["record_uid"]
        for record in sync.export_bundle(db_path=laptop)["inspections"]
    }
    assert {record["record_uid"] for record in records} == source_uids

    video = next(record for record in records if record["source_type"] == "video")
    tracks = database.video_tracks_for(video["id"], db_path=server)
    assert len(tracks) == 1 and tracks[0]["frames_seen"] == 6
    photo = next(record for record in records if record["source_type"] == "image")
    assert len(database.get_inspection(photo["id"], db_path=server)["detections"]) == 1


def test_importing_the_same_bundle_twice_changes_nothing_the_second_time(tmp_path):
    laptop = tmp_path / "laptop.db"
    server = tmp_path / "server.db"
    _photo(laptop)
    payload = sync.bundle_to_bytes(sync.export_bundle(db_path=laptop))

    first = sync.import_bundle(payload, db_path=server)
    second = sync.import_bundle(payload, db_path=server)
    assert first["added"] == 1
    assert second["added"] == 0
    assert second["already_present"] == 1
    assert database.summary(db_path=server)["inspections"] == 1


def test_an_import_never_overwrites_a_record_that_is_already_there(tmp_path):
    laptop = tmp_path / "laptop.db"
    server = tmp_path / "server.db"
    _photo(laptop, location="Road A")
    payload = sync.export_bundle(db_path=laptop)
    sync.import_bundle(payload, db_path=server)

    # The server's copy is reviewed and changes; a second import must leave it alone.
    with database.connect(server) as connection:
        connection.execute("UPDATE inspections SET location = 'Edited on the server'")
    sync.import_bundle(payload, db_path=server)

    with database.connect(server) as connection:
        location = connection.execute("SELECT location FROM inspections").fetchone()[0]
    assert location == "Edited on the server"


def test_a_dry_run_writes_nothing(tmp_path):
    laptop = tmp_path / "laptop.db"
    server = tmp_path / "server.db"
    _photo(laptop)
    payload = sync.export_bundle(db_path=laptop)

    report = sync.import_bundle(payload, db_path=server, dry_run=True)
    assert report["added"] == 1
    assert report["dry_run"] is True
    assert database.summary(db_path=server)["inspections"] == 0


def test_a_record_without_what_it_needs_is_rejected_and_the_rest_still_import(tmp_path):
    server = tmp_path / "server.db"
    good = {"record_uid": "abc123", "source_type": "image", "source_name": "a.jpg", "severity_level": "Low", "severity_score": 5.0}
    broken = {"record_uid": "def456", "source_type": "image", "source_name": "b.jpg"}
    bundle = {
        "kind": sync.BUNDLE_KIND,
        "bundle_version": sync.BUNDLE_VERSION,
        "created_at": "2026-12-13T00:00:00+00:00",
        "inspections": [good, broken],
    }
    report = sync.import_bundle(bundle, db_path=server)
    assert report["added"] == 1
    assert report["rejected"] == 1
    assert "severity_level" in report["reasons"][0]


def test_a_foreign_file_is_refused_with_a_reason(tmp_path):
    with pytest.raises(sync.SyncError) as error:
        sync.read_bundle(b"not json at all")
    assert "JSON" in str(error.value)

    with pytest.raises(sync.SyncError):
        sync.read_bundle({"kind": "something-else", "bundle_version": 1, "inspections": []})

    with pytest.raises(sync.SyncError):
        sync.read_bundle({"kind": sync.BUNDLE_KIND, "bundle_version": 99, "inspections": []})


def test_images_travel_only_when_asked(tmp_path):
    laptop = tmp_path / "laptop.db"
    database.init_db(laptop)
    database.save_inspection(
        {
            "source_type": "image",
            "source_name": "with-image.jpg",
            "location": "",
            "severity_level": "Low",
            "severity_score": 5.0,
            "severity_reasons": [],
        },
        [],
        db_path=laptop,
        original_jpeg=b"\xff\xd8fake-jpeg\xff\xd9",
        annotated_jpeg=b"\xff\xd8fake-annotated\xff\xd9",
    )
    without = sync.export_bundle(db_path=laptop)
    with_images = sync.export_bundle(db_path=laptop, include_images=True)
    assert "original_jpeg_b64" not in without["inspections"][0]
    assert "original_jpeg_b64" in with_images["inspections"][0]

    server = tmp_path / "server.db"
    sync.import_bundle(with_images, db_path=server)
    with database.connect(server) as connection:
        stored = connection.execute("SELECT original_jpeg FROM inspection_images").fetchone()
    assert bytes(stored[0]) == b"\xff\xd8fake-jpeg\xff\xd9"


def test_a_repaired_record_does_not_arrive_looking_open(tmp_path):
    laptop = tmp_path / "laptop.db"
    server = tmp_path / "server.db"
    inspection_id = _photo(laptop)
    with database.connect(laptop) as connection:
        connection.execute(
            "UPDATE inspections SET status = 'resolved', resolved_at = '2026-12-12T10:00:00+00:00' WHERE id = ?",
            (inspection_id,),
        )
    sync.import_bundle(sync.export_bundle(db_path=laptop), db_path=server)
    with database.connect(server) as connection:
        row = connection.execute("SELECT status, resolved_at FROM inspections").fetchone()
    assert row["status"] == "resolved"
    assert row["resolved_at"] == "2026-12-12T10:00:00+00:00"


def test_an_imported_record_gets_its_own_defect_register_entry(tmp_path):
    laptop = tmp_path / "laptop.db"
    server = tmp_path / "server.db"
    _photo(laptop, location="El Haram street")
    sync.import_bundle(sync.export_bundle(db_path=laptop), db_path=server)
    defects = database.open_defects(db_path=server)
    assert len(defects) == 1
    assert defects[0]["class_code"] == "D40"


def test_a_bundle_from_an_empty_database_is_valid(tmp_path):
    empty = tmp_path / "empty.db"
    database.init_db(empty)
    bundle = sync.export_bundle(db_path=empty)
    assert bundle["record_count"] == 0
    report = sync.import_bundle(bundle, db_path=tmp_path / "target.db")
    assert report["added"] == 0
    assert report["in_bundle"] == 0


def test_the_bundle_is_readable_json(tmp_path):
    laptop = tmp_path / "laptop.db"
    _photo(laptop)
    text = sync.bundle_to_bytes(sync.export_bundle(db_path=laptop)).decode("utf-8")
    parsed = json.loads(text)
    assert parsed["record_count"] == 1
    assert "record_uid" in text
