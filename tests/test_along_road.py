"""Tests for along-road positioning: the projection, the refusals, and the migration.

A placed record claims that its position along a road is known. Everything here exists to
keep that claim true: the projection is checked against hand-computed values on a path with
a bend, every refusal is pinned, and a segment that cannot be given geometry is kept and
named rather than dropped.
"""

from __future__ import annotations

import math
import sqlite3

import pytest

from app import database, geo, rci

# A path that bends: 0.01 degrees of longitude east (963 m at this latitude), then 0.005
# degrees north (556 m). Two legs, so a chord would give a different answer than the path.
BENT = [
    {"latitude": 30.0, "longitude": 31.0, "accuracy_m": None},
    {"latitude": 30.0, "longitude": 31.01, "accuracy_m": None},
    {"latitude": 30.005, "longitude": 31.01, "accuracy_m": None},
]


def test_the_length_of_a_path_is_the_sum_of_its_legs():
    length = geo.path_length_m(BENT)
    first_leg = geo.distance_m(30.0, 31.0, 30.0, 31.01)
    second_leg = geo.distance_m(30.0, 31.01, 30.005, 31.01)
    assert length == pytest.approx(first_leg + second_leg, rel=1e-6)
    assert length == pytest.approx(963.0 + 556.0, rel=0.01)


def test_a_chord_is_shorter_than_the_path_it_replaces():
    """The number the path exists to fix: a chord across a bend is shorter than the road."""
    first_leg = geo.distance_m(30.0, 31.0, 30.0, 31.01)
    second_leg = geo.distance_m(30.0, 31.01, 30.005, 31.01)
    chord = geo.path_length_m([BENT[0], BENT[2]])
    assert chord == pytest.approx(math.hypot(first_leg, second_leg), rel=1e-6)
    assert chord < geo.path_length_m(BENT)
    shortfall = 1 - chord / geo.path_length_m(BENT)
    assert shortfall > 0.2, f"a right-angled bend should cost more than a fifth: {shortfall:.0%}"


def test_a_fix_on_the_first_leg_is_placed_by_its_distance_along():
    placed = geo.project_onto_path(30.0, 31.005, 5.0, BENT, 0.0)
    assert placed["placed"] is True
    assert placed["leg"] == 0
    assert placed["along_m"] == pytest.approx(481.5, abs=1.0)
    assert placed["offset_m"] == pytest.approx(0.0, abs=0.5)


def test_a_fix_past_the_bend_is_measured_along_both_legs():
    placed = geo.project_onto_path(30.0025, 31.01, 5.0, BENT, 0.0)
    assert placed["placed"] is True
    assert placed["leg"] == 1
    first_leg = geo.distance_m(30.0, 31.0, 30.0, 31.01)
    assert placed["along_m"] == pytest.approx(first_leg + 278.0, abs=2.0)


def test_a_fix_that_is_not_on_the_road_is_refused_rather_than_clamped():
    placed = geo.project_onto_path(30.002, 31.005, 5.0, BENT, 0.0)  # about 220 m north of the road
    assert placed["placed"] is False
    assert placed["along_m"] is None
    assert "more than the" in placed["reason"]
    assert placed["offset_m"] > placed["allowed_m"]


def test_a_fix_with_no_accuracy_is_never_placed():
    placed = geo.project_onto_path(30.0, 31.005, None, BENT, 0.0)
    assert placed["placed"] is False
    assert "no recorded accuracy" in placed["reason"]


def test_a_record_with_no_coordinate_is_never_placed():
    placed = geo.project_onto_path(None, None, 5.0, BENT, 0.0)
    assert placed["placed"] is False
    assert "no coordinate" in placed["reason"]


def test_a_segment_without_geometry_places_nothing():
    assert geo.project_onto_path(30.0, 31.0, 5.0, [], 0.0)["placed"] is False
    assert geo.project_onto_path(30.0, 31.0, 5.0, BENT[:1], 0.0)["placed"] is False


