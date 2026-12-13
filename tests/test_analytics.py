"""Tests for the consolidated analytics numbers in ``app.analytics``.

What these pin down, and why each one is here:

* An empty database reports zeros and empty lists. The page must not fill a demo gap
  with a plausible number, so the empty case is asserted rather than eyeballed.
* Every figure is checked against a hand-counted seed, not against another query. If
  the page and the dashboard ever disagree, one of these fails.
* A month with no inspection is absent from the series rather than zero, because a gap
  in inspection activity must not read as a fall in damage.
* An unscored priority is counted separately from a priority of zero, because zero is
  a real answer from the rule and "no score" is not.
* The road score keeps its provisional flag, so a single photo is never promoted to a
  road condition by the analytics page.
"""

from __future__ import annotations

from app import analytics, database


def record(
    *,
    created_at: str,
    location: str | None = "Ring Road",
    severity_level: str = "Low",
    severity_score: float = 5.0,
    road_type: str = "local",
    priority_score: float | None = 5.0,
    latitude: float | None = None,
    longitude: float | None = None,
    district: str | None = None,
    created_by: str | None = "inspector",
    source_type: str = "image",
) -> dict:
    """One inspection record with the fields analytics reads."""
    return {
        "source_type": source_type,
        "source_name": "photo.jpg",
        "location": location,
        "created_at": created_at,
        "severity_level": severity_level,
        "severity_score": severity_score,
        "severity_reasons": ["seeded"],
        "road_type": road_type,
        "priority_score": priority_score,
        "latitude": latitude,
        "longitude": longitude,
        "district": district,
        "created_by": created_by,
    }


def detection(class_code: str, confidence: float = 0.5, area_ratio: float = 0.02) -> dict:
    return {
        "class_code": class_code,
        "class_name": class_code,
        "confidence": confidence,
        "x1": 0.1,
        "y1": 0.1,
        "x2": 0.3,
        "y2": 0.3,
        "area_ratio": area_ratio,
    }


def seed(db_path) -> None:
    """Three inspections over two months on two roads, hand-counted below."""
    database.init_db(db_path)

    # December: Ring Road, High, two defects.
    database.save_inspection(
        record(
            created_at="2026-12-10T09:00:00+00:00",
            location="Ring Road",
            severity_level="High",
            severity_score=72.0,
            road_type="highway",
            priority_score=100.0,
            latitude=30.05,
            longitude=31.24,
            district="Maadi",
        ),
        [detection("D40", 0.8, 0.05), detection("D00", 0.6, 0.01)],
        db_path=db_path,
    )
    # December: Ring Road again, Medium, one defect, no coordinate.
    database.save_inspection(
        record(
            created_at="2026-12-11T10:00:00+00:00",
            location="Ring Road",
            severity_level="Medium",
            severity_score=40.0,
            road_type="arterial",
            priority_score=50.0,
            district="Maadi",
        ),
        [detection("D20", 0.4, 0.02)],
        db_path=db_path,
    )
    # November: a different road, Low, one defect, and no priority score at all.
    database.save_inspection(
        record(
            created_at="2026-11-02T08:00:00+00:00",
            location="Suez Road",
            severity_level="Low",
            severity_score=10.0,
            priority_score=None,
            created_by=None,
            source_type="video",
        ),
        [detection("D10", 0.3, 0.01)],
        db_path=db_path,
    )


# -- the empty database ------------------------------------------------------


def test_an_empty_database_reports_zeros_and_no_plausible_demo_numbers(tmp_path):
    db_path = tmp_path / "empty.db"
    database.init_db(db_path)

    data = analytics.overview(db_path)

    assert data["empty"] is True
    assert data["totals"]["inspections"] == 0
    assert data["totals"]["detections"] == 0
    assert data["defects_by_class"] == []
    assert data["by_month"] == []
    assert data["condition"]["roads_scored"] == 0
    assert data["condition"]["worst"] == []
    assert data["priority"]["scored"] == 0
    assert data["risk"]["hotspots"] == []
    assert data["comparison"]["current"] is None
    assert data["surveys"] == 0


def test_defects_by_severity_lists_every_level_even_when_empty(tmp_path):
    db_path = tmp_path / "empty.db"
    database.init_db(db_path)

    rows = analytics.defects_by_severity(db_path)

    assert [row["severity_level"] for row in rows] == ["High", "Medium", "Low"]
    assert all(row["inspections"] == 0 and row["defects"] == 0 for row in rows)


# -- the hand-counted seed ---------------------------------------------------


def test_totals_match_a_hand_count(tmp_path):
    db_path = tmp_path / "seeded.db"
    seed(db_path)

    data = analytics.overview(db_path)

    assert data["empty"] is False
    assert data["totals"]["inspections"] == 3
    assert data["totals"]["detections"] == 4
    assert data["totals"]["high_severity"] == 1


def test_defects_by_class_matches_a_hand_count(tmp_path):
    db_path = tmp_path / "seeded.db"
    seed(db_path)

    counts = {row["class_code"]: row["count"] for row in analytics.overview(db_path)["defects_by_class"]}

    assert counts == {"D00": 1, "D10": 1, "D20": 1, "D40": 1}


def test_defects_by_severity_counts_detections_inside_each_level(tmp_path):
    db_path = tmp_path / "seeded.db"
    seed(db_path)

    rows = {row["severity_level"]: row for row in analytics.defects_by_severity(db_path)}

    # The High inspection carried two boxes, Medium one, Low one.
    assert rows["High"]["defects"] == 2
    assert rows["High"]["inspections"] == 1
    assert rows["Medium"]["defects"] == 1
    assert rows["Low"]["defects"] == 1
    assert sum(row["defects"] for row in rows.values()) == 4


