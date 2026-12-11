"""Video analysis: sample a clip, inspect frames, and report one result for it.

This module is an addition beyond the project's approved objectives, which cover
single images. It is kept in its own file, reachable from one clearly marked
page, so the main application does not depend on it.

Two decisions shape the design:

1. **One record per clip, not one per frame.** A video is one inspection of one
   road, so it produces one row in the history. Its detections are the best
   detection of each class found anywhere in the clip (highest confidence), and
   its severity is the worst frame's assessment - a road is as bad as its worst
   moment. Every number in the record therefore comes from a real frame, and the
   record says which frame each detection came from.
2. **Work in small steps.** ``VideoSession.step()`` analyses a few frames and
   returns, so the page can update a progress bar and offer a Stop button between
   steps. A single long call would freeze the interface with no way out.

Guards: a maximum number of analysed frames, a maximum clip length, and the file
size limit the page enforces before this module is called.
"""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass, field


@dataclass
class FrameResult:
    """One analysed frame, kept for the summary and the worst-frame display."""

    frame_index: int
    timestamp_s: float
    image: object = None
    detections: list = field(default_factory=list)
    assessment: object = None


def probe_video(path) -> dict:
    """Read the basic facts about a video file, or raise a readable error."""
    import cv2

    capture = cv2.VideoCapture(str(path))
    if not capture.isOpened():
        capture.release()
        raise ValueError(
            "This file could not be opened as a video. It may be corrupt or use a codec OpenCV cannot read."
        )
    fps = float(capture.get(cv2.CAP_PROP_FPS) or 0.0)
    frame_count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
    height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
    capture.release()
    duration = (frame_count / fps) if fps > 0 else 0.0
    return {"fps": fps, "frame_count": frame_count, "width": width, "height": height, "duration_s": duration}


class VideoSession:
    """A video being analysed a few frames at a time.

    The page creates one, calls ``step()`` on each rerun, and calls ``close()``
    when it is finished or stopped. The uploaded bytes are written to a temporary
    file because OpenCV needs a path; that file is deleted by ``close()`` and
    never outlives the session.
    """

    def __init__(self, file_bytes: bytes, sample_fps: float = 1.0, max_frames: int = 40, max_duration_s: float = 180.0):
        import cv2

        if sample_fps <= 0:
            raise ValueError("sample_fps must be greater than zero")
        if max_frames < 1:
            raise ValueError("max_frames must be at least 1")

        handle = tempfile.NamedTemporaryFile(delete=False, suffix=".mp4")
        handle.write(file_bytes)
        handle.close()
        self.temp_path = handle.name

        self.info = probe_video(self.temp_path)
        if self.info["duration_s"] > max_duration_s:
            self.close()
            raise ValueError(
                f"This clip is {self.info['duration_s']:.0f} s long, over the {max_duration_s:.0f} s limit. "
                "Trim it first."
            )

        self.native_fps = self.info["fps"] if self.info["fps"] > 0 else 25.0
        self.step_size = max(1, int(round(self.native_fps / sample_fps)))
        self.max_frames = max_frames
        self.capture = cv2.VideoCapture(self.temp_path)
        self.frame_index = 0
        self.frames = []
        self.finished = False
        self.stopped = False

    @property
    def planned_frames(self) -> int:
        """How many frames the sampling will analyse at most."""
        if self.info["frame_count"] > 0:
            return min(self.max_frames, max(1, self.info["frame_count"] // self.step_size))
        return self.max_frames

    @property
    def fraction(self) -> float:
        return min(1.0, len(self.frames) / max(1, self.planned_frames))

    def step(self, detector, conf: float, iou: float, chunk: int = 4) -> None:
        """Analyse up to ``chunk`` sampled frames, then return so the page can redraw."""
        import cv2
        from PIL import Image

        from app.severity import assess

        analysed = 0
        while analysed < chunk and len(self.frames) < self.max_frames:
            ok, frame = self.capture.read()
            if not ok:
                self.finished = True
                break
            if self.frame_index % self.step_size == 0:
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                image = Image.fromarray(rgb)
                detections = detector.predict(image, frame_index=self.frame_index, conf=conf, iou=iou)
                self.frames.append(
                    FrameResult(
                        frame_index=self.frame_index,
                        timestamp_s=self.frame_index / self.native_fps,
                        image=image,
                        detections=detections,
                        assessment=assess(detections, image.width, image.height),
                    )
                )
                analysed += 1
            self.frame_index += 1

        if len(self.frames) >= self.max_frames:
            self.finished = True

    def stop(self) -> None:
        """Stop early, keeping what has been analysed so far."""
        self.stopped = True
        self.finished = True

    def close(self) -> None:
        """Release the capture and delete the temporary file."""
        try:
            self.capture.release()
        except Exception:  # noqa: BLE001 - closing must never raise
            pass
        try:
            os.unlink(self.temp_path)
        except OSError:
            pass

    def summary(self) -> dict:
        """Aggregate the analysed frames into one inspection result.

        Per class, keep the most confident detection in the clip and the frame it
        came from. Severity comes from the worst frame. Nothing is averaged,
        because an average would describe a frame that never existed.
        """
        best_by_class = {}
        worst = None
        for frame in self.frames:
            for detection in frame.detections:
                current = best_by_class.get(detection.class_code)
                if current is None or detection.confidence > current["confidence"]:
                    best_by_class[detection.class_code] = {
                        "class_code": detection.class_code,
                        "class_name": detection.class_name,
                        "confidence": detection.confidence,
                        "x1": detection.x1,
                        "y1": detection.y1,
                        "x2": detection.x2,
                        "y2": detection.y2,
                        "frame_index": frame.frame_index,
                        "timestamp_s": frame.timestamp_s,
                    }
            if frame.assessment is not None and (worst is None or frame.assessment.score > worst.assessment.score):
                worst = frame

        return {
            "info": self.info,
            "frames_analysed": len(self.frames),
            "frames_planned": self.planned_frames,
            "stopped": self.stopped,
            "detections": sorted(best_by_class.values(), key=lambda item: -item["confidence"]),
            "worst_frame": worst,
            "settings": {"sample_fps": round(self.native_fps / self.step_size, 2), "max_frames": self.max_frames},
        }