def test_a_stated_tolerance_widens_what_counts_as_on_the_road():
    """The tolerance is a person saying how wide the road is, not a guess from the fix."""
    off_by_ten_metres = geo.project_onto_path(30.00009, 31.005, 5.0, BENT, 0.0)  # about 10 m off
    assert off_by_ten_metres["placed"] is False
    assert geo.project_onto_path(30.00009, 31.005, 5.0, BENT, 10.0)["placed"] is True
    assert geo.project_onto_path(30.00009, 31.005, 5.0, BENT, 10.0)["allowed_m"] == 15.0


def test_a_segment_with_no_stated_tolerance_places_nothing():
    placed = geo.project_onto_path(30.0, 31.005, 5.0, BENT, None)
    assert placed["placed"] is False
    assert placed["reason"] == "this segment has no stated tolerance"
    assert placed["along_m"] is None


# -- the migration ----------------------------------------------------------


def legacy_database(path) -> None:
    """A database shaped before segments had a path, with three segments in it."""
    database.init_db(path)
    with sqlite3.connect(path) as connection:
        connection.execute("DROP TABLE segment_points")
        now = "2026-12-01T10:00:00+00:00"
        connection.executemany(
            "INSERT INTO roads (name, name_key, created_at) VALUES (?, ?, ?)",
            [("Ring Road", "ring road", now)],
        )
        connection.executemany(
            "INSERT INTO road_segments (road_id, label, start_lat, start_lon, end_lat, end_lon, created_at) "
            "VALUES (1, ?, ?, ?, ?, ?, ?)",
            [
                ("both ends", 30.0, 31.0, 30.01, 31.0, now),
                ("no start", None, None, 30.02, 31.0, now),
                ("half a start", 30.03, None, 30.04, 31.0, now),
            ],
        )


def test_an_existing_two_endpoint_segment_becomes_a_two_point_path(tmp_path, capsys):
    path = tmp_path / "legacy.db"
    legacy_database(path)
    database.init_db(path)
    points = database.segment_points(1, db_path=path)
    assert [round(point["latitude"], 4) for point in points] == [30.0, 30.01]
    assert [point["position"] for point in points] == [0, 1]
    printed = capsys.readouterr().out
    assert "1 segment(s) now have a two-point path" in printed


def test_a_segment_without_usable_endpoints_is_kept_and_named(tmp_path, capsys):
    path = tmp_path / "legacy.db"
    legacy_database(path)
    database.init_db(path)
    with database.connect(path) as connection:
        labels = [row["label"] for row in connection.execute("SELECT label FROM road_segments ORDER BY id")]
    assert labels == ["both ends", "no start", "half a start"], "nothing is dropped"
    assert database.segment_points(2, db_path=path) == []
    # The one segment that could be converted is reported; the two that could not are not
    # dropped and are shown on the roads page, where a person can fill the coordinates in.
    printed = capsys.readouterr().out
    assert "1 segment(s) now have a two-point path" in printed
    assert "kept without geometry" not in printed
    # and every segment is named as having no stated tolerance, rather than being given one
    assert "3 segment(s) have no stated tolerance" in printed


def test_the_migration_runs_once(tmp_path, capsys):
    path = tmp_path / "legacy.db"
    legacy_database(path)
    database.init_db(path)
    capsys.readouterr()
    database.init_db(path)
    assert "segment geometry:" not in capsys.readouterr().out
    assert len(database.segment_points(1, db_path=path)) == 2


