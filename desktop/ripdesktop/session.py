"""Turn what the window saw into inspection records the dashboard can read.

The database is the project's own (``app.database``), so a desktop session lands in
the same tables as a browser session and appears in the dashboard, the history,
the reports and the open-defect register without any extra work. This module does
not write SQL of its own: it builds the record the existing ``save_inspection``
expects and lets that function do the writing.

Two recording rules, both taken from the web application so the two cannot
disagree:

1. **One record per session, not one per frame.** A live pass along one road is
   one inspection. Its detections are the most confident detection of each class
   seen anywhere in the session, each keeping the frame number it came from, and
   its severity is the worst frame's assessment - a road is as bad as its worst
   moment. Writing a row per frame would bury the history in duplicates.
2. **A photo is its own inspection.** In folder mode each photo is one record,
   and the whole folder is grouped into a survey, which is what the project calls
   one pass along one road.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from app.database import create_survey, save_inspection
from app.severity import assess, priority


@dataclass
class FrameOutcome:
    """The worst frame seen so far, kept because a session's severity comes from it."""

    frame_index: int
    image_width: int
    image_height: int
    detections: list
    assessment: object
    original_bgr: np.ndarray | None = None
    annotated_bgr: np.ndarray | None = None


class SessionRecorder:
    """Accumulates one live pass and stores it as a single inspection record."""

    def __init__(
        self,
        config,
        model_reference: str,
        source_label: str,
        db_path: str | Path | None = None,
        run_settings: dict | None = None,
    ) -> None:
        self.config = config
        self.run_settings = dict(run_settings or {})
        self.model_reference = model_reference
        self.source_label = source_label
        self.db_path = db_path if db_path is not None else config.resolved_db_path()
        self.best_by_class: dict[str, dict] = {}
        self.worst: FrameOutcome | None = None
        self.frames = 0
        self.detections_seen = 0
        self.saved_ids: list[int] = []
        self.pending = False
        self.started_at = time.time()

    # -- collecting ------------------------------------------------------
    def add(
        self,
        frame_bgr: np.ndarray,
        frame_index: int,
        detections,
        annotated_bgr: np.ndarray | None = None,
        assessment=None,
    ):
        """Record one analysed frame and return its severity assessment."""
        height, width = frame_bgr.shape[:2]
        if assessment is None:
            assessment = assess(detections, width, height)
        self.frames += 1
        self.detections_seen += len(detections)
        if detections:
            self.pending = True

        for detection in detections:
            current = self.best_by_class.get(detection.class_code)
            if current is None or detection.confidence > current["detection"].confidence:
                self.best_by_class[detection.class_code] = {
                    "detection": detection,
                    "frame_index": frame_index,
                    "image_width": width,
                    "image_height": height,
                }

        if self.worst is None or assessment.score > self.worst.assessment.score:
            keep_images = bool(self.config.store_images)
            self.worst = FrameOutcome(
                frame_index=frame_index,
                image_width=width,
                image_height=height,
                detections=list(detections),
                assessment=assessment,
                original_bgr=frame_bgr.copy() if keep_images else None,
                annotated_bgr=annotated_bgr.copy() if (keep_images and annotated_bgr is not None) else None,
            )
        return assessment

    # -- reporting -------------------------------------------------------
    @property
    def classes(self) -> str:
        if not self.best_by_class:
            return "nothing detected"
        return "  ".join(
            f"{code} {entry['detection'].confidence * 100:.0f}%"
            for code, entry in sorted(self.best_by_class.items())
        )

    def summary(self) -> dict:
        worst = self.worst
        level = worst.assessment.level if worst else "Low"
        score = float(worst.assessment.score) if worst else 0.0
        priority_info = priority(score, self.config.road_type)
        return {
            "frames": self.frames,
            "detections_seen": self.detections_seen,
            "classes": sorted(self.best_by_class),
            "worst_frame": worst.frame_index if worst else None,
            "severity_level": level,
            "severity_score": round(score, 1),
            "priority_score": priority_info["priority_score"],
            "road_type": priority_info["road_type"],
            "duration_s": round(time.time() - self.started_at, 1),
        }

    def build_record(self) -> tuple[dict, list[dict]]:
        """The row and its detections, shaped the way ``save_inspection`` expects."""
        worst = self.worst
        level = worst.assessment.level if worst else "Low"
        score = float(worst.assessment.score) if worst else 0.0
        reasons = list(worst.assessment.reasons) if worst else ["The session ended before any frame was analysed."]
        recommendation = worst.assessment.recommendation if worst else ""
        priority_info = priority(score, self.config.road_type)

        detections = [
            entry["detection"].as_dict(entry["image_width"], entry["image_height"])
            for entry in self.best_by_class.values()
        ]
        detections.sort(key=lambda item: item["confidence"], reverse=True)

        record = {
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime()),
            "source_type": "video",
            "source_name": f"{self.source_label} [desktop]",
            "frame_index": worst.frame_index if worst else None,
            "location": self.config.location,
            "model_weights": self.model_reference,
            "imgsz": self.run_settings.get("imgsz"),
            "conf_threshold": self.run_settings.get("conf"),
            "iou_threshold": self.run_settings.get("iou"),
            "image_width": worst.image_width if worst else None,
            "image_height": worst.image_height if worst else None,
            "severity_level": level,
            "severity_score": round(score, 1),
            "severity_reasons": reasons,
            "recommendation": recommendation,
            "road_type": priority_info["road_type"],
            "priority_score": priority_info["priority_score"],
        }
        return record, detections

    # -- storing ---------------------------------------------------------
    def save(self, reason: str = "manual", force: bool = False) -> int | None:
        """Write this session to the database. Returns the new record's id.

        ``force`` is for an explicit save: the person pressed S, so a session that
        found nothing still gets a record - "this road was clean" is a real
        result, and an empty history is not the same claim.
        """
        if not self.config.save_enabled:
            return None
        if not force and not self.pending:
            return None

        record, detections = self.build_record()
        original, annotated = self._images()
        inspection_id = save_inspection(
            record,
            detections,
            db_path=self.db_path,
            original_jpeg=original,
            annotated_jpeg=annotated,
        )
        self.saved_ids.append(inspection_id)
        self.pending = False
        return inspection_id

    def _images(self) -> tuple[bytes | None, bytes | None]:
        """JPEG bytes for the worst frame, only when storing pictures was asked for."""
        if not self.config.store_images or self.worst is None:
            return None, None
        import cv2

        original = annotated = None
        if self.worst.original_bgr is not None:
            ok, buffer = cv2.imencode(".jpg", self.worst.original_bgr, [int(cv2.IMWRITE_JPEG_QUALITY), 82])
            original = buffer.tobytes() if ok else None
        if self.worst.annotated_bgr is not None:
            ok, buffer = cv2.imencode(".jpg", self.worst.annotated_bgr, [int(cv2.IMWRITE_JPEG_QUALITY), 82])
            annotated = buffer.tobytes() if ok else None
        return original, annotated


