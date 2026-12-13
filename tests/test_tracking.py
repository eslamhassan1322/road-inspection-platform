"""Tests for app/tracking.py: one defect stays one defect across frames.

These are hand-built frames, so the arithmetic is checkable by hand: a box that
moves a few pixels is the same defect, a box of another class is not, and a
detection that appears once is not a defect at all.
"""

from __future__ import annotations

import pytest

from app.inference import Detection
from app.tracking import FrameBox, IoUTracker, Track, iou


def detection(class_code="D40", confidence=0.8, box=(10, 10, 60, 60), name=None) -> Detection:
    x1, y1, x2, y2 = box
    return Detection(
        class_code=class_code,
        class_name=name or {"D40": "Pothole", "D00": "Longitudinal crack"}.get(class_code, class_code),
        confidence=confidence,
        x1=x1,
        y1=y1,
        x2=x2,
        y2=y2,
    )


def box(frame_index, x1, y1, x2, y2, confidence=0.8) -> FrameBox:
    return FrameBox(frame_index=frame_index, confidence=confidence, x1=x1, y1=y1, x2=x2, y2=y2)


# -- intersection over union -------------------------------------------------
def test_identical_boxes_overlap_completely():
    assert iou(box(0, 0, 0, 10, 10), box(0, 0, 0, 10, 10)) == pytest.approx(1.0)


def test_boxes_that_do_not_touch_do_not_overlap():
    assert iou(box(0, 0, 0, 10, 10), box(0, 20, 20, 30, 30)) == 0.0


def test_half_overlap_is_the_intersection_over_the_union():
    # Two 10x10 boxes sharing half of their width: intersection 50, union 150.
    assert iou(box(0, 0, 0, 10, 10), box(0, 5, 0, 15, 10)) == pytest.approx(50 / 150)


def test_a_degenerate_box_is_not_a_crash():
    assert iou(box(0, 5, 5, 5, 5), box(0, 0, 0, 10, 10)) == 0.0


# -- association -------------------------------------------------------------
def test_a_box_that_moves_a_few_pixels_is_one_track():
    tracker = IoUTracker()
    for frame in range(4):
        tracker.update([detection(box=(10 + frame, 10, 60 + frame, 60))], frame)
    tracks = tracker.finish()
    assert len(tracks) == 1
    assert tracks[0].hits == 4
    assert tracks[0].first_frame == 0
    assert tracks[0].last_frame == 3
    assert tracks[0].class_code == "D40"


def test_two_potholes_in_the_same_frame_stay_two_defects():
    tracker = IoUTracker()
    for frame in range(3):
        tracker.update(
            [
                detection(box=(10, 10, 60, 60)),
                detection(box=(200, 120, 260, 180)),
            ],
            frame,
        )
    tracks = tracker.finish()
    assert len(tracks) == 2
    assert {track.hits for track in tracks} == {3}
    assert tracks[0].track_id != tracks[1].track_id


def test_boxes_of_different_classes_never_join_even_when_they_overlap():
    tracker = IoUTracker()
    tracker.update([detection("D40", box=(10, 10, 100, 100))], 0)
    tracker.update([detection("D00", box=(10, 10, 100, 100), name="Longitudinal crack")], 1)
    tracker.update([detection("D00", box=(10, 10, 100, 100), name="Longitudinal crack")], 2)
    tracks = tracker.finish()
    # Only the crack was seen in enough frames to be confirmed; the pothole is a
    # real detection that was too brief, and it is reported as such rather than
    # counted as a defect or silently dropped.
    assert [track.class_code for track in tracks] == ["D00"]
    assert tracks[0].hits == 2
    assert [track.class_code for track in tracker.discarded] == ["D40"]


def test_a_single_frame_detection_is_discarded_not_counted():
    tracker = IoUTracker(min_hits=2)
    tracker.update([detection(box=(10, 10, 60, 60))], 0)
    tracker.update([], 1)
    tracker.update([], 2)
    tracker.update([], 3)
    assert tracker.finish() == []
    assert len(tracker.discarded) == 1
    assert tracker.discarded[0].hits == 1


