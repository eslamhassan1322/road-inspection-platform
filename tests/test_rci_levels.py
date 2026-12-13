"""Tests for the three score levels and the coverage rule in ``app.rci``.

The point of these tests is narrow and deliberate: adding the levels must not move a
single index number. The pinned values in the first test were produced by the index
before the levels existed, and they are asserted exactly so that a future change to the
arithmetic fails here rather than quietly redefining a number someone may have quoted.
"""

from __future__ import annotations

import pytest

from app import rci


def inspection(severity: float = 5.0, *, day: str = "2026-12-13", survey_id=None, **extra) -> dict:
    item = {
        "class_counts": {},
        "area_share": 0.0,
        "severity_score": severity,
        "created_at": f"{day}T09:00:00+00:00",
        "survey_id": survey_id,
    }
    item.update(extra)
    return item


# -- the arithmetic is unchanged --------------------------------------------


def test_pinned_scores_do_not_move():
    """These numbers were the index's output before the levels were added."""
    clean = rci.score_road([inspection(2.0)])
    assert clean["score"] == 99.4
    assert clean["band"] == "Excellent"

    damaged = rci.score_road([inspection(88.0, class_counts={"D40": 6, "D20": 4}, area_share=0.30)])
    assert damaged["score"] == 31.2
    assert damaged["band"] == "Poor"


def test_frame_score_equals_the_road_score_from_one_inspection():
    """Same arithmetic, different label. The level does not change the number."""
    item = inspection(60.0, class_counts={"D40": 2}, area_share=0.05)
    frame = rci.frame_score(item)
    road = rci.score_road([item])
    assert frame["score"] == road["score"]
    assert frame["band"] == road["band"]
    assert frame["components"] == road["components"]


def test_survey_score_equals_the_road_score_over_its_members():
    members = [inspection(20.0), inspection(30.0, day="2026-12-12")]
    survey = rci.survey_score(members)
    road = rci.score_road(members)
    assert survey["score"] == road["score"]


def test_empty_input_returns_none():
    assert rci.score_road([]) is None
    assert rci.survey_score([]) is None


# -- the coverage rule ------------------------------------------------------


def test_coverage_counts_inspections_days_span_and_surveys():
    items = [
        inspection(10.0, day="2026-12-01", survey_id=1),
        inspection(10.0, day="2026-12-03", survey_id=1),
        inspection(10.0, day="2026-12-08", survey_id=2),
    ]
    covered = rci.coverage(items)
    assert covered["inspections"] == 3
    assert covered["distinct_days"] == 3
    assert covered["span_days"] == 7
    assert covered["surveys"] == 2
    assert covered["level"] == "usable"
    assert covered["provisional"] is False
    assert covered["needs"] == ""
    assert covered["teaching"] == ""


def test_one_photo_is_provisional_and_says_what_is_missing():
    covered = rci.coverage([inspection()])
    assert covered["provisional"] is True
    assert covered["headline"] == "1 photo on 1 day"
    assert "at least 3 inspections (found 1)" in covered["needs"]
    assert "at least 2 different days (found 1)" in covered["needs"]
    assert covered["teaching"] == rci.ONE_PHOTO_IS_NOT_A_ROAD


def test_road_score_from_one_visit_is_labelled_provisional():
    result = rci.score_road([inspection(70.0)])
    assert result["provisional"] is True
    assert result["label"] == "provisional road score"
    assert result["level"] == "road"


def test_three_inspections_on_two_days_is_a_road_score():
    items = [inspection(10.0, day="2026-12-01"), inspection(10.0, day="2026-12-01"), inspection(10.0, day="2026-12-02")]
    result = rci.score_road(items)
    assert result["provisional"] is False
    assert result["label"] == "road score"
    assert result["coverage"]["distinct_days"] == 2


def test_three_inspections_on_one_day_stay_provisional():
    """The day rule is not decoration: one afternoon is one visit."""
    items = [inspection(10.0, day="2026-12-01") for _ in range(4)]
    result = rci.score_road(items)
    assert result["coverage"]["inspections"] == 4
    assert result["coverage"]["distinct_days"] == 1
    assert result["provisional"] is True
    assert "at least 2 different days" in result["coverage"]["needs"]


def test_two_inspections_on_two_days_stay_provisional():
    items = [inspection(10.0, day="2026-12-01"), inspection(10.0, day="2026-12-02")]
    result = rci.score_road(items)
    assert result["provisional"] is True
    assert "at least 3 inspections (found 2)" in result["coverage"]["needs"]


def test_missing_timestamps_do_not_count_as_days():
    items = [inspection(10.0, day=""), inspection(10.0, day=""), inspection(10.0, day="")]
    covered = rci.coverage(items)
    assert covered["distinct_days"] == 0
    assert covered["provisional"] is True


# -- the labels -------------------------------------------------------------


def test_each_level_has_its_own_label_naming_the_unit():
    assert rci.LEVEL_LABEL["frame"].startswith("frame score")
    assert "one photo" in rci.LEVEL_LABEL["frame"]
    assert rci.LEVEL_LABEL["survey"].startswith("survey score")
    assert "one pass" in rci.LEVEL_LABEL["survey"]
    assert rci.LEVEL_LABEL["road"].startswith("road score")
    assert len({rci.LEVEL_LABEL[name] for name in rci.LEVELS}) == 3


def test_frame_and_survey_scores_are_always_provisional():
    assert rci.frame_score(inspection())["provisional"] is True
    many = [inspection(10.0, day="2026-12-01"), inspection(10.0, day="2026-12-02"), inspection(10.0, day="2026-12-03")]
    assert rci.survey_score(many)["provisional"] is True
    assert rci.survey_score(many)["level"] == "survey"


def test_the_limit_is_taught_not_apologised_for():
    text = rci.ONE_PHOTO_IS_NOT_A_ROAD
    assert "One photo cannot score a road" in text
    for apology in ("sorry", "apolog", "unfortunately", "poor data"):
        assert apology not in text.lower()


def test_explain_states_the_coverage_rule():
    joined = " ".join(rci.explain())
    assert "provisional" in joined.lower()
    assert str(rci.MIN_INSPECTIONS_FOR_ROAD) in joined
    assert str(rci.MIN_DISTINCT_DAYS) in joined
