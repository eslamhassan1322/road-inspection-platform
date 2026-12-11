"""Optional extra: sample a video and inspect individual frames.

This module is an addition beyond the project's approved objectives, which cover
single images. It is kept in its own file, reachable from one clearly marked
page, so the main application does not depend on it and it can be removed
without touching anything else.

How it works, and why it works this way:

* A video is decoded with OpenCV, which reads it frame by frame without
  extracting it to disk.
* We do not analyse every frame. Consecutive frames of a road are nearly
  identical, so the video is sampled at a target rate (``sample_fps``) and a hard
  cap on the number of analysed frames protects the CPU. The rate and the cap
  are both parameters, and the interface shows what was actually used.
* Every analysed frame is treated exactly like an uploaded image: it gets a
  severity assessment and its own row in the inspection history, tagged with its
  frame index. That keeps the dashboard arithmetic honest (one row, one analysed
  frame) instead of mixing "inspections" and "frames" in the same count.

Uploaded video bytes are written to a temporary file because OpenCV needs a path;
that file is deleted before the function returns. Nothing is kept.
"""

from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class FrameResult:
    """One analysed frame."""

    frame_index: int
    timestamp_s: float
    image: object                      # PIL.Image, kept so the frame can be shown
    detections: list = field(default_factory=list)
    assessment: object = None          # app.severity.SeverityAssessment


def probe_video(path: str | Path) -> dict:
    """Read the basic facts about a video file, or raise a readable error."""
    import cv2

    capture = cv2.VideoCapture(str(path))
    if not capture.isOpened():
        capture.release()
        raise ValueError("This file could not be opened as a video. It may be corrupt or use a codec OpenCV cannot read.")
    fps = float(capture.get(cv2.CAP_PROP_FPS) or 0.0)
    frame_count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
    height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
    capture.release()
    duration = (frame_count / fps) if fps > 0 else 0.0
    return {"fps": fps, "frame_count": frame_count, "width": width, "height": height, "duration_s": duration}


def analyse_video(
    file_bytes: bytes,
    detector,
    sample_fps: float = 1.0,
    max_frames: int = 40,
    progress_callback=None,
) -> dict:
    """Sample the video, run the detector on each sampled frame, and summarise.

    Returns a dict with the probe information, the analysed frames (as
    ``FrameResult`` objects), and the settings that were actually used. The
    caller decides what to store; this function only computes.
    """
    import cv2
    from PIL import Image

    from app.severity import assess

    if sample_fps <= 0:
        raise ValueError("sample_fps must be greater than zero")
    if max_frames < 1:
        raise ValueError("max_frames must be at least 1")

    # OpenCV needs a real path. A named temporary file is used and removed in
    # the finally block, so a failure halfway through still cleans up.
    suffix = ".mp4"
    handle = tempfile.NamedTemporaryFile(delete=False, suffix=suffix)
    temp_path = handle.name
    try:
        handle.write(file_bytes)
        handle.close()

        info = probe_video(temp_path)
        native_fps = info["fps"] if info["fps"] > 0 else 25.0
        # How many native frames to skip between samples.
        step = max(1, int(round(native_fps / sample_fps)))

        capture = cv2.VideoCapture(temp_path)
        frames: list[FrameResult] = []
        frame_index = 0
        analysed = 0

        while True:
            ok, frame = capture.read()
            if not ok:
                break
            if frame_index % step == 0:
                # OpenCV decodes BGR; Pillow and the model want RGB.
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                image = Image.fromarray(rgb)
                detections = detector.predict(image, frame_index=frame_index)
                assessment = assess(detections, image.width, image.height)
                frames.append(
                    FrameResult(
                        frame_index=frame_index,
                        timestamp_s=frame_index / native_fps,
                        image=image,
                        detections=detections,
                        assessment=assessment,
                    )
                )
                analysed += 1
                if progress_callback is not None:
                    progress_callback(analysed, max_frames)
                if analysed >= max_frames:
                    break
            frame_index += 1

        capture.release()

        if not frames:
            raise ValueError("No frames could be decoded from this video.")

        return {
            "info": info,
            "frames": frames,
            "settings": {"sample_fps": sample_fps, "max_frames": max_frames, "frame_step": step},
        }
    finally:
        # Never leave the temporary video behind.
        try:
            os.unlink(temp_path)
        except OSError:
            pass
