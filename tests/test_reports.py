"""Unit tests for the report builders."""

from __future__ import annotations

import csv
import io
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.reports import build_csv, build_json, build_pdf  # noqa: E402


def sample_inspection(with_detection=True):
    return {
        "id": 1,
        "report_reference": "RIP-20261211-00001",
        "created_at": "2026-12-11T12:00:00+00:00",
        "source_type": "image",
        "source_name": "road.jpg",
        "frame_index": None,
        "location": "Ring Road",
        "image_width": 640,
        "image_height": 480,
        "model_weights": "best.pt",
        "conf_threshold": 0.25,
        "iou_threshold": 0.45,
        "imgsz": 640,
        "severity_level": "High",
        "severity_score": 71.5,
        "severity_reasons": ["pothole", "3% of frame"],
        "recommendation": "inspect soon",
        "detections": (
            [{"class_code": "D40", "confidence": 0.8, "x1": 1, "y1": 2, "x2": 30, "y2": 40, "area_ratio": 0.01}]
            if with_detection
            else []
        ),
    }


def test_csv_has_a_header_and_one_row_per_detection():
    rows = list(csv.reader(io.StringIO(build_csv([sample_inspection()]).decode())))
    assert rows[0][0] == "inspection_id"
    assert len(rows) == 2
    assert rows[1][7] == "D40"


def test_csv_keeps_inspections_with_no_detections():
    rows = list(csv.reader(io.StringIO(build_csv([sample_inspection(with_detection=False)]).decode())))
    assert len(rows) == 2
    assert rows[1][7] == ""


def test_json_round_trips():
    payload = json.loads(build_json([sample_inspection()]))
    assert payload["inspection_count"] == 1
    assert payload["inspections"][0]["report_reference"] == "RIP-20261211-00001"


def test_pdf_is_a_real_pdf():
    data = build_pdf(sample_inspection())
    assert data.startswith(b"%PDF")
    assert len(data) > 1000


def test_pdf_without_an_image_still_builds():
    data = build_pdf(sample_inspection(), annotated_image_bytes=None)
    assert data.startswith(b"%PDF")


def test_the_json_export_carries_no_photo_bytes():
    """A JSON export is numbers and words. A JPEG repr in it is a disclosure and a huge file."""
    inspection = sample_inspection()
    inspection["original_jpeg"] = b"\xff\xd8\xff\xe0 binary"
    inspection["annotated_jpeg"] = b"\xff\xd8\xff\xe0 binary too"
    payload = json.loads(build_json([inspection]).decode("utf-8"))
    assert payload["images_included"] is False
    assert "no photos" in payload["images_note"]
    record = payload["inspections"][0]
    assert "original_jpeg" not in record and "annotated_jpeg" not in record
    assert record["has_original_image"] is True and record["has_annotated_image"] is True
    # Nothing that looks like image bytes survives anywhere in the file.
    assert "\\xff\\xd8" not in payload.__str__()
