"""Settings for the desktop application, in one place.

Every default here can be changed from the command line (``run_desktop.py
--help``) or from the two launcher scripts, so nothing in this file has to be
edited to run the app on a different laptop.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

# desktop/ripdesktop/config.py -> desktop/ -> repository root
DESKTOP_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = DESKTOP_DIR.parent


def app_base_dir() -> Path:
    """The folder the application treats as its own.

    Run from source that is ``desktop/``. Frozen into a single executable by
    PyInstaller it is the folder holding the .exe, because that is the only place
    a person can find the database and drop a model next to the program.
    """
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return DESKTOP_DIR


# Where a Windows-ready model is expected. export_model.py writes to the first
# entry; the second keeps a model bundled inside a frozen executable working.
MODEL_DIRS = [app_base_dir() / "models", DESKTOP_DIR / "models"]
MODEL_DIR = MODEL_DIRS[0]

# Sample media the launcher and the V / F keys fall back to, so the app can be
# demonstrated without a camera and without hunting through folders on stage.
SAMPLES_DIR = DESKTOP_DIR / "samples"
SAMPLE_VIDEOS_DIR = SAMPLES_DIR / "videos"
SAMPLE_IMAGES_DIR = SAMPLES_DIR / "images"


@dataclass
class DesktopConfig:
    """Everything the running application needs to know about its environment."""

    # -- what to analyse -------------------------------------------------
    source: str = "camera"          # camera | video | folder
    camera_index: int = 0
    video_path: str | None = None
    folder_path: str | None = None

    # -- the model -------------------------------------------------------
    model_path: str | None = None   # None means "find it" (see models.find_model)
    imgsz: int = 640                # must match the size the ONNX file was exported at
    conf: float = 0.25
    iou: float = 0.45

    # -- capture and display ---------------------------------------------
    capture_width: int = 1280
    capture_height: int = 720
    capture_fps: float = 30.0
    display_width: int = 1024       # 0 keeps the source resolution
    fps_cap: float = 0.0            # 0 means "as fast as this machine allows"
    folder_interval_s: float = 2.0  # how long each photo stays on screen in folder mode
    loop_video: bool = False
    detect_every: int = 1           # analyse every Nth frame, showing the rest with the last boxes

    # -- where results go -------------------------------------------------
    db_path: str | None = None      # None means the project's app/config.py DB_PATH
    location: str = ""
    road_type: str = "local"        # local | arterial | highway
    store_images: bool = False      # opt-in, matching the project's privacy default
    autosave_on_exit: bool = True
    save_enabled: bool = True       # False runs the detector without writing to the database

    # -- window ------------------------------------------------------------
    window_title: str = "Road Damage Detection - offline desktop"
    show_help: bool = False

    def resolved_db_path(self) -> Path:
        """The SQLite file this run writes to: the project default unless overridden."""
        if self.db_path:
            return Path(self.db_path).expanduser()
        if getattr(sys, "frozen", False):
            # A frozen executable cannot write inside its own bundle, so its
            # history lives beside the .exe where the person can find it.
            return app_base_dir() / "data" / "app" / "inspections.db"
        from app.config import DB_PATH

        return DB_PATH
