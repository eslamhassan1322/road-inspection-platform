"""Tests for the joined passes: what was seen twice, what is new, and what was not looked at.

Two rules are being pinned. A defect seen once and not again is **Potentially Repaired**, never
repaired, unless the register already holds a confirmed repair with its evidence. And a stretch
with no placed record is a gap, never a clean stretch: nothing here interpolates.
"""

from __future__ import annotations

import pytest

from app import database, progress


def _setup(path):
    database.init_db(path)
    road_id = database.create_road("Ring Road", db_path=path)
    segment_id = database.create_segment(road_id, "km 1-2", db_path=path)
    database.add_segment_points(segment_id, [(30.0, 31.0), (30.0, 31.010)], db_path=path)
    database.set_segment_tolerance(segment_id, 5.0, db_path=path)
    return segment_id


def _pass(path, segment_id, latitude, longitude, classes, created_at, survey_id=None, reference=None):
    detections = [
        {"class_code": code, "confidence": 0.9, "x1": 10, "y1": 10, "x2": 60, "y2": 60, "area_ratio": 0.02}
        for code in classes
    ]
    return database.save_inspection(
        {
            "source_type": "image",
            "source_name": "pass.jpg",
            "location": "Ring Road",
            "severity_level": "Medium",
            "severity_score": 40.0,
            "severity_reasons": ["one defect detected"],
            "segment_id": segment_id,
            "survey_id": survey_id,
            "latitude": latitude,
            "longitude": longitude,
            "gps_accuracy_m": 5.0,
            "created_at": created_at,
            "report_reference": reference,
        },
        detections,
        db_path=path,
    )


def test_a_pass_is_grouped_by_survey_when_there_is_one_and_by_day_otherwise(tmp_path):
    path = tmp_path / "db.db"
    segment_id = _setup(path)
    _pass(path, segment_id, 30.0, 31.001, ["D00"], "2026-12-01T09:00:00+00:00", survey_id=7)
    _pass(path, segment_id, 30.0, 31.002, ["D00"], "2026-12-01T09:30:00+00:00", survey_id=7)
    _pass(path, segment_id, 30.0, 31.003, ["D00"], "2026-12-05T09:00:00+00:00")
    passes = progress.passes_for_segment(segment_id, db_path=path)
    assert [item["grouped_by"] for item in passes] == ["survey", "day"]
    assert passes[0]["records"] == 2 and passes[1]["records"] == 1


def test_a_defect_seen_on_both_passes_is_still_open(tmp_path):
    path = tmp_path / "db.db"
    segment_id = _setup(path)
    first = _pass(path, segment_id, 30.0, 31.002, ["D00"], "2026-12-01T09:00:00+00:00")
    second = _pass(path, segment_id, 30.0, 31.0021, ["D00"], "2026-12-05T09:00:00+00:00")
    result = progress.between_passes(segment_id, ("day", "2026-12-01"), ("day", "2026-12-05"), db_path=path)
    assert len(result["still_open"]) == 1
    assert result["new"] == [] and result["not_seen_again"] == []
    assert result["still_open"][0]["class_code"] == "D00"


def test_a_defect_only_on_the_second_pass_is_new(tmp_path):
    path = tmp_path / "db.db"
    segment_id = _setup(path)
    _pass(path, segment_id, 30.0, 31.002, ["D00"], "2026-12-01T09:00:00+00:00")
    _pass(path, segment_id, 30.0, 31.006, ["D40"], "2026-12-05T09:00:00+00:00")
    result = progress.between_passes(segment_id, ("day", "2026-12-01"), ("day", "2026-12-05"), db_path=path)
    assert [row["class_code"] for row in result["new"]] == ["D40"]
    assert result["still_open"] == []


def test_a_defect_not_seen_again_is_potentially_repaired_and_never_repaired(tmp_path):
    path = tmp_path / "db.db"
    segment_id = _setup(path)
    _pass(path, segment_id, 30.0, 31.002, ["D00"], "2026-12-01T09:00:00+00:00")
    _pass(path, segment_id, 30.0, 31.006, ["D40"], "2026-12-05T09:00:00+00:00")
    result = progress.between_passes(segment_id, ("day", "2026-12-01"), ("day", "2026-12-05"), db_path=path)
    missing = result["not_seen_again"]
    assert [row["class_code"] for row in missing] == ["D00"]
    assert "Potentially Repaired" in missing[0]["reading"]
    assert "not a repair" in missing[0]["reading"]
    assert "fixed" not in missing[0]["reading"].lower()


