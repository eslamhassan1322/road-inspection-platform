"""Tests for the Road Condition Index.

The index is a number a maintenance decision could rest on, so the tests pin the two
things that make it trustworthy: the weights are the documented weights, and the
score moves in the right direction as a road gets worse.
"""

from app import rci


def test_component_weights_sum_to_one():
    assert abs(sum(rci.COMPONENT_WEIGHTS.values()) - 1.0) < 1e-9


def test_bands_match_the_agreed_ranges():
    assert rci.band_for(95) == "Excellent"
    assert rci.band_for(90) == "Excellent"
    assert rci.band_for(89.9) == "Good"
    assert rci.band_for(75) == "Good"
    assert rci.band_for(74.9) == "Fair"
    assert rci.band_for(50) == "Fair"
    assert rci.band_for(49.9) == "Poor"
    assert rci.band_for(25) == "Poor"
    assert rci.band_for(24.9) == "Critical"
    assert rci.band_for(0) == "Critical"


def test_a_clean_road_scores_better_than_a_damaged_one():
    clean = rci.score_road([{"class_counts": {}, "area_share": 0.0, "severity_score": 2.0}])
    damaged = rci.score_road([{"class_counts": {"D40": 6, "D20": 4}, "area_share": 0.30, "severity_score": 88.0}])
    assert clean["score"] > damaged["score"]
    assert clean["band"] in {"Excellent", "Good"}
    assert damaged["band"] in {"Poor", "Critical"}


def test_potholes_weigh_more_than_longitudinal_cracks():
    assert rci.weighted_load({"D40": 1}) > rci.weighted_load({"D00": 1})


def test_a_road_with_no_inspections_has_no_score():
    assert rci.score_road([]) is None


def test_the_score_stays_inside_zero_and_one_hundred():
    extreme = rci.score_road([{"class_counts": {"D40": 500}, "area_share": 1.0, "severity_score": 100.0}])
    assert 0.0 <= extreme["score"] <= 100.0
    assert extreme["band"] == "Critical"