def test_a_path_can_be_replaced_and_a_bad_point_is_refused(tmp_path):
    path = tmp_path / "db.db"
    database.init_db(path)
    road_id = database.create_road("Ring Road", db_path=path)
    segment_id = database.create_segment(road_id, "km 1-2", db_path=path)
    assert database.add_segment_points(segment_id, [(30.0, 31.0), (30.0, 31.01)], db_path=path) == 2
    assert len(database.segment_points(segment_id, db_path=path)) == 2
    assert database.add_segment_points(segment_id, [(30.0, 31.0), (30.0, 31.01), (30.001, 31.02)], db_path=path) == 3
    assert len(database.segment_points(segment_id, db_path=path)) == 3
    with pytest.raises(ValueError):
        database.add_segment_points(segment_id, [(30.0, 31.0)], db_path=path)
    with pytest.raises(ValueError):
        database.add_segment_points(segment_id, [(30.0, 31.0), (999.0, 31.0)], db_path=path)


# -- the record -------------------------------------------------------------


def record(path, segment_id=None, latitude=None, longitude=None, accuracy=None) -> int:
    return database.save_inspection(
        {
            "source_type": "image",
            "source_name": "photo.jpg",
            "location": "Ring Road",
            "severity_level": "Low",
            "severity_score": 10.0,
            "severity_reasons": ["one defect detected"],
            "segment_id": segment_id,
            "latitude": latitude,
            "longitude": longitude,
            "gps_accuracy_m": accuracy,
            "gps_source": "exif" if latitude is not None else None,
        },
        [{"class_code": "D40", "confidence": 0.5, "x1": 1.0, "y1": 1.0, "x2": 20.0, "y2": 20.0, "area_ratio": 0.01}],
        db_path=path,
    )


def test_saving_a_record_places_it_along_its_segment(tmp_path):
    path = tmp_path / "db.db"
    database.init_db(path)
    road_id = database.create_road("Ring Road", db_path=path)
    segment_id = database.create_segment(road_id, "km 1-2", db_path=path)
    database.add_segment_points(segment_id, [(30.0, 31.0), (30.0, 31.01)], db_path=path)
    database.set_segment_tolerance(segment_id, 0.0, db_path=path)
    inspection_id = record(path, segment_id, 30.0, 31.005, 5.0)
    stored = database.get_inspection(inspection_id, db_path=path)
    assert stored["along_m"] == pytest.approx(481.5, abs=1.0)
    assert stored["offset_m"] == pytest.approx(0.0, abs=0.5)


def test_a_record_off_the_road_keeps_null_and_says_why(tmp_path):
    path = tmp_path / "db.db"
    database.init_db(path)
    road_id = database.create_road("Ring Road", db_path=path)
    segment_id = database.create_segment(road_id, "km 1-2", db_path=path)
    database.add_segment_points(segment_id, [(30.0, 31.0), (30.0, 31.01)], db_path=path)
    database.set_segment_tolerance(segment_id, 0.0, db_path=path)
    inspection_id = record(path, segment_id, 30.002, 31.005, 5.0)
    stored = database.get_inspection(inspection_id, db_path=path)
    assert stored["along_m"] is None and stored["offset_m"] is None
    placed = database.place_on_segment(inspection_id, db_path=path)
    assert placed["placed"] is False and "more than the" in placed["reason"]


def test_a_record_on_a_segment_without_a_tolerance_keeps_null_and_says_why(tmp_path):
    path = tmp_path / "db.db"
    database.init_db(path)
    road_id = database.create_road("Ring Road", db_path=path)
    segment_id = database.create_segment(road_id, "km 1-2", db_path=path)
    database.add_segment_points(segment_id, [(30.0, 31.0), (30.0, 31.01)], db_path=path)
    inspection_id = record(path, segment_id, 30.0, 31.005, 5.0)
    assert database.get_inspection(inspection_id, db_path=path)["along_m"] is None
    placed = database.place_on_segment(inspection_id, db_path=path)
    assert placed["reason"] == "this segment has no stated tolerance"


