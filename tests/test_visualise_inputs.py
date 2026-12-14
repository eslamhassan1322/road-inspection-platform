"""The drawing helpers must accept what the record holds, not only what the detector returns.

A stored record keeps its detections as dicts (Detection.as_dict); the detector hands over
Detection objects. The result view redraws from the stored dicts when the confidence slider
moves, and that path crashed on the live app before these tests existed.
"""

from __future__ import annotations

from PIL import Image

from app import visualise
from app.inference import Detection

DICT_ONE = {
    "class_code": "D40",
    "class_name": "Pothole",
    "confidence": 0.34,
    "x1": 297.8,
    "y1": 461.7,
    "x2": 532.8,
    "y2": 587.9,
}
OBJECT_ONE = Detection(class_code="D40", class_name="Pothole", confidence=0.34,
                       x1=297.8, y1=461.7, x2=532.8, y2=587.9)


def test_drawing_accepts_a_stored_detection_dict():
    image = Image.new("RGB", (640, 480), "white")
    drawn = visualise.draw_detections(image, [DICT_ONE])
    assert drawn.size == (640, 480)
    assert drawn.tobytes() != image.tobytes()


def test_drawing_accepts_a_detector_object():
    image = Image.new("RGB", (640, 480), "white")
    drawn = visualise.draw_detections(image, [OBJECT_ONE])
    assert drawn.tobytes() != image.tobytes()


def test_the_description_reads_both_shapes_the_same_way():
    from_dict = visualise.describe_image([DICT_ONE], 1920, 1440)
    from_object = visualise.describe_image([OBJECT_ONE], 1920, 1440)
    assert from_dict == from_object
    assert "1 Pothole (D40)" in from_dict