def test_a_track_survives_a_couple_of_missed_frames():
    tracker = IoUTracker(max_missed=2, min_hits=1)
    tracker.update([detection(box=(10, 10, 60, 60))], 0)
    tracker.update([], 1)
    tracker.update([], 2)
    tracker.update([detection(box=(10, 10, 60, 60))], 3)
    tracks = tracker.finish()
    assert len(tracks) == 1
    assert tracks[0].hits == 2
    assert tracks[0].last_frame == 3


def test_a_track_is_dropped_after_too_many_misses():
    tracker = IoUTracker(max_missed=1, min_hits=1)
    tracker.update([detection(box=(10, 10, 60, 60))], 0)
    assert len(tracker.active) == 1
    tracker.update([], 1)
    assert len(tracker.active) == 1, "one missed frame must not end a track"
    tracker.update([], 2)
    assert tracker.active == [], "the track should be closed after more than max_missed misses"
    assert len(tracker.closed) == 1
    # A box that reappears later gets a new identity. finish() then re-unites the
    # two fragments, because the defect is the same one; the ids stay distinct.
    tracker.update([detection(box=(10, 10, 60, 60))], 4)
    assert len(tracker.active) == 1
    assert tracker.active[0].track_id != tracker.closed[0].track_id
    merged = tracker.finish()
    assert len(merged) == 1
    assert merged[0].hits == 2


def test_a_fragment_that_restarts_later_is_merged_back():
    tracker = IoUTracker(max_missed=0, min_hits=1)
    tracker.update([detection(box=(10, 10, 60, 60))], 0)
    tracker.update([], 1)  # track closes here
    tracker.update([detection(box=(12, 12, 62, 62))], 2)
    tracker.update([detection(box=(12, 12, 62, 62))], 3)
    tracks = tracker.finish()
    assert len(tracks) == 1, "the same pothole seen again was counted as a second defect"
    assert tracks[0].first_frame == 0
    assert tracks[0].last_frame == 3
    assert tracks[0].hits == 3


def test_fragments_that_are_visible_at_the_same_time_are_never_merged():
    first = Track(track_id=1, class_code="D40", class_name="Pothole", boxes=[box(0, 0, 0, 50, 50), box(1, 0, 0, 50, 50)])
    second = Track(track_id=2, class_code="D40", class_name="Pothole", boxes=[box(1, 5, 5, 55, 55), box(2, 5, 5, 55, 55)])
    tracker = IoUTracker()
    merged = tracker.merge_fragments([first, second])
    assert len(merged) == 2


def test_parameters_are_validated():
    with pytest.raises(ValueError):
        IoUTracker(iou_threshold=0)
    with pytest.raises(ValueError):
        IoUTracker(max_missed=-1)
    with pytest.raises(ValueError):
        IoUTracker(min_hits=0)


def test_finish_can_be_called_twice():
    tracker = IoUTracker()
    for frame in range(3):
        tracker.update([detection(box=(10, 10, 60, 60))], frame)
    first = tracker.finish()
    second = tracker.finish()
    assert [(track.track_id, track.hits) for track in first] == [(track.track_id, track.hits) for track in second]


def test_a_track_reports_the_frame_it_was_seen_best_in():
    tracker = IoUTracker(min_hits=1)
    tracker.update([detection(confidence=0.4, box=(10, 10, 60, 60))], 0)
    tracker.update([detection(confidence=0.9, box=(11, 11, 61, 61))], 1)
    tracker.update([detection(confidence=0.5, box=(12, 12, 62, 62))], 2)
    track = tracker.finish()[0]
    assert track.best.frame_index == 1
    assert track.best.confidence == pytest.approx(0.9)
    assert track.as_dict()["mean_confidence"] == pytest.approx(0.6)