def test_two_sightings_beyond_the_combined_accuracies_are_two_defects(tmp_path):
    path = tmp_path / "db.db"
    segment_id = _setup(path)
    # Both records are on the road, about 580 m apart along it, far beyond the 5 m + 5 m their
    # accuracies justify, so the register must not have merged them: same class is not same defect.
    _pass(path, segment_id, 30.0, 31.002, ["D00"], "2026-12-01T09:00:00+00:00")
    _pass(path, segment_id, 30.0, 31.008, ["D00"], "2026-12-05T09:00:00+00:00")
    result = progress.between_passes(segment_id, ("day", "2026-12-01"), ("day", "2026-12-05"), db_path=path)
    assert result["still_open"] == []
    assert len(result["new"]) == 1 and len(result["not_seen_again"]) == 1


def test_the_strip_has_three_states_and_sums_to_the_segment_length(tmp_path):
    path = tmp_path / "db.db"
    segment_id = _setup(path)
    # The first pass covers a stretch in the middle; the second covers a different, later stretch.
    _pass(path, segment_id, 30.0, 31.002, ["D00"], "2026-12-01T09:00:00+00:00")
    _pass(path, segment_id, 30.0, 31.003, ["D00"], "2026-12-01T09:10:00+00:00")
    _pass(path, segment_id, 30.0, 31.007, ["D00"], "2026-12-05T09:00:00+00:00")
    _pass(path, segment_id, 30.0, 31.008, ["D00"], "2026-12-05T09:10:00+00:00")
    result = progress.between_passes(segment_id, ("day", "2026-12-01"), ("day", "2026-12-05"), db_path=path)
    states = [piece["state"] for piece in result["strip"]]
    assert "first" in states and "neither" in states
    assert "both" not in states
    total = sum(piece["length_m"] for piece in result["strip"])
    assert abs(total - result["length_m"]) < 0.2
    assert abs(result["covered_m"] + result["unmeasured_m"] - result["length_m"]) < 0.2
    # A gap is named as a gap, not as a clean stretch.
    for piece in result["strip"]:
        assert piece["label"] == progress.STATES[piece["state"]]


def test_a_position_inside_a_gap_is_a_gap_and_never_snapped_to_a_neighbour(tmp_path):
    path = tmp_path / "db.db"
    segment_id = _setup(path)
    _pass(path, segment_id, 30.0, 31.001, ["D00"], "2026-12-01T09:00:00+00:00")
    _pass(path, segment_id, 30.0, 31.009, ["D00"], "2026-12-05T09:00:00+00:00")
    result = progress.between_passes(segment_id, ("day", "2026-12-01"), ("day", "2026-12-05"), db_path=path)
    # The middle of the segment is inside nobody's span: the strip must contain a stretch that
    # covers it and is called neither.
    middle = result["length_m"] / 2
    covering = [piece for piece in result["strip"] if piece["from_m"] <= middle <= piece["to_m"]]
    assert covering and covering[0]["state"] == "neither"


def test_comparing_a_pass_with_itself_is_refused(tmp_path):
    path = tmp_path / "db.db"
    segment_id = _setup(path)
    _pass(path, segment_id, 30.0, 31.002, ["D00"], "2026-12-01T09:00:00+00:00")
    with pytest.raises(ValueError):
        progress.between_passes(segment_id, ("day", "2026-12-01"), ("day", "2026-12-01"), db_path=path)