def test_a_tolerance_is_a_width_in_metres_and_is_refused_outside_that(tmp_path):
    path = tmp_path / "db.db"
    database.init_db(path)
    road_id = database.create_road("Ring Road", db_path=path)
    segment_id = database.create_segment(road_id, "km 1-2", db_path=path)
    database.set_segment_tolerance(segment_id, 12.5, db_path=path)
    assert database.segment_tolerance(segment_id, db_path=path) == 12.5
    for bad in (-1, 501):
        with pytest.raises(ValueError):
            database.set_segment_tolerance(segment_id, bad, db_path=path)


def test_a_record_with_no_accuracy_keeps_null(tmp_path):
    path = tmp_path / "db.db"
    database.init_db(path)
    road_id = database.create_road("Ring Road", db_path=path)
    segment_id = database.create_segment(road_id, "km 1-2", db_path=path)
    database.add_segment_points(segment_id, [(30.0, 31.0), (30.0, 31.01)], db_path=path)
    inspection_id = record(path, segment_id, 30.0, 31.005, None)
    assert database.get_inspection(inspection_id, db_path=path)["along_m"] is None


def test_placing_never_moves_the_coordinate(tmp_path):
    path = tmp_path / "db.db"
    database.init_db(path)
    road_id = database.create_road("Ring Road", db_path=path)
    segment_id = database.create_segment(road_id, "km 1-2", db_path=path)
    database.add_segment_points(segment_id, [(30.0, 31.0), (30.0, 31.01)], db_path=path)
    database.set_segment_tolerance(segment_id, 0.0, db_path=path)
    inspection_id = record(path, segment_id, 30.0, 31.005, 5.0)
    stored = database.get_inspection(inspection_id, db_path=path)
    assert stored["latitude"] == 30.0 and stored["longitude"] == 31.005


# -- the pass view ----------------------------------------------------------


def test_a_pass_lists_records_in_along_road_order(tmp_path):
    path = tmp_path / "db.db"
    database.init_db(path)
    road_id = database.create_road("Ring Road", db_path=path)
    segment_id = database.create_segment(road_id, "km 1-2", db_path=path)
    database.add_segment_points(segment_id, [(30.0, 31.0), (30.0, 31.01)], db_path=path)
    database.set_segment_tolerance(segment_id, 0.0, db_path=path)
    near_end = record(path, segment_id, 30.0, 31.002, 5.0)
    near_start = record(path, segment_id, 30.0, 31.008, 5.0)
    summary = database.segment_pass(segment_id, db_path=path)
    assert [row["id"] for row in summary["placed"]] == [near_end, near_start]
    assert summary["placed"][0]["along_m"] < summary["placed"][1]["along_m"]
    assert summary["unplaced"] == []
    assert summary["points"] == 2 and summary["tolerance_m"] == 0.0


def test_a_pass_shows_the_records_it_could_not_place_and_why(tmp_path):
    path = tmp_path / "db.db"
    database.init_db(path)
    road_id = database.create_road("Ring Road", db_path=path)
    segment_id = database.create_segment(road_id, "km 1-2", db_path=path)
    database.add_segment_points(segment_id, [(30.0, 31.0), (30.0, 31.01)], db_path=path)
    database.set_segment_tolerance(segment_id, 0.0, db_path=path)
    record(path, segment_id, 30.0, 31.005, 5.0)
    record(path, segment_id, 30.002, 31.005, 5.0)   # off the road
    record(path, segment_id, 30.0, 31.006, None)    # no accuracy
    record(path, segment_id, None, None, None)      # no coordinate
    summary = database.segment_pass(segment_id, db_path=path)
    assert len(summary["placed"]) == 1
    reasons = {row["reason"] for row in summary["unplaced"]}
    assert len(reasons) == 3
    assert "no recorded accuracy, so the offset cannot be judged" in reasons
    assert "no coordinate on this record" in reasons
    # The off-road record says how far off it is, rather than only that it is off.
    assert any("m from the road, more than the" in reason for reason in reasons)


