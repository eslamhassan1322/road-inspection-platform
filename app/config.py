"""Every path and default the application uses, in one place.

Why one config module: the app is run from a few different places (a laptop, a
Streamlit Cloud deployment, a demo from another folder) and a path that is
resolved relative to the current working directory breaks in all of them. Here
the repository root is computed from this file's own location, so every other
module can ask for a path and get the same answer no matter where the app was
started from.
"""

from __future__ import annotations

from pathlib import Path

# app/config.py -> app/ -> repository root
REPO_ROOT = Path(__file__).resolve().parent.parent

# The application version lives in app/versions.py, which is stamped on every
# inspection. It is re-exported here so existing imports keep working, but versions.py
# is the single place to change it.
from app.versions import APP_VERSION  # noqa: E402  (kept last: it imports nothing)

# Where the trained weights are expected. train/train_yolo.py writes runs to
# this folder by default, so a fresh training run needs no configuration here.
DEFAULT_WEIGHTS = REPO_ROOT / "runs" / "train" / "road_damage" / "weights" / "best.pt"

# Extra places the app looks for weights before giving up, in priority order. A
# finished training run always wins: drop the Kaggle best.pt into weights/ and the
# app loads it with no code change.
WEIGHTS_SEARCH_PATHS = [
    DEFAULT_WEIGHTS,
    REPO_ROOT / "weights" / "best.pt",
    REPO_ROOT / "models" / "best.pt",
]

# The smoke run's checkpoint is a wiring check on synthetic images: one epoch, a
# handful of fake photos. It is used only when nothing else exists, and the
# interface says so, because its detections are not a result of this project.
SMOKE_WEIGHTS = REPO_ROOT / "runs" / "smoke" / "smoke_run" / "weights" / "best.pt"

# SQLite database file. It lives under data/ so it is covered by the same
# .gitignore rule as the datasets: inspection history is the user's data, not
# source code, and must not be committed.
DATA_DIR = REPO_ROOT / "data" / "app"
DB_PATH = DATA_DIR / "inspections.db"

# Inference defaults. The confidence threshold is deliberately higher than the
# 0.001 used for evaluation: evaluation wants to see every candidate to compute
# mAP correctly, a demo wants boxes the inspector can trust.
DEFAULT_CONF = 0.25
DEFAULT_IOU = 0.45
DEFAULT_IMGSZ = 640

# Upload limits. Streamlit reads the file into memory, so a cap protects a
# laptop with 8 GB of RAM from a 200 MB photo.
MAX_IMAGE_MB = 25

# How many photos one survey batch may analyse in a single press. A cap keeps a
# stray multi-select from occupying the machine for minutes.
MAX_BATCH_IMAGES = 20
MAX_VIDEO_MB = 200
# A clip longer than this is refused outright, so a long video cannot turn one
# click into ten minutes of work. Three minutes at one sampled frame per second
# is already more than a demonstration needs.
MAX_VIDEO_SECONDS = 180
ALLOWED_IMAGE_TYPES = ["jpg", "jpeg", "png", "bmp", "webp"]
ALLOWED_VIDEO_TYPES = ["mp4", "avi", "mov", "mkv"]

APP_TITLE = "Smart Road Inspection Platform"
APP_SUBTITLE = "Road damage detection, severity triage and inspection history"