def test_a_record_covers_only_its_own_window_not_the_stretch_to_the_next(tmp_path):
    """Coverage is the width a record's own accuracy and the segment's tolerance justify."""
    path = tmp_path / "db.db"
    segment_id = _setup(path)
    # Two records on the second pass, roughly 380 m apart, both with 5 m accuracy against a 5 m
    # tolerance, so each covers about 10 m either side of itself and nothing in between.
    _pass(path, segment_id, 30.0, 31.002, ["D00"], "2026-12-05T09:00:00+00:00")
    _pass(path, segment_id, 30.0, 31.006, ["D40"], "2026-12-05T09:10:00+00:00")
    _pass(path, segment_id, 30.0, 31.004, ["D20"], "2026-12-01T09:00:00+00:00")
    result = progress.between_passes(segment_id, ("day", "2026-12-01"), ("day", "2026-12-05"), db_path=path)
    middle = 963.0 / 2  # about halfway along this segment
    covering = [piece for piece in result["strip"] if piece["from_m"] <= middle <= piece["to_m"]]
    assert covering, "the strip must describe every metre"
    assert covering[0]["state"] in {"first", "neither"}
    assert covering[0]["state"] != "both"
    # And the metres covered are far smaller than the segment, because two records are two points.
    assert result["covered_m"] < result["length_m"] / 2


def test_each_list_carries_its_own_reading():
    """A default reading that suits one list reads as a contradiction under another."""
    import sqlite3, tempfile, pathlib
    tmp = pathlib.Path(tempfile.mkdtemp()) / "db.db"
    segment_id = _setup(tmp)
    _pass(tmp, segment_id, 30.0, 31.002, ["D00", "D10"], "2026-12-01T09:00:00+00:00")
    _pass(tmp, segment_id, 30.0, 31.002, ["D00"], "2026-12-05T09:00:00+00:00")
    _pass(tmp, segment_id, 30.0, 31.006, ["D40"], "2026-12-05T09:10:00+00:00")
    result = progress.between_passes(segment_id, ("day", "2026-12-01"), ("day", "2026-12-05"), db_path=tmp)
    assert all(row["reading"] == "seen on both passes" for row in result["still_open"])
    assert all(row["reading"] == "no visit from the first pass" for row in result["new"])
    assert all("Potentially Repaired" in row["reading"] for row in result["not_seen_again"])
    readings = {row["reading"] for rows in (result["still_open"], result["new"], result["not_seen_again"]) for row in rows}
    assert len(readings) == 3


def test_a_defect_from_an_unplaced_record_is_not_counted_as_evidence(tmp_path):
    """A record with no position cannot say which stretch its defect belongs to."""
    path = tmp_path / "db.db"
    segment_id = _setup(path)
    # First pass: one placed record with a D00.
    _pass(path, segment_id, 30.0, 31.002, ["D00"], "2026-12-01T09:00:00+00:00")
    # Second pass: one placed record with a D00 (matched), and one record 445 m off the road whose
    # D10 the register rightly refuses to merge with anything.
    _pass(path, segment_id, 30.0, 31.002, ["D00"], "2026-12-05T09:00:00+00:00")
    off_road = _pass(path, segment_id, 30.004, 31.002, ["D10"], "2026-12-05T09:30:00+00:00")
    result = progress.between_passes(segment_id, ("day", "2026-12-01"), ("day", "2026-12-05"), db_path=path)
    assert [row["class_code"] for row in result["still_open"]] == ["D00"]
    assert result["new"] == [], "the D10 came from a record that is not on the segment"
    assert result["not_seen_again"] == []
    assert [row["id"] for row in result["unplaced_records"]] == [off_road]
    assert result["unplaced_records"][0]["pass"] == "second"


def test_the_counts_do_not_change_when_a_pass_has_only_unplaced_records(tmp_path):
    path = tmp_path / "db.db"
    segment_id = _setup(path)
    _pass(path, segment_id, 30.0, 31.002, ["D00"], "2026-12-01T09:00:00+00:00")
    _pass(path, segment_id, 30.004, 31.002, ["D10"], "2026-12-05T09:00:00+00:00")
    result = progress.between_passes(segment_id, ("day", "2026-12-01"), ("day", "2026-12-05"), db_path=path)
    # Nothing the second pass recorded counts as evidence, because it has no placed record at all:
    # the first pass's D00 is therefore not seen again, and nothing is new.
    assert result["new"] == []
    assert [row["class_code"] for row in result["not_seen_again"]] == ["D00"]
    assert len(result["unplaced_records"]) == 1