def test_a_pass_on_a_segment_with_no_tolerance_says_so_for_every_record(tmp_path):
    path = tmp_path / "db.db"
    database.init_db(path)
    road_id = database.create_road("Ring Road", db_path=path)
    segment_id = database.create_segment(road_id, "km 1-2", db_path=path)
    database.add_segment_points(segment_id, [(30.0, 31.0), (30.0, 31.01)], db_path=path)
    record(path, segment_id, 30.0, 31.005, 5.0)
    summary = database.segment_pass(segment_id, db_path=path)
    assert summary["placed"] == []
    assert {row["reason"] for row in summary["unplaced"]} == {"this segment has no stated tolerance"}


def _forget_position(path, inspection_id):
    """Make a record look like one saved before along-road placement existed."""
    with sqlite3.connect(path) as connection:
        connection.execute("UPDATE inspections SET along_m = NULL, offset_m = NULL WHERE id = ?", (inspection_id,))
    return inspection_id


def test_a_record_saved_before_placement_is_worked_out_rather_than_called_off_the_road(tmp_path):
    path = tmp_path / "db.db"
    database.init_db(path)
    road_id = database.create_road("Ring Road", db_path=path)
    segment_id = database.create_segment(road_id, "km 1-2", db_path=path)
    database.add_segment_points(segment_id, [(30.0, 31.0), (30.0, 31.01)], db_path=path)
    database.set_segment_tolerance(segment_id, 0.0, db_path=path)
    old = _forget_position(path, record(path, segment_id, 30.0, 31.004, 5.0))
    summary = database.segment_pass(segment_id, db_path=path)
    assert [row["id"] for row in summary["placed"]] == [old]
    assert summary["placed"][0]["computed_now"] is True
    assert summary["computed_now"] == 1
    assert summary["unplaced"] == []
    # The stored row is left alone: the position is worked out for the view, not written back.
    assert database.get_inspection(old, db_path=path)["along_m"] is None


def test_a_record_saved_before_placement_that_is_off_the_road_says_how_far(tmp_path):
    path = tmp_path / "db.db"
    database.init_db(path)
    road_id = database.create_road("Ring Road", db_path=path)
    segment_id = database.create_segment(road_id, "km 1-2", db_path=path)
    database.add_segment_points(segment_id, [(30.0, 31.0), (30.0, 31.01)], db_path=path)
    database.set_segment_tolerance(segment_id, 0.0, db_path=path)
    far = _forget_position(path, record(path, segment_id, 30.0, 31.05, 5.0))
    summary = database.segment_pass(segment_id, db_path=path)
    assert summary["placed"] == []
    assert [row["id"] for row in summary["unplaced"]] == [far]
    assert "m from the road" in summary["unplaced"][0]["reason"]
    assert summary["computed_now"] == 0


# -- the backfill, and the length fact --------------------------------------


def test_a_backfill_marks_what_it_worked_out(tmp_path):
    path = tmp_path / "db.db"
    database.init_db(path)
    road_id = database.create_road("Ring Road", db_path=path)
    segment_id = database.create_segment(road_id, "km 1-2", db_path=path)
    database.add_segment_points(segment_id, [(30.0, 31.0), (30.0, 31.01)], db_path=path)
    database.set_segment_tolerance(segment_id, 0.0, db_path=path)
    old = _forget_position(path, record(path, segment_id, 30.0, 31.004, 5.0))
    result = database.backfill_along_positions(path, when="2026-12-13T05:00:00+00:00")
    assert [row["id"] for row in result["placed"]] == [old]
    stored = database.get_inspection(old, db_path=path)
    assert stored["along_m"] is not None and stored["offset_m"] is not None
    assert stored["backfilled_at"] == "2026-12-13T05:00:00+00:00"
    # The coordinate is untouched: the position was worked out, the fix was not moved.
    assert stored["latitude"] == 30.0 and stored["longitude"] == 31.004
    # A second run has nothing left to do.
    again = database.backfill_along_positions(path)
    assert again["considered"] == 0 and again["placed"] == []


