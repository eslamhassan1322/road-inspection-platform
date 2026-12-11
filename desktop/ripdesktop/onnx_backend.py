"""Run a YOLO detector exported to ONNX, on the CPU, with no PyTorch.

Why ONNX instead of PyTorch for the desktop app: the app has to start in a couple
of seconds on a student laptop and run on a machine that has never seen a Python
package manager. ``onnxruntime`` is about 12 MB and needs no CUDA, no torch and no
compiled extensions, so the whole runtime fits in a folder next to the app.

What this file has to get exactly right, because a wrong box is worse than no box:

1. **Letterbox.** The network was exported at one square size. A webcam frame is
   not square, so it is scaled to fit and padded, and every box has to be mapped
   back through that same scale and padding. Getting this wrong shifts every box.
2. **Decoding.** YOLOv8-style exports give ``(4 + classes, anchors)`` with no
   objectness score; YOLOv5-style exports give ``(anchors, 5 + classes)`` with
   one. Both are handled by reading the tensor's shape, never by guessing from the
   file name.
3. **NMS.** Exporting without baked-in NMS keeps the confidence threshold a live
   control instead of a constant frozen into the file.

The decoder is checked against Ultralytics' own predictions on real photographs
(``desktop/tests/test_onnx_parity.py``); it is not assumed to be correct.
"""

from __future__ import annotations

import ast
import json
import os
from pathlib import Path

import numpy as np

from app.inference import Detection, class_description

# Ultralytics pads with 114 grey, which is the value the network saw during
# training. Any other value changes the input distribution.
PAD_VALUE = 114

# Fallback class order when an ONNX file carries no class names. It is the RDD2022
# order used everywhere else in this project, and the interface says when the
# names had to be assumed.
RDD_FALLBACK_NAMES = {0: "D00", 1: "D10", 2: "D20", 3: "D40"}


def _read_class_names(session) -> tuple[dict[int, str], str]:
    """Read the class names Ultralytics stores in the ONNX metadata.

    Returns the names and where they came from, so the screen can say whether the
    labels are the model's own or an assumption.
    """
    try:
        meta = session.get_modelmeta().custom_metadata_map or {}
    except Exception:  # noqa: BLE001 - metadata is optional, never fatal
        meta = {}
    raw = meta.get("names")
    if raw:
        for parser in (ast.literal_eval, json.loads):
            try:
                parsed = parser(raw)
                if isinstance(parsed, dict) and parsed:
                    return {int(key): str(value) for key, value in parsed.items()}, "model metadata"
            except Exception:  # noqa: BLE001
                continue
    return {}, ""


def letterbox_canvas(frame_bgr: np.ndarray, size: tuple[int, int]) -> tuple[np.ndarray, float, tuple[int, int]]:
    """Scale and pad a frame into the network's square input.

    Returns the padded BGR image, the scale applied, and the (x, y) padding, so the
    caller can undo all three on the way out.
    """
    import cv2

    target_h, target_w = size
    height, width = frame_bgr.shape[:2]
    scale = min(target_w / float(width), target_h / float(height))
    new_w = max(1, int(round(width * scale)))
    new_h = max(1, int(round(height * scale)))
    resized = cv2.resize(frame_bgr, (new_w, new_h), interpolation=cv2.INTER_LINEAR)

    canvas = np.full((target_h, target_w, 3), PAD_VALUE, dtype=np.uint8)
    pad_x = (target_w - new_w) // 2
    pad_y = (target_h - new_h) // 2
    canvas[pad_y : pad_y + new_h, pad_x : pad_x + new_w] = resized
    return canvas, scale, (pad_x, pad_y)


def letterbox(frame_bgr: np.ndarray, size: tuple[int, int]) -> tuple[np.ndarray, float, tuple[int, int]]:
    """The same letterbox, returned as the NCHW float32 blob the network takes."""
    canvas, scale, pad = letterbox_canvas(frame_bgr, size)
    blob = canvas[:, :, ::-1].transpose(2, 0, 1)[np.newaxis].astype(np.float32) / 255.0
    return np.ascontiguousarray(blob), scale, pad


