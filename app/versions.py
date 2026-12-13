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


# -- comparing records ------------------------------------------------------

# The fields that decide whether two results may be compared at all. The checkpoint is the
# bytes the model actually ran, the model and dataset versions say what it was trained from,
# and the application version matters because the severity rule and the index are code: a
# change there moves a score with no change to the road.
COMPARISON_FIELDS = ("checkpoint_id", "model_version", "dataset_version", "app_version")

FIELD_LABELS = {
    "checkpoint_id": "checkpoint",
    "model_version": "model version",
    "dataset_version": "dataset version",
    "app_version": "application version",
}


def identity(record: dict) -> tuple:
    """The tuple that decides comparability. A missing value is ``unversioned``."""
    return tuple((record.get(field) or UNVERSIONED) for field in COMPARISON_FIELDS)


def compare(records: list[dict]) -> dict:
    """Whether a set of records was produced by the same thing, and what to say if not.

    The specification's rule is that results from different model versions are never
    compared without identifying the difference. This returns the difference in words a
    person can read, so the caller can put it beside the comparison rather than in a
    provenance note nobody opens.

    ``comparable`` is False as soon as one field differs. Two records that are both
    ``unversioned`` are comparable: they agree, and the agreement is honest.
    """
    identities = [identity(record) for record in records]
    if not identities:
        return {"comparable": True, "variants": [], "fields": [], "warning": "", "records": 0}

    variants: dict[tuple, int] = {}
    for item in identities:
        variants[item] = variants.get(item, 0) + 1

    if len(variants) == 1:
        return {"comparable": True, "variants": [], "fields": [], "warning": "", "records": len(records)}

    # Which fields actually differ across the set.
    differing = [
        field
        for index, field in enumerate(COMPARISON_FIELDS)
        if len({item[index] for item in identities}) > 1
    ]
    described = []
    for item, count in variants.items():
        parts = [f"{FIELD_LABELS[field]} {item[index]}" for index, field in enumerate(COMPARISON_FIELDS) if field in differing]
        described.append(f"{', '.join(parts)} ({count} record(s))")

    warning = (
        "These records were not produced by the same thing: "
        + "; ".join(described)
        + ". A difference between them may come from that change rather than from the road, so read the comparison "
        "as a difference in what was measured, not only in what is there. Re-inspecting with one checkpoint is the "
        "only way to compare like with like."
    )
    return {
        "comparable": False,
        "variants": described,
        "fields": differing,
        "warning": warning,
        "records": len(records),
    }
