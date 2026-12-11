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
