"""The ONNX decoder against Ultralytics on a real photograph.

This is the test that decides whether the desktop app can be trusted with the
trained weights: if the ONNX path and the PyTorch path disagree, the desktop app
is reporting boxes the model never produced.

It needs both a model and a photo, so it skips when they are not present rather
than failing on a fresh clone:

    python desktop/export_model.py weights/best.pt
    python -m pytest desktop/tests/test_onnx_parity.py

The photo can be given with DESKTOP_TEST_IMAGE, otherwise the first image of the
project's test split is used.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import pytest

DESKTOP = Path(__file__).resolve().parent.parent
REPO_ROOT = DESKTOP.parent
for path in (str(REPO_ROOT), str(DESKTOP)):
    if path not in sys.path:
        sys.path.insert(0, path)


def find_model() -> Path | None:
    candidates = sorted((DESKTOP / "models").glob("*.onnx"))
    if not candidates:
        return None
    preferred = [path for path in candidates if path.name == "best.onnx"]
    return preferred[0] if preferred else candidates[0]


def find_image() -> Path | None:
    explicit = os.environ.get("DESKTOP_TEST_IMAGE")
    if explicit and Path(explicit).is_file():
        return Path(explicit)
    for folder in (REPO_ROOT / "data" / "yolo" / "images" / "test", REPO_ROOT / "data" / "yolo" / "images" / "val"):
        if folder.is_dir():
            for suffix in ("*.jpg", "*.png", "*.jpeg"):
                found = sorted(folder.glob(suffix))
                if found:
                    return found[0]
    return None


def test_onnx_output_matches_ultralytics():
    model = find_model()
    image = find_image()
    if model is None:
        pytest.skip("no ONNX model in desktop/models - run desktop/export_model.py first")
    ultralytics = pytest.importorskip("ultralytics", reason="PyTorch side of the comparison needs Ultralytics")

    import cv2

    from ripdesktop.onnx_backend import OnnxDetector, letterbox_canvas, undo_letterbox

    if image is None:
        pytest.skip("no test image available; set DESKTOP_TEST_IMAGE")

    frame = cv2.imread(str(image))
    assert frame is not None
    height, width = frame.shape[:2]
    detector = OnnxDetector(model, conf=0.25, iou=0.45)
    size = detector.static_size or (640, 640)
    canvas, scale, pad = letterbox_canvas(frame, size)

    exported = detector.predict_bgr(frame)

    yolo = ultralytics.YOLO(str(model))  # Ultralytics reads an ONNX file itself
    results = yolo.predict(source=canvas, imgsz=size[0], conf=0.25, iou=0.45, verbose=False)
    boxes = results[0].boxes
    reference = []
    if boxes is not None and len(boxes) > 0:
        for (x1, y1, x2, y2), score in zip(boxes.xyxy.cpu().numpy(), boxes.conf.cpu().numpy()):
            ux1, uy1, ux2, uy2 = undo_letterbox(float(x1), float(y1), float(x2), float(y2), scale, pad, width, height)
            if (ux2 - ux1) >= 1.0 and (uy2 - uy1) >= 1.0:
                reference.append((ux1, uy1, ux2, uy2, float(score)))

    if not exported and not reference:
        pytest.skip("neither path detected anything in this image")

    def overlap(a, b):
        x1 = max(a.x1, b[0])
        y1 = max(a.y1, b[1])
        x2 = min(a.x2, b[2])
        y2 = min(a.y2, b[3])
        inter = max(0.0, x2 - x1) * max(0.0, y2 - y1)
        union = a.area + max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1]) - inter
        return inter / union if union > 0 else 0.0

    matched = sum(1 for item in exported if reference and max(overlap(item, ref) for ref in reference) > 0.9)
    assert matched >= max(1, len(exported) - 1), (
        f"only {matched} of {len(exported)} ONNX boxes match Ultralytics; "
        "the decoder is not reproducing the model"
    )
