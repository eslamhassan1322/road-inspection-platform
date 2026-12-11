"""Load the trained YOLO model and turn an image into detections.

Two rules shape this module:

1. **No model, no prediction.** If the weights file is missing, or Ultralytics
   is not installed, or the file is not a usable checkpoint, the module raises
   ``ModelUnavailable`` with a message that says what to do. It never returns a
   made-up box, and it never silently returns an empty list, because an empty
   list would look like "this road is fine".
2. **The app never writes to disk.** The image is passed as a Pillow object in
   memory, and the detections are returned as plain Python objects.

The model is loaded once per process and reused: loading a YOLO checkpoint
takes a couple of seconds, and doing it per click would make the app feel
broken.
"""

from __future__ import annotations

from dataclasses import dataclass

from PIL import Image
from pathlib import Path

from app.config import DEFAULT_CONF, DEFAULT_IMGSZ, DEFAULT_IOU, REPO_ROOT, SMOKE_WEIGHTS, WEIGHTS_SEARCH_PATHS


class ModelUnavailable(RuntimeError):
    """Raised when inference cannot run. The message is shown to the user."""


@dataclass
class Detection:
    """One predicted box, in the image's own pixel coordinates."""

    class_code: str
    class_name: str
    confidence: float
    x1: float
    y1: float
    x2: float
    y2: float
    frame_index: int | None = None

    @property
    def width(self) -> float:
        return max(0.0, self.x2 - self.x1)

    @property
    def height(self) -> float:
        return max(0.0, self.y2 - self.y1)

    @property
    def area(self) -> float:
        return self.width * self.height

    def as_dict(self, image_width: int, image_height: int) -> dict:
        """Shape the database and the reports both expect."""
        image_area = max(1.0, float(image_width) * float(image_height))
        return {
            "class_code": self.class_code,
            "class_name": self.class_name,
            "confidence": float(self.confidence),
            "x1": float(self.x1),
            "y1": float(self.y1),
            "x2": float(self.x2),
            "y2": float(self.y2),
            "area_ratio": float(self.area / image_area),
            "frame_index": self.frame_index,
        }


def find_weights(explicit_path: str | Path | None = None) -> Path | None:
    """Return the weights file to use, or None when there is not one.

    An explicit path wins. Otherwise the usual training output locations are
    tried in order, so a student who just finished a run does not have to
    configure anything.
    """
    if explicit_path:
        candidate = Path(explicit_path)
        return candidate if candidate.is_file() else None

    for candidate in WEIGHTS_SEARCH_PATHS:
        if Path(candidate).is_file():
            return Path(candidate)

    # A training run started without the documented output folder still counts:
    # the newest best.pt anywhere under runs/ wins, except the smoke run, which is
    # tried last because it must never outrank a real run.
    candidates = [
        path
        for path in Path(REPO_ROOT).glob("runs/**/weights/best.pt")
        if path.resolve() != Path(SMOKE_WEIGHTS).resolve()
    ]
    if candidates:
        return max(candidates, key=lambda path: path.stat().st_mtime)

    if Path(SMOKE_WEIGHTS).is_file():
        return Path(SMOKE_WEIGHTS)
    return None


