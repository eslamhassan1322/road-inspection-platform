"""Tests for the browser fix: what is refused, what is recorded, and what is said about it.

A browser fix is a device fix with a stated accuracy, not a surveyed coordinate. The rule that
keeps it honest is the refusal: no accuracy means no judgement, and an accuracy wider than the
segment's own tolerance means the fix is not good enough for that road.
"""

from __future__ import annotations

from app import geolocation


def _fix(accuracy=5.0, latitude=30.0444, longitude=31.2357, fixed_at="2026-12-13T03:00:00.000Z"):
    return {
        "status": "ok",
        "latitude": latitude,
        "longitude": longitude,
        "accuracy_m": accuracy,
        "fixed_at": fixed_at,
    }


def test_a_fix_with_no_accuracy_is_refused_outright():
    verdict = geolocation.accepts_fix(_fix(accuracy=None), tolerance_m=8.0)
    assert verdict["accepted"] is False
    assert "did not report an accuracy" in verdict["reason"]


def test_a_fix_wider_than_the_segment_tolerance_is_refused_with_the_numbers():
    verdict = geolocation.accepts_fix(_fix(accuracy=120.0), tolerance_m=8.0, segment_label="km 1-2")
    assert verdict["accepted"] is False and verdict["judged"] is True
    assert "+/-120 m" in verdict["reason"]
    assert "8 m tolerance" in verdict["reason"]
    assert "km 1-2" in verdict["reason"]


def test_the_boundary_is_the_tolerance_itself():
    # Equal to the tolerance is acceptable: the rule is "wider than", not "as wide as".
    assert geolocation.accepts_fix(_fix(accuracy=8.0), tolerance_m=8.0)["accepted"] is True
    assert geolocation.accepts_fix(_fix(accuracy=8.01), tolerance_m=8.0)["accepted"] is False


def test_a_fix_with_no_segment_is_accepted_and_marked_not_judged():
    verdict = geolocation.accepts_fix(_fix(accuracy=500.0), tolerance_m=None)
    assert verdict["accepted"] is True
    assert verdict["judged"] is False
    assert "not judged against any tolerance" in verdict["reason"]


def test_a_fix_is_not_judged_when_the_segment_has_no_stated_tolerance():
    verdict = geolocation.accepts_fix(_fix(accuracy=500.0), tolerance_m=None, segment_label="km 1-2")
    assert verdict["accepted"] is True and verdict["judged"] is False
    assert geolocation.judged_against(None, 3) is None


def test_a_browser_error_is_reported_as_a_refusal_with_its_reason():
    verdict = geolocation.accepts_fix({"status": "error", "message": "The browser did not provide a fix: permission denied."})
    assert verdict["accepted"] is False
    assert "permission denied" in verdict["reason"]
    assert geolocation.accepts_fix(None)["accepted"] is False


def test_an_accepted_fix_is_stored_exactly_as_the_browser_reported_it():
    fields = geolocation.store_fields(_fix(accuracy=12.34, latitude=30.0444123, longitude=31.2357123))
    assert fields["gps_source"] == "device"
    assert fields["gps_accuracy_m"] == 12.34
    assert fields["latitude"] == 30.0444123 and fields["longitude"] == 31.2357123
    assert fields["gps_fixed_at"] == "2026-12-13T03:00:00.000Z"


def test_what_the_fix_was_judged_against_is_recorded():
    assert geolocation.judged_against(8.0, 2) == "segment 2, tolerance 8 m"
    assert geolocation.judged_against(8.0) == "tolerance 8 m"
    assert geolocation.judged_against(None, 2) is None


def test_a_missing_component_says_why_instead_of_offering_a_dead_button(monkeypatch, tmp_path):
    monkeypatch.setattr(geolocation, "COMPONENT_PATH", tmp_path / "not-installed")
    assert geolocation.available() is False
    assert "not installed" in geolocation.unavailable_reason()
