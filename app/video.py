"""Video analysis: sample a clip, inspect frames, and report one result for it.

This module is an addition beyond the project's approved objectives, which cover
single images. It is kept in its own file, reachable from one clearly marked
page, so the main application does not depend on it.

Two decisions shape the design:

1. **One record per clip, not one per frame, and one detection per tracked
   defect.** A video is one inspection of one road, so it produces one row in the
   history. ``app/tracking.py`` follows each box from frame to frame, so the
   record's detections are the defects themselves rather than a frame count or the
   best box of each class - the old behaviour collapsed two potholes of the same
   class into one. Severity is the worst frame's assessment, because a road is as
   bad as its worst moment.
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

from app.tracking import DEFAULT_IOU_THRESHOLD, DEFAULT_MAX_MISSED, DEFAULT_MIN_HITS, IoUTracker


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
        """Aggregate the analysed frames into one inspection result."""
        return summarise(
            self.frames,
            info=self.info,
            planned_frames=self.planned_frames,
            stopped=self.stopped,
            settings={"sample_fps": round(self.native_fps / self.step_size, 2), "max_frames": self.max_frames},
        )


def summarise(
    frames: list,
    info: dict | None = None,
    planned_frames: int | None = None,
    stopped: bool = False,
    settings: dict | None = None,
    iou_threshold: float = DEFAULT_IOU_THRESHOLD,
    max_missed: int = DEFAULT_MAX_MISSED,
    min_hits: int = DEFAULT_MIN_HITS,
) -> dict:
    """Turn analysed frames into one clip result, with one detection per tracked defect.

    Kept as a plain function over a list of frames so it can be tested without a
    video file, a codec or a model: the tests build frames by hand and check that
    two potholes stay two defects and that a one-frame blip is not counted.

    Nothing is averaged across frames. Each reported box is a real box from a real
    frame, and the severity comes from the worst frame.
    """
    tracker = IoUTracker(iou_threshold=iou_threshold, max_missed=max_missed, min_hits=min_hits)
    worst = None
    for frame in sorted(frames, key=lambda item: item.frame_index):
        tracker.update(frame.detections, frame.frame_index)
        if frame.assessment is not None and (worst is None or frame.assessment.score > worst.assessment.score):
            worst = frame

    tracks = tracker.finish()
    timestamps = {frame.frame_index: frame.timestamp_s for frame in frames}
    # The box area ratio needs the frame's size, so it is taken from the frame the
    # reported box actually came from rather than assumed to be constant.
    sizes = {
        frame.frame_index: (frame.image.width, frame.image.height)
        for frame in frames
        if getattr(frame, "image", None) is not None
    }

    detections = []
    track_rows = []
    for track in tracks:
        row = track.as_dict()
        row["timestamp_s"] = round(timestamps.get(row["best_frame"], 0.0), 2)
        width, height = sizes.get(row["best_frame"], (0, 0))
        box_area = max(0.0, row["x2"] - row["x1"]) * max(0.0, row["y2"] - row["y1"])
        row["area_ratio"] = round(box_area / (width * height), 5) if width and height else 0.0
        track_rows.append(row)
        detections.append(
            {
                "class_code": row["class_code"],
                "class_name": row["class_name"],
                "confidence": row["confidence"],
                "x1": row["x1"],
                "y1": row["y1"],
                "x2": row["x2"],
                "y2": row["y2"],
                "frame_index": row["best_frame"],
                "timestamp_s": row["timestamp_s"],
                "track_id": row["track_id"],
                "first_frame": row["first_frame"],
                "last_frame": row["last_frame"],
                "frames_seen": row["frames_seen"],
                "area_ratio": row["area_ratio"],
            }
        )

    return {
        "info": info or {},
        "frames_analysed": len(frames),
        "frames_planned": planned_frames if planned_frames is not None else len(frames),
        "stopped": stopped,
        "detections": sorted(detections, key=lambda item: -item["confidence"]),
        "tracks": track_rows,
        "distinct_defects": len(tracks),
        "single_frame_detections": len(tracker.discarded),
        "worst_frame": worst,
        "settings": settings or {},
        "tracking": {"iou_threshold": iou_threshold, "max_missed": max_missed, "min_hits": min_hits},
    }