def save_photo_inspection(
    config,
    model_reference: str,
    image_name: str,
    frame_bgr: np.ndarray,
    annotated_bgr: np.ndarray | None,
    detections,
    survey_id: int | None = None,
    survey_position: int | None = None,
    db_path: str | Path | None = None,
) -> int | None:
    """Store one photo from folder mode as its own inspection record."""
    if not config.save_enabled:
        return None
    height, width = frame_bgr.shape[:2]
    assessment = assess(detections, width, height)
    priority_info = priority(assessment.score, config.road_type)
    record = {
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime()),
        "source_type": "image",
        "source_name": f"{image_name} [desktop]",
        "location": config.location,
        "model_weights": model_reference,
        "image_width": width,
        "image_height": height,
        "severity_level": assessment.level,
        "severity_score": round(assessment.score, 1),
        "severity_reasons": list(assessment.reasons),
        "recommendation": assessment.recommendation,
        "road_type": priority_info["road_type"],
        "priority_score": priority_info["priority_score"],
        "survey_id": survey_id,
        "survey_position": survey_position,
    }
    original = annotated = None
    if config.store_images:
        import cv2

        ok, buffer = cv2.imencode(".jpg", frame_bgr, [int(cv2.IMWRITE_JPEG_QUALITY), 82])
        original = buffer.tobytes() if ok else None
        if annotated_bgr is not None:
            ok, buffer = cv2.imencode(".jpg", annotated_bgr, [int(cv2.IMWRITE_JPEG_QUALITY), 82])
            annotated = buffer.tobytes() if ok else None
    return save_inspection(
        record,
        [item.as_dict(width, height) for item in detections],
        db_path=db_path if db_path is not None else config.resolved_db_path(),
        original_jpeg=original,
        annotated_jpeg=annotated,
    )


def open_survey(config, name: str, db_path: str | Path | None = None) -> int | None:
    """Create the survey that groups a folder of photos of one road."""
    if not config.save_enabled:
        return None
    return create_survey(
        name=name,
        location=config.location,
        road_type=config.road_type,
        notes="Created by the offline desktop application from a folder of photos.",
        db_path=db_path if db_path is not None else config.resolved_db_path(),
    )