def test_activity_by_month_is_oldest_first_and_omits_a_month_with_no_records(tmp_path):
    db_path = tmp_path / "seeded.db"
    seed(db_path)

    months = analytics.activity_by_month(db_path=db_path)

    assert [row["month"] for row in months] == ["2026-11", "2026-12"]
    december = months[-1]
    assert december["inspections"] == 2
    assert december["defects"] == 3
    assert december["high_severity"] == 1
    assert december["mean_severity"] == 56.0


def test_the_comparison_subtracts_one_real_month_from_another(tmp_path):
    db_path = tmp_path / "seeded.db"
    seed(db_path)

    comparison = analytics.comparison(db_path)

    assert comparison["current"]["month"] == "2026-12"
    assert comparison["previous"]["month"] == "2026-11"
    assert comparison["delta_inspections"] == 1
    assert comparison["delta_defects"] == 2
    assert comparison["delta_mean_severity"] == 46.0


def test_an_unscored_priority_is_not_counted_as_a_priority_of_zero(tmp_path):
    db_path = tmp_path / "seeded.db"
    seed(db_path)

    priority = analytics.priority_statistics(db_path)

    assert priority["inspections"] == 3
    assert priority["scored"] == 2
    assert priority["unscored"] == 1
    assert priority["mean_score"] == 75.0
    assert priority["max_score"] == 100.0
    assert sum(row["inspections"] for row in priority["buckets"]) == 2
    assert {row["band"]: row["inspections"] for row in priority["buckets"]} == {
        "0-25": 0,
        "25-50": 0,
        "50-75": 1,
        "75-100": 1,
    }


def test_priority_by_road_type_lists_every_known_type(tmp_path):
    db_path = tmp_path / "seeded.db"
    seed(db_path)

    rows = {row["road_type"]: row for row in analytics.priority_statistics(db_path)["by_road_type"]}

    assert set(rows) >= {"local", "arterial", "highway"}
    assert rows["highway"]["max_score"] == 100.0
    assert rows["arterial"]["mean_score"] == 50.0
    # The local record was seeded without a priority score, so it is counted as unscored
    # rather than averaged in as a zero.
    assert rows["local"]["scored"] == 0


def test_condition_scores_each_road_and_keeps_the_provisional_flag(tmp_path):
    db_path = tmp_path / "seeded.db"
    seed(db_path)

    condition = analytics.condition_summary(db_path)

    assert condition["roads_scored"] == 2
    # Two inspections on one day for Ring Road, one for Suez Road: neither is a road score.
    assert condition["provisional"] == 2
    assert sum(condition["bands"].values()) == condition["roads_scored"]
    assert {row["label"] for row in condition["worst"]} == {"provisional road score"}
    assert [row["location"] for row in condition["worst"]][0] == "Ring Road"


def test_condition_by_month_is_a_frame_score_series_not_a_road_score(tmp_path):
    db_path = tmp_path / "seeded.db"
    seed(db_path)

    series = analytics.condition_summary(db_path)["by_month"]

    assert [row["month"] for row in series] == ["2026-11", "2026-12"]
    assert series[0]["inspections"] == 1
    assert series[1]["inspections"] == 2
    assert 0.0 <= series[1]["mean_frame_score"] <= 100.0


def test_geography_counts_positioned_and_missing_separately(tmp_path):
    db_path = tmp_path / "seeded.db"
    seed(db_path)

    geography = analytics.geography_summary(db_path)

    assert geography["total"] == 3
    assert geography["positioned"] == 1
    assert geography["missing"] == 2
    districts = {row["district"]: row for row in geography["districts"]}
    assert districts["Maadi"]["inspections"] == 2
    assert districts["not given"]["inspections"] == 1


def test_activity_by_inspector_does_not_attribute_a_record_to_nobody(tmp_path):
    db_path = tmp_path / "seeded.db"
    seed(db_path)

    rows = {row["inspector"]: row for row in analytics.activity_by_inspector(db_path)}

    assert rows["inspector"]["inspections"] == 2
    assert rows["not recorded"]["inspections"] == 1


def test_activity_by_source_separates_images_from_video(tmp_path):
    db_path = tmp_path / "seeded.db"
    seed(db_path)

    rows = {row["source_type"]: row for row in analytics.activity_by_source(db_path)}

    assert rows["image"]["inspections"] == 2
    assert rows["video"]["inspections"] == 1


def test_hotspots_come_from_the_location_summary(tmp_path):
    db_path = tmp_path / "seeded.db"
    seed(db_path)

    hotspots = analytics.overview(db_path)["risk"]["hotspots"]

    assert hotspots[0]["location"] == "Ring Road"
    assert hotspots[0]["inspections"] == 2
    assert hotspots[0]["high_count"] == 1


def test_a_malformed_timestamp_does_not_invent_a_month():
    assert analytics._month_of("2026-12-10T09:00:00+00:00") == "2026-12"
    assert analytics._month_of("not a date") == ""
    assert analytics._month_of("2026-13-01T00:00:00") == ""
    assert analytics._month_of(None) == ""


def test_provenance_names_the_owning_module_for_each_family_of_numbers():
    lines = analytics.provenance()

    joined = " ".join(lines)
    assert "database.summary" in joined
    assert "rci.score_road" in joined
    assert "database.district_counts" in joined
    assert len(lines) >= 5
