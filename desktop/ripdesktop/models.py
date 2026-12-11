"""Find the model file to run, and describe it honestly on screen.

The rules this module enforces:

* The application **never invents** a model. If nothing usable is found it raises
  ``ModelUnavailable`` with a message a person can act on.
* The file it loaded is **named on screen**, and a checkpoint that is not a
  trained model says so in those words. A smoke checkpoint trained on a handful
  of synthetic images must never be mistaken for the trained model in front of a
  committee.
* ONNX is the default because it needs no PyTorch: a small, fast, offline
  runtime. A ``.pt`` checkpoint still works when Ultralytics is installed, which
  is what makes the workflow "train on Kaggle, export, run" possible.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from app.inference import ModelUnavailable, find_weights

from .config import MODEL_DIRS, REPO_ROOT

# A file is treated as a wiring check, not a result, when it sits where the smoke
# run writes or carries "smoke" in its name. This is a display rule only: it
# changes what the screen says, never what the model does.
SMOKE_MARKERS = ("smoke", "dummy", "untrained")


@dataclass
class ModelChoice:
    """One resolved model file, with everything the interface needs to label it."""

    path: Path
    kind: str            # "onnx" | "pt"
    is_smoke: bool
    note: str = ""

    @property
    def tag(self) -> str:
        """Short status word shown next to the file name."""
        return "SMOKE CHECKPOINT - NOT A TRAINED MODEL" if self.is_smoke else "model loaded"

    def display_name(self) -> str:
        try:
            shown = self.path.resolve().relative_to(REPO_ROOT)
        except ValueError:
            shown = self.path.name
        return str(shown)

    def stored_reference(self) -> str:
        """What goes into the database's ``model_weights`` column."""
        return self.display_name() + (" [SMOKE CHECKPOINT]" if self.is_smoke else "")


def looks_like_smoke(path: Path) -> bool:
    lowered = str(path).lower()
    return any(marker in lowered for marker in SMOKE_MARKERS)


def find_model(explicit: str | Path | None = None) -> ModelChoice:
    """Return the model to load, preferring a Windows-ready ONNX export.

    Order: an explicit path, then ``desktop/models/*.onnx`` (best.onnx first),
    then any ``.onnx`` next to the project's weights, then the ``.pt`` search
    path the web application already uses.
    """
    if explicit:
        path = Path(explicit).expanduser()
        if not path.is_file():
            raise ModelUnavailable(f"The model file was not found: {path}")
        kind = "onnx" if path.suffix.lower() == ".onnx" else "pt"
        return ModelChoice(path=path, kind=kind, is_smoke=looks_like_smoke(path))

    onnx_candidates: list[Path] = []
    for folder in (*MODEL_DIRS, REPO_ROOT / "weights", REPO_ROOT / "models"):
        if folder.is_dir():
            onnx_candidates.extend(sorted(folder.glob("*.onnx")))
    if onnx_candidates:
        preferred = [p for p in onnx_candidates if p.name.lower() == "best.onnx"]
        path = preferred[0] if preferred else max(onnx_candidates, key=lambda p: p.stat().st_mtime)
        return ModelChoice(path=path, kind="onnx", is_smoke=looks_like_smoke(path))

    weights = find_weights()
    if weights is not None:
        return ModelChoice(
            path=Path(weights),
            kind="pt",
            is_smoke=looks_like_smoke(Path(weights)),
            note="No ONNX export was found, so the PyTorch checkpoint is used directly.",
        )

    raise ModelUnavailable(
        "No model file was found. Put best.onnx in desktop/models/ (create it with "
        "'python desktop/export_model.py weights/best.pt'), or train a model first."
    )


def load_detector(choice: ModelChoice, imgsz: int, conf: float, iou: float):
    """Build the detector for a resolved model, with an honest error if it fails."""
    if choice.kind == "onnx":
        from .onnx_backend import OnnxDetector

        try:
            return OnnxDetector(choice.path, imgsz=imgsz, conf=conf, iou=iou)
        except ImportError as exc:
            raise ModelUnavailable(
                "onnxruntime is not installed in this Python environment, so the ONNX model "
                f"cannot run ({exc}). Run the setup script again, or install it with: "
                "pip install onnxruntime"
            ) from exc
        except Exception as exc:  # noqa: BLE001 - any load failure is reported, not hidden
            raise ModelUnavailable(f"The ONNX model could not be loaded: {exc}") from exc

    from .torch_backend import TorchDetector

    try:
        return TorchDetector(choice.path, imgsz=imgsz, conf=conf, iou=iou)
    except ImportError as exc:
        raise ModelUnavailable(
            "This is a PyTorch (.pt) checkpoint and Ultralytics is not installed, so it cannot be "
            "loaded. Either install the training requirements, or export the checkpoint once with "
            "'python desktop/export_model.py " + str(choice.path) + "'."
        ) from exc
    except Exception as exc:  # noqa: BLE001
        raise ModelUnavailable(f"The PyTorch checkpoint could not be loaded: {exc}") from exc
