"""The camera code path, driven by a fake camera.

There is no camera in the build environment, so the camera source is exercised
with a stand-in for ``cv2.VideoCapture`` that behaves like one: it opens, reports
a frame size, and hands back frames. That proves the open/configure/read path and
the app loop around it. It does **not** prove that a real webcam works, which is
stated in the report and in the desktop README.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pytest

DESKTOP = Path(__file__).resolve().parent.parent
REPO_ROOT = DESKTOP.parent
for path in (str(REPO_ROOT), str(DESKTOP)):
    if path not in sys.path:
        sys.path.insert(0, path)

import cv2  # noqa: E402

from ripdesktop.config import DesktopConfig  # noqa: E402
from ripdesktop.sources import CameraSource, SourceError  # noqa: E402


class FakeCapture:
    """Just enough of cv2.VideoCapture for the camera source."""

    def __init__(self, index, backend=None):
        self.index = index
        self.opened = index == 0  # camera 0 exists, camera 1 does not
        self.properties = {}

    def isOpened(self):  # noqa: N802 - matching OpenCV's API
        return self.opened

    def set(self, prop, value):  # noqa: N802
        self.properties[prop] = value
        return True

    def get(self, prop):  # noqa: N802
        return self.properties.get(prop, 0)

    def read(self):
        if not self.opened:
            return False, None
        return True, np.full((480, 640, 3), 120, dtype=np.uint8)

    def release(self):
        self.opened = False


@pytest.fixture()
def fake_camera(monkeypatch):
    monkeypatch.setattr(cv2, "VideoCapture", FakeCapture)
    return FakeCapture


def test_camera_source_opens_and_reads(fake_camera):
    source = CameraSource(0, width=640, height=480, fps=30)
    ok, frame = source.read()
    assert ok and frame.shape == (480, 640, 3)
    assert "webcam 0" in source.describe()
    source.close()


def test_a_missing_camera_gives_a_readable_error(fake_camera):
    with pytest.raises(SourceError) as error:
        CameraSource(1)
    message = str(error.value)
    assert "Camera 1 could not be opened" in message
    assert "--video" in message, "the message must tell the person what to try instead"


def test_the_app_loop_runs_on_the_camera_path(fake_camera):
    from ripdesktop.app import DesktopApp
    from ripdesktop.models import ModelChoice

    class StubDetector:
        backend = "stub"
        size_note = "stub"
        imgsz = 640
        names = {0: "D40"}

        def predict_bgr(self, frame, frame_index=None, conf=None, iou=None):
            from app.inference import Detection

            return [
                Detection(
                    class_code="D40",
                    class_name="Pothole",
                    confidence=0.8,
                    x1=100,
                    y1=100,
                    x2=300,
                    y2=260,
                    frame_index=frame_index,
                )
            ]

        def close(self):
            return None

    config = DesktopConfig(source="camera", save_enabled=False, display_width=0, fps_cap=0)
    app = DesktopApp(config, StubDetector(), ModelChoice(path=Path("stub.onnx"), kind="onnx", is_smoke=False), quiet=True)
    stats = app.run(max_frames=5, headless=True)
    assert stats["frames_shown"] == 5
    assert stats["frames_analysed"] == 5
    assert stats["fps"] > 0
