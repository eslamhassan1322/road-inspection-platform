"""Tests for the clip summary in app/video.py, and for storing its tracks.

No video file and no model: the frames are built by hand, which is the point.
Before tracking, a clip kept the most confident box of each class, so two potholes
in the same clip became one detection. These tests exist so that cannot come back.
"""

from __future__ import annotations

import json

import numpy as np
import pytest
from PIL import Image

from app import database, pipeline
from app.inference import Detection
from app.video import FrameResult, summarise


def detection(class_code="D40", confidence=0.8, box=(10, 10, 60, 60)) -> Detection:
    x1, y1, x2, y2 = box
    return Detection(
        class_code=class_code,
        class_name={"D40": "Pothole", "D00": "Longitudinal crack"}.get(class_code, class_code),
        confidence=confidence,
        x1=x1,
        y1=y1,
        x2=x2,
        y2=y2,
    )


class StubAssessment:
    def __init__(self, score):
        self.score = score


def frame(index, detections, score=10.0, size=(320, 240)) -> FrameResult:
    return FrameResult(
        frame_index=index,
        timestamp_s=float(index),
        image=Image.new("RGB", size, (90, 90, 90)),
        detections=detections,
        assessment=StubAssessment(score),
    )


def test_two_potholes_in_one_clip_are_two_defects():
    frames = [
        frame(i, [detection(box=(10, 10, 60, 60)), detection(box=(200, 120, 260, 180))])
        for i in range(5)
    ]
    summary = summarise(frames)
    assert summary["distinct_defects"] == 2
    assert len(summary["detections"]) == 2
    assert summary["single_frame_detections"] == 0
    for row in summary["tracks"]:
        assert row["frames_seen"] == 5
        assert row["first_frame"] == 0 and row["last_frame"] == 4


def test_one_pothole_in_twenty_frames_is_one_defect_not_twenty():
    frames = [frame(i, [detection(box=(10 + i, 10, 60 + i, 60))]) for i in range(20)]
    summary = summarise(frames)
    assert summary["distinct_defects"] == 1
    assert summary["tracks"][0]["frames_seen"] == 20


def test_a_one_frame_blip_is_reported_separately_and_not_stored():
    frames = [frame(i, [detection(box=(10, 10, 60, 60))]) for i in range(4)]
    frames[2] = frame(2, [detection(box=(10, 10, 60, 60)), detection(box=(250, 20, 300, 70))])
    summary = summarise(frames)
    assert summary["distinct_defects"] == 1
    assert summary["single_frame_detections"] == 1
    assert len(summary["detections"]) == 1


def test_severity_comes_from_the_worst_frame():
    frames = [
        frame(0, [], score=5.0),
        frame(1, [detection()], score=42.0),
        frame(2, [detection()], score=11.0),
    ]
    summary = summarise(frames)
    assert summary["worst_frame"].frame_index == 1


def test_an_empty_clip_summarises_to_zero_without_raising():
    summary = summarise([])
    assert summary["distinct_defects"] == 0
    assert summary["detections"] == []
    assert summary["worst_frame"] is None
    assert summary["frames_analysed"] == 0


def test_the_summary_says_how_it_tracked():
    summary = summarise([frame(i, [detection()]) for i in range(3)])
    assert summary["tracking"]["min_hits"] >= 1
    assert 0 < summary["tracking"]["iou_threshold"] <= 1
    assert summary["settings"] == {}


# -- storage -----------------------------------------------------------------
def _store_clip(db_path, summary):
    database.init_db(db_path)
    inspection_id = database.save_inspection(
        {
            "source_type": "video",
            "source_name": "clip.mp4",
            "location": "Ring Road",
            "severity_level": "Medium",
            "severity_score": 40.0,
            "severity_reasons": [],
        },
        summary["detections"],
        db_path=db_path,
    )
    database.save_video_tracks(inspection_id, summary["tracks"], db_path=db_path)
    return inspection_id


