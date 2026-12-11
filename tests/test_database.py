"""Unit tests for the SQLite layer, including persistence across connections."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import database  # noqa: E402


@pytest.fixture()
def db_path(tmp_path):
    path = tmp_path / "test.db"
    database.init_db(path)
    return path


def make_record(**overrides):
    record = {
        "source_type": "image",
        "source_name": "road.jpg",
        "location": "Ring Road",
        "severity_level": "High",
        "severity_score": 71.5,
        "severity_reasons": ["pothole"],
        "recommendation": "inspect",
        "image_width": 640,
        "image_height": 480,
        "imgsz": 640,
        "conf_threshold": 0.25,
        "iou_threshold": 0.45,
        "model_weights": "best.pt",
    }
    record.update(overrides)
    return record


def make_detection(**overrides):
    detection = {"class_code": "D40", "confidence": 0.8, "x1": 1, "y1": 2, "x2": 30, "y2": 40, "area_ratio": 0.01}
    detection.update(overrides)
    return detection


def test_save_and_read_back(db_path):
    inspection_id = database.save_inspection(make_record(), [make_detection()], db_path=db_path)
    record = database.get_inspection(inspection_id, db_path=db_path)
    assert record["severity_level"] == "High"
    assert len(record["detections"]) == 1
    assert record["report_reference"].startswith("RIP-")


def test_history_survives_a_new_connection(db_path):
    database.save_inspection(make_record(), [make_detection()], db_path=db_path)
    # A separate call opens its own connection, which is what a restart looks like.
    assert len(database.list_inspections(db_path=db_path)) == 1


def test_optional_image_is_stored_only_when_given(db_path):
    without = database.save_inspection(make_record(), [make_detection()], db_path=db_path)
    with_image = database.save_inspection(
        make_record(), [make_detection()], db_path=db_path, original_jpeg=b"orig", annotated_jpeg=b"ann"
    )
    assert database.get_inspection(without, db_path=db_path)["annotated_jpeg"] is None
    assert database.get_inspection(with_image, db_path=db_path)["annotated_jpeg"] == b"ann"


def test_filters_and_ordering(db_path):
    database.save_inspection(make_record(severity_level="Low", severity_score=5.0), [], db_path=db_path)
    database.save_inspection(make_record(severity_level="High", severity_score=80.0), [make_detection()], db_path=db_path)
    assert len(database.list_inspections(severity="High", db_path=db_path)) == 1
    assert len(database.list_inspections(class_code="D40", db_path=db_path)) == 1
    assert len(database.list_inspections(text="Ring", db_path=db_path)) == 2
    worst = database.list_inspections(order="severity", db_path=db_path)[0]
    assert worst["severity_level"] == "High"


def test_location_summary_groups_case_insensitively(db_path):
    database.save_inspection(make_record(location="Ring Road"), [make_detection()], db_path=db_path)
    database.save_inspection(make_record(location="ring road "), [make_detection()], db_path=db_path)
    rows = database.location_summary(db_path=db_path)
    assert len(rows) == 1
    assert rows[0]["inspections"] == 2


def test_summary_counts_come_from_rows(db_path):
    database.save_inspection(make_record(), [make_detection(), make_detection(class_code="D00")], db_path=db_path)
    summary = database.summary(db_path=db_path)
    assert summary["inspections"] == 1
    assert summary["detections"] == 2
    assert summary["high_severity"] == 1


def test_delete_removes_detections_too(db_path):
    inspection_id = database.save_inspection(make_record(), [make_detection()], db_path=db_path)
    assert database.delete_inspection(inspection_id, db_path=db_path) is True
    assert database.get_inspection(inspection_id, db_path=db_path) is None
    assert database.summary(db_path=db_path)["detections"] == 0