def undo_letterbox(x1: float, y1: float, x2: float, y2: float, scale: float, pad: tuple[int, int], width: int, height: int) -> tuple[float, float, float, float]:
    """Map a box from the padded square back to the original frame, clipped to it."""
    pad_x, pad_y = pad
    x1 = float(np.clip((x1 - pad_x) / scale, 0, width - 1))
    x2 = float(np.clip((x2 - pad_x) / scale, 0, width - 1))
    y1 = float(np.clip((y1 - pad_y) / scale, 0, height - 1))
    y2 = float(np.clip((y2 - pad_y) / scale, 0, height - 1))
    return x1, y1, x2, y2


def nms(boxes: np.ndarray, scores: np.ndarray, iou_threshold: float) -> list[int]:
    """Plain greedy non-maximum suppression on xyxy boxes."""
    if boxes.size == 0:
        return []
    x1, y1, x2, y2 = boxes[:, 0], boxes[:, 1], boxes[:, 2], boxes[:, 3]
    areas = np.maximum(0.0, x2 - x1) * np.maximum(0.0, y2 - y1)
    order = scores.argsort()[::-1]
    keep: list[int] = []
    while order.size > 0:
        i = int(order[0])
        keep.append(i)
        if order.size == 1:
            break
        rest = order[1:]
        xx1 = np.maximum(x1[i], x1[rest])
        yy1 = np.maximum(y1[i], y1[rest])
        xx2 = np.minimum(x2[i], x2[rest])
        yy2 = np.minimum(y2[i], y2[rest])
        inter = np.maximum(0.0, xx2 - xx1) * np.maximum(0.0, yy2 - yy1)
        union = areas[i] + areas[rest] - inter
        iou = np.where(union > 0, inter / np.maximum(union, 1e-9), 0.0)
        order = rest[iou <= iou_threshold]
    return keep