def test_tracks_are_stored_against_the_clip(tmp_path):
    db_path = tmp_path / "clip.db"
    frames = [frame(i, [detection(box=(10, 10, 60, 60)), detection(box=(200, 120, 260, 180))]) for i in range(4)]
    inspection_id = _store_clip(db_path, summarise(frames))

    rows = database.video_tracks_for(inspection_id, db_path=db_path)
    assert len(rows) == 2
    assert all(row["frames_seen"] == 4 for row in rows)
    assert all(row["inspection_id"] == inspection_id for row in rows)
    assert [row["first_frame"] for row in rows] == sorted(row["first_frame"] for row in rows)


def test_saving_the_same_clip_twice_does_not_double_count(tmp_path):
    db_path = tmp_path / "clip-again.db"
    summary = summarise([frame(i, [detection()]) for i in range(3)])
    inspection_id = _store_clip(db_path, summary)
    database.save_video_tracks(inspection_id, summary["tracks"], db_path=db_path)
    assert len(database.video_tracks_for(inspection_id, db_path=db_path)) == 1


def test_tracks_go_when_their_inspection_goes(tmp_path):
    db_path = tmp_path / "clip-delete.db"
    inspection_id = _store_clip(db_path, summarise([frame(i, [detection()]) for i in range(3)]))
    database.delete_inspection(inspection_id, db_path=db_path)
    assert database.video_tracks_for(inspection_id, db_path=db_path) == []


# -- the photo quality is now part of the record -----------------------------
class StubDetector:
    weights_path = None
    imgsz = 640

    def predict(self, image, frame_index=None, conf=None, iou=None):
        return []


def _sharp_image() -> Image.Image:
    """Noise: high Laplacian variance, so the quality check calls it usable."""
    array = np.random.default_rng(7).integers(0, 255, (600, 800, 3), dtype=np.uint8)
    return Image.fromarray(array)


def test_a_usable_photo_is_recorded_as_usable(tmp_path):
    db_path = tmp_path / "quality-ok.db"
    database.init_db(db_path)
    result = pipeline.run_inspection(
        _sharp_image(),
        source_name="sharp.jpg",
        location="",
        keep_image=False,
        detector=StubDetector(),
        conf=0.25,
        iou=0.45,
        db_path=db_path,
    )
    stored = database.get_inspection(result["inspection_id"], db_path=db_path)
    assert stored["quality_status"] == "usable"
    report = json.loads(stored["quality_json"])
    assert report["ok"] is True
    assert report["metrics"]["short_side"] == 600


def test_a_blurred_photo_carries_its_warning_into_the_record(tmp_path):
    """The warning used to live only on screen and disappear with the page."""
    db_path = tmp_path / "quality-flagged.db"
    database.init_db(db_path)
    result = pipeline.run_inspection(
        Image.new("RGB", (200, 150), (90, 90, 90)),
        source_name="blurry.jpg",
        location="",
        keep_image=False,
        detector=StubDetector(),
        conf=0.25,
        iou=0.45,
        db_path=db_path,
    )
    stored = database.get_inspection(result["inspection_id"], db_path=db_path)
    assert stored["quality_status"] == "flagged"
    report = json.loads(stored["quality_json"])
    assert "blur" in report["problems"]
    assert "small" in report["problems"]
    assert report["metrics"]["sharpness"] == pytest.approx(0.0)
    # The verdict and the numbers are both in the record, so a report can print them.
    assert report["thresholds"]["min_sharpness"] > 0


def test_a_precomputed_quality_report_is_reused(tmp_path):
    from app import quality

    db_path = tmp_path / "quality-passed.db"
    database.init_db(db_path)
    report = quality.assess(_sharp_image())
    result = pipeline.run_inspection(
        _sharp_image(),
        source_name="passed.jpg",
        location="",
        keep_image=False,
        detector=StubDetector(),
        conf=0.25,
        iou=0.45,
        quality_report=report,
        db_path=db_path,
    )
    assert result["quality"] == report
