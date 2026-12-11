"""Regression test for the red/blue channel swap.

The defect: the detector used to hand Ultralytics ``np.asarray(image)``. Ultralytics
treats a numpy array as OpenCV-ordered BGR and a Pillow image as RGB, so the app
fed the model a photo with red and blue swapped. Boxes still appeared, so nothing
looked broken; the confidences and class scores were wrong.

This test would have caught it: it records exactly what the detector passes to the
model and fails if that is ever a numpy array again.
"""

from __future__ import annotations

from types import SimpleNamespace

import numpy as np
from PIL import Image

from app.inference import DamageDetector


class RecordingModel:
    """A stand-in for the Ultralytics model that records its input."""

    def __init__(self):
        self.source = None
        self.kwargs = {}

    def predict(self, source=None, **kwargs):
        self.source = source
        self.kwargs = kwargs
        return [SimpleNamespace(boxes=None)]


def _detector_with(recorder: RecordingModel) -> DamageDetector:
    detector = DamageDetector(weights_path=None, imgsz=320)
    detector._model = recorder
    detector._names = {0: "D00"}
    return detector


def test_predict_passes_a_pillow_image_not_a_numpy_array():
    recorder = RecordingModel()
    detector = _detector_with(recorder)
    image = Image.new("RGB", (32, 32), (200, 30, 30))

    detector.predict(image)

    assert isinstance(recorder.source, Image.Image), (
        "the detector must hand Ultralytics a Pillow image; a numpy array is read as BGR and swaps red and blue"
    )
    assert recorder.source.mode == "RGB"


def test_the_pixels_the_model_receives_are_the_pixels_in_the_photo():
    recorder = RecordingModel()
    detector = _detector_with(recorder)
    # A photo that is almost pure red: if the channels were swapped before the
    # model, the red channel would arrive nearly empty.
    array = np.zeros((8, 8, 3), dtype=np.uint8)
    array[:, :, 0] = 240
    array[:, :, 1] = 10
    array[:, :, 2] = 5
    detector.predict(Image.fromarray(array, mode="RGB"))

    passed = np.asarray(recorder.source)
    assert int(passed[0, 0, 0]) == 240  # still red in the red channel
    assert int(passed[0, 0, 2]) == 5


def test_a_grayscale_image_is_converted_before_it_is_passed_on():
    recorder = RecordingModel()
    detector = _detector_with(recorder)
    detector.predict(Image.new("L", (8, 8), 128))
    assert recorder.source.mode == "RGB"
