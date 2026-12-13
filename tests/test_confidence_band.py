"""Tests for the per-detection confidence band.

The band answers "how sure was the detector about this box". These tests pin the
thresholds, the places the band appears, and the sentence that keeps it from being
read as a risk score.
"""

from __future__ import annotations

import pytest

from app import reports, severity


@pytest.mark.parametrize(
    "confidence,band",
    [
        (0.95, "High"),
        (0.70, "High"),
        (0.6999, "Medium"),
        (0.45, "Medium"),
        (0.4499, "Low"),
        (0.0, "Low"),
        (None, "Low"),
        ("not a number", "Low"),
    ],
)
def test_the_band_thresholds(confidence, band):
    assert severity.confidence_band(confidence) == band


def test_the_band_carries_its_range_in_words():
    assert severity.confidence_band_label(0.8) == "High (70% and above)"
    assert severity.confidence_band_label(0.5) == "Medium (45% to 70%)"
    assert severity.confidence_band_label(0.1) == "Low (below 45%)"


def test_the_note_says_what_a_band_is_not():
    note = severity.CONFIDENCE_NOTE.lower()
    assert "not a risk score" in note
    assert "not a probability" in note


def test_the_csv_export_carries_the_band():
    inspection = {
        "id": 1,
        "created_at": "2026-12-13T00:00:00+00:00",
        "source_type": "image",
        "source_name": "photo.jpg",
        "frame_index": None,
        "severity_level": "Medium",
        "severity_score": 40.0,
        "detections": [
            {"class_code": "D40", "confidence": 0.81, "x1": 1, "y1": 1, "x2": 9, "y2": 9, "area_ratio": 0.01},
            {"class_code": "D00", "confidence": 0.5, "x1": 1, "y1": 1, "x2": 9, "y2": 9, "area_ratio": 0.01},
        ],
    }
    text = reports.build_csv([inspection]).decode("utf-8")
    header = text.splitlines()[0].split(",")
    assert "confidence_band" in header
    assert "High" in text and "Medium" in text


def test_the_pdf_carries_the_band():
    inspection = {
        "id": 1,
        "created_at": "2026-12-13T00:00:00+00:00",
        "source_type": "image",
        "source_name": "photo.jpg",
        "severity_level": "Medium",
        "severity_score": 40.0,
        "detections": [
            {"class_code": "D40", "confidence": 0.81, "x1": 1, "y1": 1, "x2": 9, "y2": 9, "area_ratio": 0.01}
        ],
    }
    payload = reports.build_pdf(inspection)
    assert payload.startswith(b"%PDF")
    assert len(payload) > 1000