class DamageDetector:
    """A thin wrapper around an Ultralytics model, with honest failure modes."""

    def __init__(
        self,
        weights_path: str | Path | None = None,
        imgsz: int = DEFAULT_IMGSZ,
        conf: float = DEFAULT_CONF,
        iou: float = DEFAULT_IOU,
        device: str | None = None,
    ) -> None:
        self.requested_weights = weights_path
        self.imgsz = imgsz
        self.conf = conf
        self.iou = iou
        self.device = device
        self._model = None
        self._names: dict[int, str] = {}
        self.weights_path: Path | None = None
        self.load_error: str | None = None

    # -- status ----------------------------------------------------------
    def status(self) -> dict:
        """What the app needs to know before it offers a button.

        Returns a dict rather than raising, because the interface has to render
        an explanation in place of the analysis controls.
        """
        weights = find_weights(self.requested_weights)
        ultralytics_available = True
        try:
            import ultralytics  # noqa: F401
        except ImportError:
            ultralytics_available = False

        available = bool(weights) and ultralytics_available and self.load_error is None
        if not ultralytics_available:
            reason = (
                "The Ultralytics package is not installed in this environment, so no model can "
                "be loaded. Install the requirements with: pip install -r requirements.txt"
            )
        elif weights is None:
            reason = (
                "No trained weights were found. Train a model first "
                "(python train/train_yolo.py --config configs/kaggle.yaml), or copy a best.pt into "
                "weights/best.pt or runs/train/road_damage/weights/, then reload this page."
            )
        elif self.load_error:
            reason = f"The weights file could not be loaded: {self.load_error}"
        else:
            reason = "Model ready."

        is_smoke = bool(weights) and Path(weights).resolve() == Path(SMOKE_WEIGHTS).resolve()
        return {
            "available": available,
            "reason": reason,
            "is_smoke": is_smoke,
            "weights_path": str(weights) if weights else None,
            "loaded": self._model is not None,
            "class_names": dict(self._names),
            "imgsz": self.imgsz,
            "conf": self.conf,
            "iou": self.iou,
            "device": self.device or "auto",
        }

    # -- loading ---------------------------------------------------------
    def load(self):
        """Load the checkpoint once and keep it.

        Raising ``ModelUnavailable`` here (rather than returning None) keeps the
        caller honest: there is no code path where a prediction is produced
        without a model.
        """
        if self._model is not None:
            return self._model

        weights = find_weights(self.requested_weights)
        if weights is None:
            self.load_error = "weights not found"
            raise ModelUnavailable(self.status()["reason"])

        try:
            from ultralytics import YOLO
        except ImportError as exc:
            self.load_error = f"ultralytics import failed ({exc})"
            raise ModelUnavailable(self.status()["reason"]) from exc

        try:
            model = YOLO(str(weights))
        except Exception as exc:  # noqa: BLE001 - any load failure is reported, not hidden
            self.load_error = str(exc)
            raise ModelUnavailable(self.status()["reason"]) from exc

        self._model = model
        self.weights_path = weights
        # Ultralytics exposes the class names it was trained with. Using them,
        # not our own constants, means a model trained on a reordered dataset
        # still reports the right labels.
        self._names = {int(key): str(value) for key, value in getattr(model, "names", {}).items()}
        return self._model

    # -- inference -------------------------------------------------------
    def predict(self, image, frame_index: int | None = None, conf: float | None = None, iou: float | None = None) -> list[Detection]:
        """Run the model on a Pillow image and return its boxes.

        ``image`` must be a ``PIL.Image.Image`` in RGB. Nothing is written to
        disk: Ultralytics accepts a numpy array directly.

        ``conf`` and ``iou`` override the values the detector was built with, so
        the interface can move its sliders without reloading the model.
        """
        model = self.load()

        # Pass the Pillow image itself, never a numpy array. Ultralytics treats a
        # numpy array as OpenCV-ordered BGR and converts a Pillow image from RGB,
        # so handing it np.asarray(image) silently swapped the red and blue
        # channels before the model saw the photo: boxes survived, the
        # confidences and class scores did not. This was a real defect, found by
        # comparing the app's output against the same weights fed a PIL image.
        source = image if isinstance(image, Image.Image) else Image.fromarray(image)
        if source.mode != "RGB":
            source = source.convert("RGB")
        results = model.predict(
            source=source,
            imgsz=self.imgsz,
            conf=self.conf if conf is None else conf,
            iou=self.iou if iou is None else iou,
            device=self.device,
            verbose=False,
        )
        if not results:
            return []

        result = results[0]
        boxes = getattr(result, "boxes", None)
        if boxes is None or len(boxes) == 0:
            return []

        coordinates = boxes.xyxy.cpu().numpy()
        confidences = boxes.conf.cpu().numpy()
        class_ids = boxes.cls.cpu().numpy().astype(int)

        detections = []
        for (x1, y1, x2, y2), confidence, class_id in zip(coordinates, confidences, class_ids):
            code = self._names.get(int(class_id), str(class_id))
            detections.append(
                Detection(
                    class_code=code,
                    class_name=class_description(code),
                    confidence=float(confidence),
                    x1=float(x1),
                    y1=float(y1),
                    x2=float(x2),
                    y2=float(y2),
                    frame_index=frame_index,
                )
            )
        detections.sort(key=lambda item: item.confidence, reverse=True)
        return detections


def class_description(code: str) -> str:
    """Readable name for a class code, without importing the data package.

    The app has to run even when the data pipeline folder is not present, so the
    lookup is done here with a small fallback rather than a hard import.
    """
    try:
        from data.rdd_classes import describe

        return describe(code)
    except Exception:  # noqa: BLE001 - a missing name must not break inference
        return code
