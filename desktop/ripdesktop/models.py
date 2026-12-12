"""Find the model file to run, and describe it honestly on screen.

The rules this module enforces:

* **The trained model is the default.** ``weights/best.pt`` is the yolov8s
  checkpoint that was fine-tuned on RDD2022 and evaluated (the numbers in
  ``docs`` belong to that file). It is what the application loads unless a
  person names another file with ``--model``. An ONNX export used to win over
  it, which meant a leftover smoke export could sit in ``desktop/models`` and be
  the model the committee saw.
* **The file is checked, not assumed.** The loader reads the file's size and
  sha256 and compares them with the fingerprint of the trained checkpoint
  recorded in this module. A file that does not match is still allowed to run
  (that is what ``--model`` is for), but it is named as *not* the trained model
  in the window, in the terminal and in the database record it writes.
* **The application never invents a model.** If nothing usable is found it
  raises ``ModelUnavailable`` with a message a person can act on.
* **A placeholder can never look like a result.** A smoke checkpoint trained on
  a handful of synthetic images says so in words, in red, on the frame and in
  the record.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from app.inference import ModelUnavailable, find_weights

from .config import MODEL_DIRS, REPO_ROOT

# The trained model this repository ships: yolov8s fine-tuned on RDD2022 at
# 640 px, classes in the order D00, D10, D20, D40. These two numbers are the
# identity of that file; weights/VERSION names the training run it came from.
TRAINED_WEIGHTS = REPO_ROOT / "weights" / "best.pt"
TRAINED_WEIGHTS_BYTES = 22_520_938
TRAINED_WEIGHTS_SHA256 = "288b620ae44335e0a5b40bdcce9dfb966bb4a56a0950a7c4a156121e19ca7ea4"
TRAINED_WEIGHTS_LABEL = "yolov8s fine-tuned on RDD2022, 640 px, classes D00/D10/D20/D40"

# A file is treated as a wiring check, not a result, when it sits where the smoke
# run writes or carries "smoke" in its name. This is a display rule only: it
# changes what the screen says, never what the model does.
SMOKE_MARKERS = ("smoke", "dummy", "untrained")

# export_model.py writes this sidecar next to the .onnx file. It records which
# checkpoint the export came from, so an exported model can be checked as
# honestly as the .pt file itself.
EXPORT_MANIFEST_SUFFIX = ".json"


@dataclass
class ModelChoice:
    """One resolved model file, with everything the interface needs to label it."""

    path: Path
    kind: str            # "onnx" | "pt"
    is_smoke: bool
    note: str = ""
    sha256: str | None = None
    size_bytes: int | None = None
    # True only when the file is provably the trained checkpoint: a .pt whose
    # sha256 matches, or an ONNX export whose manifest names that sha256.
    trained: bool = False

    @property
    def tag(self) -> str:
        """The words shown in a banner when this is not the trained model."""
        if self.is_smoke:
            return "SMOKE CHECKPOINT - NOT A TRAINED MODEL"
        if self.trained:
            return (
                "TRAINED MODEL - sha256 matches weights/best.pt"
                if self.kind == "pt"
                else "TRAINED MODEL - ONNX export of weights/best.pt"
            )
        return "NOT THE TRAINED MODEL - fingerprint does not match weights/best.pt"

    @property
    def check_line(self) -> str:
        """One line naming what was verified about the loaded file."""
        if self.is_smoke:
            return "SMOKE CHECKPOINT - NOT A TRAINED MODEL"
        if self.trained:
            if self.kind == "pt":
                return f"TRAINED - sha256 {self.short_sha or '?'} matches weights/best.pt ({TRAINED_WEIGHTS_LABEL})"
            return (
                "TRAINED - ONNX export of weights/best.pt "
                f"(source sha256 {TRAINED_WEIGHTS_SHA256[:12]}, this file {self.short_sha or '?'})"
            )
        reason = self.note or "its contents do not match the recorded trained checkpoint"
        return f"NOT THE TRAINED MODEL - {reason}"

    @property
    def short_sha(self) -> str:
        return (self.sha256 or "")[:12]

    def display_name(self) -> str:
        try:
            shown = self.path.resolve().relative_to(REPO_ROOT)
        except ValueError:
            shown = self.path.name
        return str(shown)

    def stored_reference(self) -> str:
        """What goes into the database's ``model_weights`` column.

        The record has to say which model produced it, not only which file, so a
        row written by a smoke checkpoint can never be read later as a result
        from the trained one.
        """
        if self.is_smoke:
            return self.display_name() + " [SMOKE CHECKPOINT]"
        if self.trained:
            return f"{self.display_name()} [TRAINED sha256 {self.short_sha}]"
        return f"{self.display_name()} [NOT THE TRAINED MODEL]"


def looks_like_smoke(path: Path) -> bool:
    lowered = str(path).lower()
    return any(marker in lowered for marker in SMOKE_MARKERS)


def sha256_of(path: Path) -> str | None:
    """The file's sha256, or None when it cannot be read."""
    digest = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1 << 20), b""):
                digest.update(chunk)
    except OSError:
        return None
    return digest.hexdigest()


