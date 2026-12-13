"""Tests for app/pipeline.py, the single image-to-record path.

The point of these tests is not that detection works - ``tests/test_inference.py``
covers the model. It is that the web application and the REST API share one
implementation, so a change to how a record is built cannot reach one and miss
the other.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from PIL import Image

from app import database, pipeline, severity
from app.inference import Detection


class StubDetector:
    """Stands in for the model: fixed detections, no weights, no GPU."""

    def __init__(self, detections=None, weights_path=None, imgsz=640):
        self._detections = detections or []
        self.weights_path = weights_path
        self.imgsz = imgsz

    def predict(self, image, frame_index=None, conf=None, iou=None):
        return [
            Detection(
                class_code=item.class_code,
                class_name=item.class_name,
                confidence=item.confidence,
                x1=item.x1,
                y1=item.y1,
                x2=item.x2,
                y2=item.y2,
                frame_index=frame_index,
            )
            for item in self._detections
        ]


def _image(width=200, height=150) -> Image.Image:
    return Image.new("RGB", (width, height), (90, 90, 90))


def test_run_inspection_stores_a_record_and_returns_the_assessment(tmp_path):
    db_path = tmp_path / "pipeline.db"
    database.init_db(db_path)
    detector = StubDetector(
        [Detection("D40", "Pothole", 0.81, 10, 20, 110, 90)],
    )

    result = pipeline.run_inspection(
        _image(),
        source_name="stub.jpg",
        location="Test road",
        keep_image=False,
        detector=detector,
        conf=0.25,
        iou=0.45,
        created_by="unit-test",
        db_path=db_path,
    )

    assert result["inspection_id"] > 0
    assert result["report_reference"].startswith("RIP-")
    assert len(result["detections"]) == 1
    assert isinstance(result["assessment"], severity.SeverityAssessment)
    assert result["assessment"].level in {"Low", "Medium", "High"}
    assert result["priority"]["road_type"] == severity.DEFAULT_ROAD_TYPE

    stored = database.get_inspection(result["inspection_id"], db_path=db_path)
    assert stored["severity_level"] == result["assessment"].level
    assert stored["created_by"] == "unit-test"
    assert stored["detections"][0]["class_code"] == "D40"
    assert stored["original_jpeg"] is None


def test_keep_image_stores_both_jpegs(tmp_path):
    db_path = tmp_path / "pipeline-keep.db"
    database.init_db(db_path)
    result = pipeline.run_inspection(
        _image(),
        source_name="kept.jpg",
        location="",
        keep_image=True,
        detector=StubDetector(),
        conf=0.25,
        iou=0.45,
        db_path=db_path,
    )
    stored = database.get_inspection(result["inspection_id"], db_path=db_path)
    assert stored["original_jpeg"][:2] == b"\xff\xd8"
    assert stored["annotated_jpeg"][:2] == b"\xff\xd8"


def test_no_detections_is_a_real_low_severity_result(tmp_path):
    db_path = tmp_path / "pipeline-empty.db"
    database.init_db(db_path)
    result = pipeline.run_inspection(
        _image(),
        source_name="clean.jpg",
        location="",
        keep_image=False,
        detector=StubDetector(),
        conf=0.25,
        iou=0.45,
        db_path=db_path,
    )
    assert result["detections"] == []
    assert result["assessment"].level == "Low"
    assert any("no damage" in reason.lower() for reason in result["assessment"].reasons)


def test_coordinates_are_stored_only_with_their_source(tmp_path):
    db_path = tmp_path / "pipeline-gps.db"
    database.init_db(db_path)
    result = pipeline.run_inspection(
        _image(),
        source_name="gps.jpg",
        location="Somewhere",
        keep_image=False,
        detector=StubDetector(),
        conf=0.25,
        iou=0.45,
        latitude=30.0444,
        longitude=31.2357,
        gps_source="manual",
        db_path=db_path,
    )
    stored = database.get_inspection(result["inspection_id"], db_path=db_path)
    assert stored["latitude"] == pytest.approx(30.0444)
    assert stored["gps_source"] == "manual"


def test_image_to_jpeg_caps_the_long_side():
    payload = pipeline.image_to_jpeg(_image(4000, 3000), max_side=800)
    assert len(payload) > 0
    from io import BytesIO

    with Image.open(BytesIO(payload)) as reencoded:
        assert max(reencoded.size) == 800


def test_the_web_app_uses_this_module_rather_than_its_own_copy():
    """A source check: the page file imports the shared function, it does not define it.

    Importing ``app.streamlit_app`` would start a Streamlit session, so this reads
    the file instead. If somebody copies the function back into the page, this
    fails and the reason is in the failure message.
    """
    source = (Path(__file__).resolve().parent.parent / "app" / "streamlit_app.py").read_text()
    assert "from app.pipeline import run_inspection" in source
    assert "def run_inspection(" not in source, "run_inspection was redefined in the page; it belongs in app/pipeline.py"