def test_a_backfill_leaves_a_record_it_cannot_place_alone(tmp_path):
    path = tmp_path / "db.db"
    database.init_db(path)
    road_id = database.create_road("Ring Road", db_path=path)
    segment_id = database.create_segment(road_id, "km 1-2", db_path=path)
    database.add_segment_points(segment_id, [(30.0, 31.0), (30.0, 31.01)], db_path=path)
    database.set_segment_tolerance(segment_id, 0.0, db_path=path)
    far = _forget_position(path, record(path, segment_id, 30.0, 31.05, 5.0))
    result = database.backfill_along_positions(path)
    assert result["placed"] == []
    assert [row["id"] for row in result["refused"]] == [far]
    assert "m from the road" in result["refused"][0]["reason"]
    stored = database.get_inspection(far, db_path=path)
    assert stored["along_m"] is None and stored["backfilled_at"] is None


def test_a_backfilled_position_says_so_in_the_pass_view(tmp_path):
    path = tmp_path / "db.db"
    database.init_db(path)
    road_id = database.create_road("Ring Road", db_path=path)
    segment_id = database.create_segment(road_id, "km 1-2", db_path=path)
    database.add_segment_points(segment_id, [(30.0, 31.0), (30.0, 31.01)], db_path=path)
    database.set_segment_tolerance(segment_id, 0.0, db_path=path)
    _forget_position(path, record(path, segment_id, 30.0, 31.004, 5.0))
    database.backfill_along_positions(path, when="2026-12-13T05:00:00+00:00")
    summary = database.segment_pass(segment_id, db_path=path)
    assert summary["computed_now"] == 0
    assert summary["placed"][0]["backfilled_at"] == "2026-12-13T05:00:00+00:00"


def _inspections(segment_id, positions):
    return [{"segment_id": segment_id, "along_m": along} for along in positions]


def test_measured_length_is_the_span_between_the_first_and_last_placed_record():
    measured = rci.measured_length(_inspections(1, [100.0, 700.0]), {1: 1000.0})
    assert measured["span_m"] == 600.0 and measured["length_m"] == 1000.0
    assert measured["headline"].startswith("600 m of 1000 m")
    assert "60%" in measured["headline"]


def test_measured_length_counts_unplaced_records_as_gaps():
    inspections = _inspections(1, [100.0, 700.0]) + [{"segment_id": 1, "along_m": None}]
    measured = rci.measured_length(inspections, {1: 1000.0})
    assert measured["unplaced"] == 1
    assert measured["headline"].endswith("1 record not placed")


def test_one_placed_record_is_a_point_not_a_stretch():
    measured = rci.measured_length(_inspections(1, [400.0]), {1: 1000.0})
    assert measured["span_m"] == 0.0
    assert measured["headline"] == "0 m of 1000 m (one placed point)"


def test_no_geometry_means_no_length_claimed():
    assert rci.measured_length([], {})["headline"] == "no placed record, so no length is measured"
    measured = rci.measured_length(_inspections(1, [10.0, 20.0]), {})
    assert "no length is measured" in measured["headline"]


def test_the_length_fact_does_not_move_the_score():
    inspections = [
        {"id": 1, "class_counts": {"D00": 2}, "area_share": 0.02, "severity_score": 40.0,
         "created_at": "2026-12-01T10:00:00+00:00", "detection_count": 2, "survey_id": None},
        {"id": 2, "class_counts": {"D10": 1}, "area_share": 0.01, "severity_score": 55.0,
         "created_at": "2026-12-03T10:00:00+00:00", "detection_count": 1, "survey_id": None},
    ]
    plain = rci.score_road(inspections)
    with_positions = rci.score_road([{**item, "segment_id": 1, "along_m": 100.0 * index} for index, item in enumerate(inspections)])
    assert plain["score"] == with_positions["score"]
    assert plain["coverage"] == with_positions["coverage"]
