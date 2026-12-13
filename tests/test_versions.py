"""Tests for the version stamp on every inspection.

A record has to say what produced it, and it has to say "unversioned" when nobody
wrote a version, rather than inventing a plausible one.
"""

from app import database, versions


def test_missing_version_files_report_unversioned(monkeypatch, tmp_path):
    monkeypatch.setattr(versions, "MODEL_VERSION_FILES", [tmp_path / "missing.txt"])
    monkeypatch.setattr(versions, "DATASET_VERSION_FILES", [tmp_path / "missing2.txt"])
    assert versions.model_version() == versions.UNVERSIONED
    assert versions.dataset_version() == versions.UNVERSIONED


def test_a_version_file_is_read_verbatim(monkeypatch, tmp_path):
    label = tmp_path / "VERSION"
    label.write_text("yolov8n-rdd2022-v1\n", encoding="utf-8")
    monkeypatch.setattr(versions, "MODEL_VERSION_FILES", [label])
    assert versions.model_version() == "yolov8n-rdd2022-v1"


def test_two_checkpoints_with_the_same_name_get_different_ids(tmp_path):
    first = tmp_path / "best.pt"
    first.write_bytes(b"weights-one")
    one = versions.checkpoint_id(first)
    first.write_bytes(b"weights-two")
    two = versions.checkpoint_id(first)
    assert one.startswith("best.pt@") and two.startswith("best.pt@")
    assert one != two


def test_no_checkpoint_is_unversioned():
    assert versions.checkpoint_id(None) == versions.UNVERSIONED
    assert versions.checkpoint_id("/does/not/exist.pt") == versions.UNVERSIONED


def test_the_stamp_is_stored_with_the_record(tmp_path, monkeypatch):
    monkeypatch.setattr(versions, "MODEL_VERSION_FILES", [tmp_path / "none.txt"])
    monkeypatch.setattr(versions, "DATASET_VERSION_FILES", [tmp_path / "none2.txt"])
    db = tmp_path / "stamp.db"
    database.init_db(db)
    record = {"source_type": "image", "source_name": "a.jpg", "severity_level": "Low", "severity_score": 1.0}
    record.update(versions.stamp(None))
    inspection_id = database.save_inspection(record, [], db_path=db)
    stored = database.get_inspection(inspection_id, db_path=db)
    assert stored["app_version"] == versions.APP_VERSION
    assert stored["model_version"] == versions.UNVERSIONED
    assert stored["checkpoint_id"] == versions.UNVERSIONED


# -- comparing records across versions --------------------------------------


def record(**fields) -> dict:
    base = {
        "checkpoint_id": "best.pt@288b620a",
        "model_version": "1.0.0",
        "dataset_version": "rdd2022-v1",
        "app_version": "1.0.0",
    }
    base.update(fields)
    return base


def test_records_from_the_same_model_are_comparable():
    result = versions.compare([record(), record()])
    assert result["comparable"] is True
    assert result["warning"] == ""
    assert result["fields"] == []


def test_two_checkpoints_are_not_comparable_and_the_warning_names_both():
    result = versions.compare([record(), record(checkpoint_id="best.pt@aaaaaaaa")])
    assert result["comparable"] is False
    assert result["fields"] == ["checkpoint_id"]
    assert "best.pt@288b620a" in result["warning"]
    assert "best.pt@aaaaaaaa" in result["warning"]
    assert "not produced by the same thing" in result["warning"]


def test_only_the_field_that_differs_is_named():
    result = versions.compare([record(), record(app_version="1.1.0")])
    assert result["comparable"] is False
    assert result["fields"] == ["app_version"]
    assert "application version 1.1.0" in result["warning"]
    # A field that agrees must not be dragged into the message.
    assert "checkpoint best.pt@aaaaaaaa" not in result["warning"]
    assert "dataset version" not in result["warning"]


def test_two_unversioned_records_agree_with_each_other():
    unversioned = record(checkpoint_id=None, model_version=None, dataset_version=None, app_version=None)
    result = versions.compare([unversioned, unversioned])
    assert result["comparable"] is True
    assert result["warning"] == ""


def test_an_unversioned_record_against_a_versioned_one_is_not_comparable():
    result = versions.compare([record(), record(checkpoint_id=None)])
    assert result["comparable"] is False
    assert "unversioned" in result["warning"]


def test_an_empty_list_is_trivially_comparable():
    assert versions.compare([])["comparable"] is True


def test_every_field_that_decides_comparability_is_named():
    assert versions.COMPARISON_FIELDS == ("checkpoint_id", "model_version", "dataset_version", "app_version")
    for field in versions.COMPARISON_FIELDS:
        assert field in versions.FIELD_LABELS


def test_the_database_counts_each_version_fingerprint(tmp_path):
    db_path = tmp_path / "versions.db"
    database.init_db(db_path)
    for checkpoint, count in (("best.pt@11111111", 2), ("best.pt@22222222", 3)):
        for _ in range(count):
            database.save_inspection(
                {
                    "source_type": "image",
                    "source_name": "photo.jpg",
                    "location": "Ring Road",
                    "severity_level": "Low",
                    "severity_score": 5.0,
                    "severity_reasons": ["seeded"],
                    "checkpoint_id": checkpoint,
                    "model_version": "1.0.0",
                    "dataset_version": "rdd2022-v1",
                    "app_version": "1.0.0",
                },
                [],
                db_path=db_path,
            )

    fingerprints = database.version_fingerprints(db_path)

    assert len(fingerprints) == 2
    assert {row["checkpoint_id"]: row["inspections"] for row in fingerprints} == {
        "best.pt@11111111": 2,
        "best.pt@22222222": 3,
    }


def test_an_empty_database_has_no_fingerprints(tmp_path):
    db_path = tmp_path / "empty.db"
    database.init_db(db_path)
    assert database.version_fingerprints(db_path) == []


def test_a_road_history_carries_the_stamps_a_trend_needs(tmp_path):
    db_path = tmp_path / "history.db"
    database.init_db(db_path)
    for index, checkpoint in enumerate(("best.pt@11111111", "best.pt@22222222")):
        database.save_inspection(
            {
                "source_type": "image",
                "source_name": f"photo{index}.jpg",
                "location": "Ring Road",
                "severity_level": "Low",
                "severity_score": 5.0,
                "severity_reasons": ["seeded"],
                "checkpoint_id": checkpoint,
                "app_version": "1.0.0",
            },
            [],
            db_path=db_path,
        )

    history = database.road_history("ring road", db_path=db_path)

    assert len(history) == 2
    assert {row["checkpoint_id"] for row in history} == {"best.pt@11111111", "best.pt@22222222"}
    assert versions.compare(history)["comparable"] is False
