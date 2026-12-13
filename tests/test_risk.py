"""Tests for the risk ranking: the order, the ties, and what the report says.

A ranking is a claim about which stretch comes first. Everything here exists so that claim
can be checked: the order rests on numbers the database already holds, an unscored record is
not quietly counted as zero, and a tie is decided by a named rule rather than by whatever
order a dictionary happened to be in.
"""

from __future__ import annotations

import sqlite3

import pytest

from app import database, risk


def _segment(path, name: str, label: str) -> int:
    road_id = database.create_road(name, db_path=path)
    return database.create_segment(road_id, label, db_path=path)


def _record(path, segment_id: int | None, priority: float | None, created_at: str = "2026-12-01T10:00:00+00:00") -> int:
    inspection_id = database.save_inspection(
        {
            "source_type": "image",
            "source_name": "photo.jpg",
            "location": "Ring Road",
            "severity_level": "Medium",
            "severity_score": 40.0,
            "severity_reasons": ["two defects detected"],
            "segment_id": segment_id,
            "created_at": created_at,
        },
        [],
        db_path=path,
    )
    with sqlite3.connect(path) as connection:
        connection.execute("UPDATE inspections SET priority_score = ? WHERE id = ?", (priority, inspection_id))
    return inspection_id


def _alert(path, inspection_id: int, status: str = "Pending") -> int:
    alert_id = database.create_alert(
        "ring road",
        "Medium",
        location_display="Ring Road",
        source_inspection_id=inspection_id,
        db_path=path,
    )
    if status != "Pending":
        database.update_alert_status(alert_id, status, "tester", db_path=path)
    return alert_id


def _by_label(ranking: list[dict]) -> dict[str, dict]:
    return {item["label"]: item for item in ranking}


def test_the_segment_with_the_highest_priority_record_comes_first(tmp_path):
    path = tmp_path / "db.db"
    database.init_db(path)
    mild = _segment(path, "Ring Road", "km 1-2")
    bad = _segment(path, "Ring Road", "km 2-3")
    _record(path, mild, 20.0)
    _record(path, bad, 90.0)
    ranking = risk.ranked_segments(db_path=path)
    assert [item["label"] for item in ranking] == ["km 2-3", "km 1-2"]
    assert ranking[0]["top_priority"] == 90.0
    assert ranking[0]["top_record"]["report_reference"] == ranking[0]["top_record"]["report_reference"]
    assert ranking[0]["rank"] == 1


def test_a_tie_on_the_highest_score_is_broken_by_the_count_at_or_above_the_threshold(tmp_path):
    path = tmp_path / "db.db"
    database.init_db(path)
    one_bad = _segment(path, "Ring Road", "one bad record")
    several_bad = _segment(path, "Ring Road", "several bad records")
    # Both segments reach the same highest score, so the first rule cannot separate them.
    _record(path, one_bad, 75.0)
    _record(path, several_bad, 75.0)
    _record(path, several_bad, risk.PRIORITY_THRESHOLD)
    _record(path, several_bad, 65.0)
    ranking = risk.ranked_segments(db_path=path)
    labels = [item["label"] for item in ranking]
    assert labels == ["several bad records", "one bad record"]
    first = ranking[0]
    assert first["top_priority"] == ranking[1]["top_priority"] == 75.0
    assert first["at_or_above"] == 3 and ranking[1]["at_or_above"] == 1
    assert first["decided_by"] == f"the count at or above {risk.PRIORITY_THRESHOLD:.0f}"
    # The last row is described by the rule that put it below the row above, not by its position.
    assert ranking[1]["decided_by"] == f"fewer records at or above {risk.PRIORITY_THRESHOLD:.0f}"


def test_a_tie_on_score_and_count_is_broken_by_open_alerts(tmp_path):
    path = tmp_path / "db.db"
    database.init_db(path)
    quiet = _segment(path, "Ring Road", "no alert")
    noisy = _segment(path, "Ring Road", "one open alert")
    _record(path, quiet, 80.0)
    inspection = _record(path, noisy, 80.0)
    _alert(path, inspection)
    ranking = risk.ranked_segments(db_path=path)
    assert [item["label"] for item in ranking] == ["one open alert", "no alert"]
    assert ranking[0]["decided_by"] == "the open alerts"
    assert ranking[0]["open_alerts"] == 1 and ranking[1]["open_alerts"] == 0


