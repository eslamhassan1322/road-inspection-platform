"""Tests for the band thresholds as settings, and for the review-state queue hint.

Two things are being pinned here. A threshold that can change has to leave a record of who
changed it, and a band read later has to be read with the numbers it was computed under. And
the review state must be a queue hint with a named reason: it may never quietly move a band, a
severity or a priority.
"""

from __future__ import annotations

import json
import sqlite3

import pytest

from app import database, reports, review_state, settings, severity


def test_the_defaults_are_the_numbers_the_project_ships_with(tmp_path):
    path = tmp_path / "db.db"
    database.init_db(path)
    current = settings.thresholds(db_path=path)
    assert (current["high"], current["medium"]) == (0.70, 0.45)
    assert current["source"] == "default"
    assert current["unsupported_classes"] == ("D10", "D20")
    assert settings.band_notice(current) == ""


def test_a_change_is_stored_with_a_name_and_an_append_only_history(tmp_path):
    path = tmp_path / "db.db"
    database.init_db(path)
    settings.set_thresholds(0.60, 0.40, "Eslam", db_path=path)
    current = settings.thresholds(db_path=path)
    assert (current["high"], current["medium"]) == (0.60, 0.40)
    assert current["source"] == "settings"
    assert "not the shipped 0.70 and 0.45" in settings.band_notice(current)
    history = settings.events(db_path=path)
    assert [(row["key"], row["to_value"], row["changed_by"]) for row in history] == [
        ("band_high", "0.60", "Eslam"),
        ("band_medium", "0.40", "Eslam"),
    ]
    # The history is append-only: the database refuses to rewrite or delete an entry.
    with pytest.raises(sqlite3.IntegrityError):
        with sqlite3.connect(path) as connection:
            connection.execute("UPDATE settings_events SET changed_by = 'someone else' WHERE id = 1")


def test_a_change_with_no_name_is_refused(tmp_path):
    path = tmp_path / "db.db"
    database.init_db(path)
    with pytest.raises(settings.SettingsError):
        settings.set_thresholds(0.60, 0.40, "   ", db_path=path)


def test_thresholds_that_cannot_band_anything_are_refused(tmp_path):
    path = tmp_path / "db.db"
    database.init_db(path)
    for high, medium in ((0.40, 0.60), (0.5, 0.5), (1.2, 0.4), (0.7, 0.0)):
        with pytest.raises(settings.SettingsError):
            settings.set_thresholds(high, medium, "Eslam", db_path=path)


def test_a_band_computed_at_other_thresholds_says_so_in_its_label():
    assert severity.confidence_band(0.62) == "Medium"
    assert severity.confidence_band(0.62, high=0.60, medium=0.40) == "High"
    assert severity.confidence_band_label(0.62, high=0.60, medium=0.40) == "High (60% and above)"
    with pytest.raises(ValueError):
        severity.confidence_band(0.5, high=0.40, medium=0.60)


def test_the_review_state_names_each_condition_that_fired():
    low = review_state.review_state({"class_code": "D00", "confidence": 0.20}, thresholds={})
    assert low["needs_review"] is True
    assert low["reason_keys"] == ["low_band"]
    assert low["why"] == "its confidence band is Low"

    flagged = review_state.review_state(
        {"class_code": "D00", "confidence": 0.90}, quality_status="flagged", thresholds={}
    )
    assert flagged["reason_keys"] == ["quality"]
    assert "quality gate" in flagged["why"]

    unsupported = review_state.review_state(
        {"class_code": "D10", "confidence": 0.90}, unsupported_classes=("D10", "D20"), thresholds={}
    )
    assert unsupported["reason_keys"] == ["unsupported"]
    assert "not supported by the trained model" in unsupported["why"]

    all_three = review_state.review_state(
        {"class_code": "D20", "confidence": 0.10},
        quality_status="flagged",
        unsupported_classes=("D10", "D20"),
        thresholds={},
    )
    assert all_three["reason_keys"] == ["low_band", "quality", "unsupported"]
    assert all_three["label"] == "needs review"
    assert len(all_three["reasons"]) == 3

    clean = review_state.review_state(
        {"class_code": "D40", "confidence": 0.95}, quality_status="usable",
        unsupported_classes=("D10", "D20"), thresholds={},
    )
    assert clean["needs_review"] is False
    assert clean["label"] == "no review needed" and clean["why"] == ""


def test_the_review_state_never_moves_the_band_severity_or_priority():
    detection = {"class_code": "D10", "confidence": 0.90}
    state = review_state.review_state(detection, quality_status="flagged",
                                      unsupported_classes=("D10",), thresholds={})
    assert state["needs_review"] is True
    # The band is exactly what the confidence and thresholds say, whatever the queue hint does.
    assert state["band"] == severity.confidence_band(0.90)
    assert detection == {"class_code": "D10", "confidence": 0.90}


def test_a_record_stamps_the_thresholds_it_was_analysed_under(tmp_path):
    path = tmp_path / "db.db"
    database.init_db(path)
    settings.set_thresholds(0.60, 0.40, "Eslam", db_path=path)
    stamp = json.dumps({"high": 0.60, "medium": 0.40, "unsupported_classes": ["D10", "D20"]})
    inspection_id = database.save_inspection(
        {
            "source_type": "image",
            "source_name": "photo.jpg",
            "location": "Ring Road",
            "severity_level": "Low",
            "severity_score": 10.0,
            "severity_reasons": ["one defect detected"],
            "bands_json": stamp,
        },
        [],
        db_path=path,
    )
    stored = database.get_inspection(inspection_id, db_path=path)
    assert stored["bands_json"] == stamp
    # A record saved without a stamp keeps NULL: the thresholds it ran under are unknown, not guessed.
    other = database.save_inspection(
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
    )
    assert database.get_inspection(other, db_path=path)["bands_json"] is None


def test_the_csv_carries_the_thresholds_each_record_used():
    inspection = {
        "id": 1,
        "created_at": "2026-12-13T00:00:00+00:00",
        "source_type": "image",
        "source_name": "photo.jpg",
        "severity_level": "Medium",
        "severity_score": 40.0,
        "bands_json": json.dumps({"high": 0.60, "medium": 0.40}),
        "detections": [{"class_code": "D00", "confidence": 0.62, "x1": 1, "y1": 1, "x2": 2, "y2": 2, "area_ratio": 0.01}],
    }
    text = reports.build_csv([inspection]).decode("utf-8")
    header = text.splitlines()[0]
    assert "band_thresholds" in header
    row = text.splitlines()[1]
    assert "0.60/0.40" in row
    # 0.62 is High at 0.60, and Medium at the shipped 0.70: the stamp is what decides.
    assert "High" in row