def ultralytics_available() -> bool:
    """Whether this Python can open a .pt checkpoint at all."""
    try:
        import ultralytics  # noqa: F401
    except Exception:  # noqa: BLE001 - a broken install is the same as a missing one here
        return False
    return True


def read_export_manifest(path: Path) -> dict | None:
    """The export record export_model.py writes beside an .onnx file, if any."""
    sidecar = path.with_name(path.name + EXPORT_MANIFEST_SUFFIX)
    if not sidecar.is_file():
        return None
    try:
        data = json.loads(sidecar.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def onnx_candidates() -> list[Path]:
    """ONNX files the project can run, best.onnx first."""
    found: list[Path] = []
    for folder in (*MODEL_DIRS, REPO_ROOT / "weights", REPO_ROOT / "models"):
        if not folder.is_dir():
            continue
        for path in sorted(folder.glob("*.onnx")):
            if path not in found:
                found.append(path)
    found.sort(key=lambda path: (0 if path.name.lower() == "best.onnx" else 1, str(path)))
    return found


def _describe(path: Path) -> ModelChoice:
    """Build the ModelChoice for one file, with its fingerprint checked."""
    kind = "onnx" if path.suffix.lower() == ".onnx" else "pt"
    choice = ModelChoice(path=path, kind=kind, is_smoke=looks_like_smoke(path))
    try:
        choice.size_bytes = path.stat().st_size
    except OSError:
        choice.size_bytes = None
    choice.sha256 = sha256_of(path)

    if kind == "pt":
        if choice.sha256 == TRAINED_WEIGHTS_SHA256:
            choice.trained = True
            choice.note = f"the trained checkpoint this repository ships ({TRAINED_WEIGHTS_LABEL})"
        elif path.resolve() == TRAINED_WEIGHTS.resolve():
            choice.note = (
                "this file sits at weights/best.pt but its contents do not match the recorded "
                f"sha256 {TRAINED_WEIGHTS_SHA256[:12]}, so it is not the model that was trained and evaluated"
            )
        else:
            choice.note = "no record says where this checkpoint came from"
        return choice

    manifest = read_export_manifest(path)
    if manifest and manifest.get("source_sha256") == TRAINED_WEIGHTS_SHA256:
        choice.trained = True
        choice.note = "ONNX export of weights/best.pt, recorded by export_model.py"
    elif manifest:
        choice.note = (
            "an ONNX export, but of a checkpoint whose sha256 is not weights/best.pt "
            f"({str(manifest.get('source_sha256'))[:12]})"
        )
    else:
        choice.note = "no export record beside this ONNX file, so where it came from cannot be checked"
    return choice


def find_model(explicit: str | Path | None = None) -> ModelChoice:
    """Return the model to load.

    Order: an explicit path, then the trained ``weights/best.pt``, then an ONNX
    export, then whatever the project's own weights search finds. The ONNX file
    is only used ahead of ``weights/best.pt`` when PyTorch is not installed in
    this Python, because a .pt cannot be opened without it (that is the Windows
    path: the desktop setup installs onnxruntime, not 2 GB of PyTorch).
    """
    if explicit:
        path = Path(explicit).expanduser()
        if not path.is_file():
            raise ModelUnavailable(f"The model file was not found: {path}")
        choice = _describe(path)
        choice.note = f"chosen with --model; {choice.note}" if choice.note else "chosen with --model"
        return choice

    exports = onnx_candidates()

    if TRAINED_WEIGHTS.is_file():
        trained_choice = _describe(TRAINED_WEIGHTS)
        if ultralytics_available() or not exports:
            return trained_choice
        fallback = _describe(exports[0])
        fallback.note = (
            f"PyTorch is not installed in this Python, so weights/best.pt cannot be opened here; "
            f"{fallback.display_name()} is used instead. {fallback.note}"
        )
        return fallback

    if exports:
        choice = _describe(exports[0])
        choice.note = f"weights/best.pt is not present. {choice.note}"
        return choice

    weights = find_weights()
    if weights is not None:
        choice = _describe(Path(weights))
        choice.note = f"found by the project's weights search; {choice.note}"
        return choice

    raise ModelUnavailable(
        "No model file was found. The trained checkpoint belongs at weights/best.pt; put it there, "
        "or export it once with 'python desktop/export_model.py weights/best.pt', or pass "
        "--model <path>."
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
            f"{choice.path} is a PyTorch checkpoint and PyTorch/Ultralytics is not installed in this "
            f"Python, so it cannot be opened ({exc}). Either install the training requirements "
            "(pip install -r requirements.txt), or export the checkpoint once with "
            f"'python desktop/export_model.py {choice.path}' and the desktop app will run the "
            "export with a 12 MB runtime instead."
        ) from exc
    except Exception as exc:  # noqa: BLE001
        raise ModelUnavailable(f"The PyTorch checkpoint could not be loaded: {exc}") from exc