def test_a_resolved_alert_is_not_counted_as_open(tmp_path):
    path = tmp_path / "db.db"
    database.init_db(path)
    segment_id = _segment(path, "Ring Road", "resolved alert")
    inspection = _record(path, segment_id, 80.0)
    _alert(path, inspection, status="Resolved")
    ranking = risk.ranked_segments(db_path=path)
    assert ranking[0]["open_alerts"] == 0


def test_a_full_tie_is_broken_by_name_and_says_so(tmp_path):
    path = tmp_path / "db.db"
    database.init_db(path)
    second = _segment(path, "Ring Road", "b segment")
    first = _segment(path, "Ring Road", "a segment")
    _record(path, second, 70.0)
    _record(path, first, 70.0)
    ranking = risk.ranked_segments(db_path=path)
    assert [item["label"] for item in ranking] == ["a segment", "b segment"]
    assert ranking[0]["decided_by"] == "the name: every ranking number above is equal"
    assert ranking[1]["decided_by"] == "the name: every ranking number above is equal"
    # The same data ranked twice gives the same order: nothing depends on dictionary order.
    assert [item["label"] for item in risk.ranked_segments(db_path=path)] == ["a segment", "b segment"]


def test_an_unscored_record_is_not_counted_as_zero(tmp_path):
    path = tmp_path / "db.db"
    database.init_db(path)
    scored = _segment(path, "Ring Road", "scored")
    unscored = _segment(path, "Ring Road", "unscored")
    _record(path, scored, 30.0)
    _record(path, unscored, None)
    ranking = _by_label(risk.ranked_segments(db_path=path))
    assert ranking["unscored"]["top_priority"] is None
    assert ranking["unscored"]["unscored"] == 1
    assert ranking["unscored"]["scored"] == 0
    # A scored record of 30 outranks a segment whose only record nobody scored, and the
    # unscored segment is not treated as having scored 0.
    assert ranking["scored"]["rank"] == 1


def test_a_segment_with_no_record_ranks_last_and_is_not_scored(tmp_path):
    path = tmp_path / "db.db"
    database.init_db(path)
    with_record = _segment(path, "Ring Road", "with a record")
    _segment(path, "Ring Road", "empty")
    _record(path, with_record, 10.0)
    ranking = risk.ranked_segments(db_path=path)
    assert ranking[-1]["label"] == "empty"
    assert ranking[-1]["records"] == 0 and ranking[-1]["top_priority"] is None
    assert ranking[-1]["top_record"] is None


def test_the_ranking_pdf_carries_the_caveat_and_the_rows(tmp_path):
    path = tmp_path / "db.db"
    database.init_db(path)
    segment_id = _segment(path, "Ring Road", "km 1-2")
    _record(path, segment_id, 88.0)
    data = risk.safety_report_pdf(db_path=path)
    assert data.startswith(b"%PDF")
    # The document is written uncompressed, so what it says can be read back and checked.
    assert b"not a crash-risk assessment" in data
    assert b"km 1-2" in data
    assert b"88" in data


def test_a_segment_report_lists_its_records_most_urgent_first_and_names_the_unscored(tmp_path):
    path = tmp_path / "db.db"
    database.init_db(path)
    segment_id = _segment(path, "Ring Road", "km 1-2")
    low = _record(path, segment_id, 10.0, created_at="2026-12-01T10:00:00+00:00")
    high = _record(path, segment_id, 95.0, created_at="2026-12-02T10:00:00+00:00")
    unscored = _record(path, segment_id, None, created_at="2026-12-03T10:00:00+00:00")
    rows = risk.segment_records(segment_id, db_path=path)
    assert [row["id"] for row in rows] == [high, low, unscored]
    data = risk.safety_report_pdf(segment_id, db_path=path)
    assert data.startswith(b"%PDF")
    assert b"not scored" in data


def test_the_threshold_is_a_round_ten_the_project_already_uses():
    assert risk.PRIORITY_THRESHOLD == 60.0
    assert risk.PRIORITY_THRESHOLD % 10 == 0
