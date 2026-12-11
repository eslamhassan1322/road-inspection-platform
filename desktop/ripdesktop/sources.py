"""Where frames come from: a webcam, a video file, or a folder of photos.

Three sources, one interface, because the viva room may have a camera that
misbehaves, no camera at all, or light too poor for one. The app must be able to
fall back to a recorded clip or a set of photos without the person re-learning
the interface.

Every failure here is reported as a sentence that says what to try next. A source
that silently yields nothing looks exactly like a road with no damage, which is
the one confusion this application must never create.
"""

from __future__ import annotations

import sys
from pathlib import Path

import numpy as np

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".bmp", ".webp"}
VIDEO_SUFFIXES = {".mp4", ".avi", ".mov", ".mkv", ".m4v"}


class SourceError(RuntimeError):
    """A source that cannot be opened. The message is shown to the person."""


class FrameSource:
    """Common interface: read one frame, describe itself, close."""

    kind = "unknown"

    def read(self) -> tuple[bool, np.ndarray | None]:
        raise NotImplementedError

    def describe(self) -> str:
        return self.kind

    def resolution(self) -> tuple[int, int]:
        return (0, 0)

    def close(self) -> None:
        return None


class CameraSource(FrameSource):
    """A webcam, configured to a requested resolution and frame rate."""

    kind = "camera"

    def __init__(self, index: int = 0, width: int = 1280, height: int = 720, fps: float = 30.0) -> None:
        import cv2

        self.index = int(index)
        # On Windows the DirectShow backend opens in well under a second, where
        # the default Media Foundation path can take five seconds or fail.
        backends = [cv2.CAP_DSHOW, cv2.CAP_MSMF, cv2.CAP_ANY] if sys.platform.startswith("win") else [cv2.CAP_ANY]
        self.capture = None
        last_error = ""
        for backend in backends:
            capture = cv2.VideoCapture(self.index, backend)
            if capture.isOpened():
                self.capture = capture
                break
            capture.release()
            last_error = f"backend {backend}"
        if self.capture is None:
            raise SourceError(
                f"Camera {self.index} could not be opened ({last_error}). It may be in use by another "
                "application, disabled in Windows privacy settings, or not connected. Use a video "
                "file instead: press V, or start with --video <path>."
            )

        self.capture.set(cv2.CAP_PROP_FRAME_WIDTH, int(width))
        self.capture.set(cv2.CAP_PROP_FRAME_HEIGHT, int(height))
        self.capture.set(cv2.CAP_PROP_FPS, float(fps))
        self.capture.set(cv2.CAP_PROP_BUFFERSIZE, 1)

        # A webcam's first frames are often dark or empty while exposure settles.
        for _ in range(3):
            self.capture.read()

    def read(self):
        ok, frame = self.capture.read()
        if not ok or frame is None:
            return False, None
        return True, frame

    def describe(self) -> str:
        return f"webcam {self.index}"

    def resolution(self) -> tuple[int, int]:
        import cv2

        return (
            int(self.capture.get(cv2.CAP_PROP_FRAME_WIDTH) or 0),
            int(self.capture.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0),
        )

    def close(self) -> None:
        if self.capture is not None:
            self.capture.release()
            self.capture = None


class VideoSource(FrameSource):
    """A recorded clip, played at the speed it was recorded."""

    kind = "video"

    def __init__(self, path: str | Path, loop: bool = False) -> None:
        import cv2

        self.path = Path(path).expanduser()
        if not self.path.is_file():
            raise SourceError(f"The video file was not found: {self.path}")
        self.capture = cv2.VideoCapture(str(self.path))
        if not self.capture.isOpened():
            raise SourceError(
                f"{self.path.name} could not be opened as a video. It may be corrupt or use a codec "
                "this OpenCV build cannot decode; an MP4 (H.264) file is the safest choice."
            )
        self.loop = loop
        self.native_fps = float(self.capture.get(cv2.CAP_PROP_FPS) or 0.0) or 25.0
        self.frame_count = int(self.capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)

    def read(self):
        ok, frame = self.capture.read()
        if not ok and self.loop:
            import cv2

            self.capture.set(cv2.CAP_PROP_POS_FRAMES, 0)
            ok, frame = self.capture.read()
        if not ok or frame is None:
            return False, None
        return True, frame

    def replay(self) -> None:
        import cv2

        self.capture.set(cv2.CAP_PROP_POS_FRAMES, 0)

    def describe(self) -> str:
        seconds = self.frame_count / self.native_fps if self.native_fps else 0.0
        return f"video {self.path.name} ({seconds:.0f}s)"

    def resolution(self) -> tuple[int, int]:
        import cv2

        return (
            int(self.capture.get(cv2.CAP_PROP_FRAME_WIDTH) or 0),
            int(self.capture.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0),
        )

    def close(self) -> None:
        if self.capture is not None:
            self.capture.release()
            self.capture = None


class FolderSource(FrameSource):
    """A folder of photos, shown one at a time.

    This is the fallback that needs no camera and no video codec: photographs the
    student took on a phone, or the Egyptian set, analysed one after another.
    """

    kind = "folder"

    def __init__(self, folder: str | Path) -> None:
        import cv2  # noqa: F401 - imported here so a missing OpenCV fails loudly

        self.folder = Path(folder).expanduser()
        if not self.folder.is_dir():
            raise SourceError(f"The photo folder was not found: {self.folder}")
        self.files = sorted(p for p in self.folder.iterdir() if p.suffix.lower() in IMAGE_SUFFIXES)
        if not self.files:
            raise SourceError(
                f"No photos were found in {self.folder}. Supported types: "
                + ", ".join(sorted(IMAGE_SUFFIXES))
            )
        self.position = -1
        self.current = None
        self.current_name = ""
        self.total = len(self.files)

    def read(self):
        import cv2

        self.position += 1
        if self.position >= len(self.files):
            return False, None
        path = self.files[self.position]
        frame = cv2.imread(str(path))
        if frame is None:
            # A file with the right extension but unreadable content: skip it
            # rather than pretend the road was clean.
            self.current_name = f"{path.name} (unreadable)"
            return self.read()
        self.current = frame
        self.current_name = path.name
        return True, frame

    def describe(self) -> str:
        return f"photos {self.position + 1}/{self.total} {self.current_name}"

    def resolution(self) -> tuple[int, int]:
        if self.current is None:
            return (0, 0)
        return (int(self.current.shape[1]), int(self.current.shape[0]))

    def close(self) -> None:
        self.current = None


def build_source(kind: str, **kwargs) -> FrameSource:
    """Build the source named on the command line, or raise a readable error."""
    kind = (kind or "camera").lower()
    if kind == "camera":
        return CameraSource(
            index=kwargs.get("camera_index", 0),
            width=kwargs.get("capture_width", 1280),
            height=kwargs.get("capture_height", 720),
            fps=kwargs.get("capture_fps", 30.0),
        )
    if kind == "video":
        path = kwargs.get("video_path")
        if not path:
            raise SourceError("No video path was given. Use --video <path to an mp4>.")
        return VideoSource(path, loop=bool(kwargs.get("loop_video", False)))
    if kind == "folder":
        path = kwargs.get("folder_path")
        if not path:
            raise SourceError("No photo folder was given. Use --folder <path>.")
        return FolderSource(path)
    raise SourceError(f"Unknown source '{kind}'. Use camera, video or folder.")
