"""Version stamps for every inspection: what produced this record.

Why this exists: a detection is only reproducible if you know what made it. Two
records that look identical can come from different checkpoints, different dataset
versions or a different application build, and without the stamp there is no way to
tell afterwards. Every inspection therefore carries:

* ``app_version`` - the build of this application, from `app/config.py`.
* ``model_version`` - the version label of the weights, read from
  ``weights/VERSION`` (or ``runs/train/road_damage/VERSION``) when it exists.
* ``dataset_version`` - the version label of the dataset, read from
  ``data/yolo/VERSION`` when it exists.
* ``checkpoint_id`` - the checkpoint file name plus a short hash of its bytes, so
  two files that share a name are still distinguishable.

Honesty rule: when a version file does not exist, the value is stored as
``unversioned`` rather than invented from a date or a folder name. A record that says
"unversioned" is telling the truth; a record with a plausible-looking version that
nobody wrote would not be.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

# This module deliberately imports nothing from the rest of the app. The deployed
# container runs the entry script with its own folder on sys.path, where an absolute
# "from app.config import ..." inside the package failed and the fallback
# "from config import ..." resolved to OpenCV's own cv2/config.py, a different module
# with the same name. Both failures happened only in production. Computing the two
# values here, from this file's own location, removes the ambiguity entirely.
REPO_ROOT = Path(__file__).resolve().parent.parent

# The version of this application, stamped on every inspection it saves. Bump it when
# behaviour that affects a stored record changes, so two records can be told apart.
# app/config.py re-exports this value, so there is still one place to change it.
APP_VERSION = "1.0.0"

UNVERSIONED = "unversioned"

MODEL_VERSION_FILES = [
    REPO_ROOT / "weights" / "VERSION",
    REPO_ROOT / "runs" / "train" / "road_damage" / "VERSION",
]
DATASET_VERSION_FILES = [
    REPO_ROOT / "data" / "yolo" / "VERSION",
]


def _read_first(paths: list[Path]) -> str:
    """The first version label that exists, or ``unversioned``."""
    for path in paths:
        try:
            text = path.read_text(encoding="utf-8").strip()
        except OSError:
            continue
        if text:
            return text
    return UNVERSIONED


def model_version() -> str:
    return _read_first(MODEL_VERSION_FILES)


def dataset_version() -> str:
    return _read_first(DATASET_VERSION_FILES)


def checkpoint_id(weights_path: str | Path | None) -> str:
    """File name plus the first eight hex characters of the file's SHA-256.

    Reading a few megabytes once per inspection is cheap next to inference, and it is
    the only way to tell two checkpoints called ``best.pt`` apart.
    """
    if not weights_path:
        return UNVERSIONED
    path = Path(weights_path)
    if not path.is_file():
        return UNVERSIONED
    digest = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            for block in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(block)
    except OSError:
        return UNVERSIONED
    return f"{path.name}@{digest.hexdigest()[:8]}"


def stamp(weights_path: str | Path | None) -> dict:
    """The four version fields, ready to go into an inspection record."""
    return {
        "app_version": APP_VERSION,
        "model_version": model_version(),
        "dataset_version": dataset_version(),
        "checkpoint_id": checkpoint_id(weights_path),
    }


def describe(record: dict) -> str:
    """One readable line for the interface and for a report."""
    return (
        f"app {record.get('app_version') or UNVERSIONED}, "
        f"model {record.get('model_version') or UNVERSIONED}, "
        f"dataset {record.get('dataset_version') or UNVERSIONED}, "
        f"checkpoint {record.get('checkpoint_id') or UNVERSIONED}, "
        f"confidence {record.get('conf_threshold') if record.get('conf_threshold') is not None else 'not recorded'}, "
        f"image size {record.get('imgsz') if record.get('imgsz') is not None else 'not recorded'}"
    )
