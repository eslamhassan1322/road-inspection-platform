"""Run a ``.pt`` checkpoint through Ultralytics, when it is installed.

This backend exists for one workflow: a fresh ``best.pt`` from a Kaggle run, used
before anyone has exported it to ONNX. It calls the project's own
``app.inference.DamageDetector``, so the desktop app and the web app see exactly
the same boxes for the same image.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from app.inference import DamageDetector


class TorchDetector:
    """A thin adapter from ``DamageDetector`` to the desktop detector interface."""

    backend = "ultralytics"

    def __init__(self, model_path: str | Path, imgsz: int = 640, conf: float = 0.25, iou: float = 0.45) -> None:
        self.model_path = Path(model_path)
        self.imgsz = int(imgsz)
        self.conf = float(conf)
        self.iou = float(iou)
        self._detector = DamageDetector(weights_path=self.model_path, imgsz=imgsz, conf=conf, iou=iou)
        self._detector.load()
        status = self._detector.status()
        self.names = {int(key): str(value) for key, value in status["class_names"].items()}
        self.names_source = "checkpoint"
        self.static_size = None
        self.size_note = f"inference size {self.imgsz}"

    @property
    def num_classes(self) -> int:
        return len(self.names)

    def class_code(self, class_id: int) -> str:
        return self.names.get(int(class_id), f"class{int(class_id)}")

    def predict_bgr(self, frame_bgr: np.ndarray, frame_index: int | None = None, conf: float | None = None, iou: float | None = None):
        from PIL import Image

        image = Image.fromarray(frame_bgr[:, :, ::-1])
        return self._detector.predict(image, frame_index=frame_index, conf=conf, iou=iou)

    def close(self) -> None:
        self._detector = None