class OnnxDetector:
    """A YOLO ONNX file as a detector that returns ``app.inference.Detection``."""

    backend = "onnxruntime"

    def __init__(self, model_path: str | Path, imgsz: int = 640, conf: float = 0.25, iou: float = 0.45) -> None:
        import onnxruntime as ort

        self.model_path = Path(model_path)
        if not self.model_path.is_file():
            raise FileNotFoundError(f"Model file not found: {self.model_path}")

        options = ort.SessionOptions()
        # More threads than cores makes inference slower, not faster (measured:
        # 207 ms with 2 threads against 729 ms with 8 on a single-core machine),
        # so the thread count follows the machine.
        options.intra_op_num_threads = max(1, min(4, os.cpu_count() or 1))
        options.log_severity_level = 3
        self.session = ort.InferenceSession(
            str(self.model_path), sess_options=options, providers=["CPUExecutionProvider"]
        )
        model_input = self.session.get_inputs()[0]
        self.input_name = model_input.name
        self.output_names = [output.name for output in self.session.get_outputs()]

        shape = list(model_input.shape)
        self.static_size: tuple[int, int] | None = None
        if len(shape) == 4 and all(isinstance(dim, int) and dim > 0 for dim in shape[2:4]):
            self.static_size = (int(shape[2]), int(shape[3]))

        # A static export only accepts its own size; silently resizing the input
        # would produce a shape error deep inside the runtime.
        self.imgsz = int(self.static_size[0]) if self.static_size else int(imgsz)
        self.size_note = (
            f"exported at {self.static_size[0]}x{self.static_size[1]}"
            if self.static_size
            else "dynamic input size"
        )

        self.conf = float(conf)
        self.iou = float(iou)
        self.names, self.names_source = _read_class_names(self.session)
        if not self.names:
            # Without metadata there is no way to know the class order. Four
            # classes is the RDD2022 case, which is what this project trains.
            output_shape = list(self.session.get_outputs()[0].shape)
            channels = None
            for dim in output_shape:
                if isinstance(dim, int) and dim > 4:
                    channels = dim
            if channels is not None and channels in (4 + 4, 5 + 4):
                self.names = dict(RDD_FALLBACK_NAMES)
                self.names_source = "assumed RDD2022 order (no names in the file)"
            else:
                self.names_source = "unnamed classes"

    # -- helpers ---------------------------------------------------------
    @property
    def num_classes(self) -> int:
        return len(self.names) if self.names else 0

    def class_code(self, class_id: int) -> str:
        return self.names.get(int(class_id), f"class{int(class_id)}")

    # -- inference -------------------------------------------------------
    def predict_bgr(self, frame_bgr: np.ndarray, frame_index: int | None = None, conf: float | None = None, iou: float | None = None) -> list[Detection]:
        """Detect in one BGR frame, in the frame's own pixel coordinates."""
        conf_threshold = self.conf if conf is None else float(conf)
        iou_threshold = self.iou if iou is None else float(iou)
        height, width = frame_bgr.shape[:2]

        size = self.static_size or (self.imgsz, self.imgsz)
        blob, scale, (pad_x, pad_y) = letterbox(frame_bgr, size)
        raw = self.session.run(self.output_names, {self.input_name: blob})[0]
        predictions = np.asarray(raw)
        if predictions.ndim == 3:
            predictions = predictions[0]

        # (channels, anchors) for the v8 family, (anchors, channels) for v5.
        transposed = predictions.shape[0] < predictions.shape[1]
        if transposed:
            predictions = predictions.T

        columns = predictions.shape[1]
        num_classes = self.num_classes
        if num_classes and columns == num_classes + 5:
            has_objectness = True
        elif num_classes and columns == num_classes + 4:
            has_objectness = False
        else:
            # No metadata: assume the v8 layout, which is what this project exports.
            has_objectness = False
            num_classes = columns - 4

        boxes_cxcywh = predictions[:, :4]
        if has_objectness:
            objectness = predictions[:, 4:5]
            class_scores = predictions[:, 5:] * objectness
        else:
            class_scores = predictions[:, 4 : 4 + num_classes]

        class_ids = class_scores.argmax(axis=1)
        confidences = class_scores[np.arange(class_scores.shape[0]), class_ids]
        keep_mask = confidences >= conf_threshold
        if not keep_mask.any():
            return []
        boxes_cxcywh = boxes_cxcywh[keep_mask]
        confidences = confidences[keep_mask]
        class_ids = class_ids[keep_mask]

        # cx, cy, w, h -> x1, y1, x2, y2 in letterboxed pixels.
        half = boxes_cxcywh[:, 2:4] / 2.0
        centres = boxes_cxcywh[:, 0:2]
        boxes_xyxy = np.concatenate([centres - half, centres + half], axis=1)

        # One NMS per class, matching what Ultralytics does by default: a pothole
        # next to a crack is not a duplicate.
        kept: list[int] = []
        for class_id in np.unique(class_ids):
            indices = np.where(class_ids == class_id)[0]
            for local in nms(boxes_xyxy[indices], confidences[indices], iou_threshold):
                kept.append(int(indices[local]))

        detections: list[Detection] = []
        for index in kept:
            # Undo the padding, then the scale, then clip to the real frame.
            x1, y1, x2, y2 = undo_letterbox(
                float(boxes_xyxy[index][0]),
                float(boxes_xyxy[index][1]),
                float(boxes_xyxy[index][2]),
                float(boxes_xyxy[index][3]),
                scale,
                (pad_x, pad_y),
                width,
                height,
            )
            if x2 - x1 < 1.0 or y2 - y1 < 1.0:
                continue
            code = self.class_code(int(class_ids[index]))
            detections.append(
                Detection(
                    class_code=code,
                    class_name=class_description(code),
                    confidence=float(confidences[index]),
                    x1=x1,
                    y1=y1,
                    x2=x2,
                    y2=y2,
                    frame_index=frame_index,
                )
            )

        detections.sort(key=lambda item: item.confidence, reverse=True)
        return detections

    def close(self) -> None:
        """Nothing to release: onnxruntime holds no camera or file handle."""
        return None
